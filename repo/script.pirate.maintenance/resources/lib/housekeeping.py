"""Recognize disposable files and verify removals. No Kodi or UI dependencies."""

import os
import re
import sqlite3
import stat
import time
import zlib
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree

DAY = 86400
# Installer jobs can publish a complete ZIP before they start extracting it.
PACKAGE_GRACE = 15 * 60
PACKAGES = "packages"
THUMBNAILS = "thumbnails"
TEMP = "temporary"
DOWNLOADS = "downloads"
PIRATE = "pirate"
ROUTINE = (PACKAGES, DOWNLOADS, TEMP, PIRATE)
ALL = ROUTINE + (THUMBNAILS,)

_ZIP = re.compile(r"([a-z0-9_-]+\.[a-z0-9_.-]+?)-([0-9][a-z0-9._+~ -]*)\.zip", re.I)
_PART = re.compile(r"(.+\.zip)\.(?:part|partial|tmp|download)", re.I)
_DIRECTORY_CACHE = re.compile(r"(?:(?:r|mdb|vdb|sp|[0-9]+)-)?[a-f0-9]{8}\.fi", re.I)
_THUMB = re.compile(r"([0-9a-f])/\1[0-9a-f]{7}\.(?:jpg|png)", re.I)
_PNG = b"\x89PNG\r\n\x1a\n"


class Interrupted(Exception):
    """The user canceled, Kodi is busy or the profile is shutting down."""


class Report:
    def __init__(self):
        self.files = Counter()
        self.sizes = Counter()
        self.removed = Counter()
        self.recovered = Counter()
        self.failures = 0
        self.changed = 0
        self.problems = {}
        self.interrupted = False
        self.last_success = None

    @property
    def freed(self):
        return sum(self.recovered.values())

    def error(self, kind, exc):
        self.failures += 1
        # Bound the log and keep paths, URLs and user data out of it.
        code = getattr(exc, "errno", None) or getattr(exc, "sqlite_errorname", None)
        detail = "%s (%s)" % (type(exc).__name__, code) if code else type(exc).__name__
        self.problems.setdefault(kind, detail)

    @property
    def complete(self):
        return not (self.interrupted or self.failures or self.changed)


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def regular(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not linked(info)


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def directory(path):
    """Reject unresolved special paths, drive roots, redirections and shares."""
    if not path or not os.path.isabs(path) or path.startswith(("//", "\\\\")):
        raise ValueError("Expected a local Kodi folder")
    if os.pardir in path.split(os.sep):
        raise ValueError("Unexpected parent component")
    path = os.path.normpath(path)
    if (os.path.dirname(path) == path or
            os.path.normcase(os.path.realpath(path)) != os.path.normcase(path)):
        raise ValueError("Unsafe Kodi folder")
    info = os.lstat(path)
    if linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("Unsafe Kodi folder")
    return path


def base(translate, key):
    path = translate("special://" + key)
    if not path or not os.path.isabs(path) or path.startswith(("//", "\\\\")):
        raise ValueError("Unresolved Kodi path")
    # Android and macOS can alias a parent of Kodi's data folder.
    path = path.replace("/", os.sep)
    if os.pardir in path.split(os.sep):
        raise ValueError("Unexpected parent component")
    parent, name = os.path.split(os.path.normpath(path))
    if not name or name in (".", ".."):
        raise ValueError("Invalid data folder")
    return directory(os.path.join(os.path.realpath(parent), name))


def _folder(translate, key, *parts):
    folder = base(translate, key)
    for part in parts:
        folder = directory(os.path.join(folder, part))
    return folder


def _fragment(path, addon_id):
    # Require the installed ID in the first ZIP local header, even if the
    # download ended before it could write a central directory.
    with open(path, "rb") as stream:
        header = stream.read(30)
        if len(header) != 30 or not header.startswith(b"PK\x03\x04"):
            return False
        length = int.from_bytes(header[26:28], "little")
        return stream.read(min(length, 512)).startswith((addon_id + "/").encode("ascii"))


def _package(path, match, folder, age):
    """Check the embedded manifest without extracting the archive or running code."""
    addon_id, version = match.groups()
    try:
        with zipfile.ZipFile(path) as archive:
            member = archive.getinfo(addon_id + "/addon.xml")
            if member.file_size > 512 * 1024 or member.flag_bits & 1:
                return False
            xml = archive.read(member)
            if b"<!DOCTYPE" in xml.upper():
                return False
            root = ElementTree.fromstring(xml)
            return (root.tag == "addon" and root.get("id") == addon_id
                    and root.get("version") in (version, version.replace(" ", "+")))
    except zipfile.BadZipFile:
        # Kodi can leave an interrupted download under the final .zip name.
        return age >= DAY and _installed(folder, addon_id) and _fragment(path, addon_id)
    except (KeyError, ElementTree.ParseError, NotImplementedError, RuntimeError, zlib.error):
        return False


def _installed(folder, addon_id):
    try:
        root = directory(os.path.join(os.path.dirname(folder), addon_id))
        return regular(os.lstat(os.path.join(root, "addon.xml")))
    except FileNotFoundError:
        return False


def _installer(folder, name, path, age):
    partial = _PART.fullmatch(name)
    match = _ZIP.fullmatch(partial[1] if partial else name)
    if not match or age < PACKAGE_GRACE:
        return False
    if partial:
        return age >= DAY and _installed(folder, match[1]) and _fragment(path, match[1])
    return _package(path, match, folder, age)


def thumbnail_root(translate):
    root = base(translate, "thumbnails")
    expected = os.path.join(base(translate, "profile"), "Thumbnails")
    if os.path.normcase(root) != os.path.normcase(expected):
        raise ValueError("Shared thumbnail folder")
    return root


def is_thumbnail(key):
    return _THUMB.fullmatch(key) is not None


def _indexes(translate):
    folder = base(translate, "database")
    profile = base(translate, "profile")
    if os.path.normcase(folder) != os.path.normcase(os.path.join(profile, "Database")):
        raise ValueError("Shared texture index")
    indexes = {}
    for leaf in os.listdir(folder):
        if re.fullmatch(r"Textures[0-9]+\.db", leaf, re.I):
            path = os.path.join(folder, leaf)
            info = os.lstat(path)
            if not regular(info):
                raise ValueError("Unsafe texture index")
            if os.path.lexists(path + "-wal") or os.path.lexists(path + "-journal"):
                raise ValueError("Texture index has pending changes")
            indexes[path] = identity(info)
    if not indexes:
        raise ValueError("No local texture index")
    return indexes


def _indexed_names(indexes, check):
    """Exclude artwork referenced by any local texture index, including older versions."""
    # GetTextures joins the sizes table and can omit a referenced file. Read
    # only cachedurl, never create a database and never write to Kodi's tables.
    names = set()
    for path in indexes:
        with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            db.execute("PRAGMA query_only=ON")
            count = 0
            for (url,) in db.execute("SELECT cachedurl FROM texture"):
                if count % 128 == 0:
                    check()
                if not isinstance(url, str) or not url:
                    raise ValueError("Incomplete texture index")
                url = url.replace("\\", "/").lower()
                if not is_thumbnail(url):
                    raise ValueError("Unrecognized texture path")
                names.add(url)
                count += 1
            if not count:
                raise ValueError("Empty texture index")
    return names


def remove_verified(report, kind, path, original, remove=None):
    """Only credit a removal after the same regular file has disappeared."""
    try:
        directory(os.path.dirname(path))
        current = os.lstat(path)
        if not regular(current) or identity(current) != identity(original):
            report.changed += 1
            return
        (remove or os.remove)(path)
        try:
            os.lstat(path)
        except FileNotFoundError:
            report.removed[kind] += 1
            report.recovered[kind] += original.st_size
        else:
            raise OSError("File remains after deletion")
    except FileNotFoundError:
        report.changed += 1
    except (OSError, ValueError, RuntimeError) as exc:
        report.error(kind, exc)


class Plan:
    """A cheap inventory and a snapshot of only the files offered for removal."""

    def __init__(self, translate, check, scopes, now=None):
        self.translate = translate
        self.check = check
        self.scopes = scopes
        self.now = time.time() if now is None else now
        self.report = Report()
        self.candidates = []
        self._seen = set()
        self._index_state = None
        self._referenced = None

    def eligible(self, scopes):
        count = size = 0
        for kind, _, info in self.candidates:
            if kind in scopes:
                count += 1
                size += info.st_size
        return count, size

    def scan(self, measure=False):
        self.check()
        if PACKAGES in self.scopes or DOWNLOADS in self.scopes or measure:
            self._visit(PACKAGES, "home", "addons", "packages")
        if TEMP in self.scopes:
            for key, parts in (("temp", ()), ("home", ("cache",))):
                self._visit("filecache", key, *parts)
                self._visit("listing", key, *parts, "archive_cache")
        if PIRATE in self.scopes:
            self._visit("shortcuts", "profile", "addon_data", "script.pirate.shortcuts")
            self._visit("logos", "profile", "addon_data", "plugin.video.pirate",
                        "tv_guide", "channel_logos_v2")
        if THUMBNAILS in self.scopes or measure:
            self._visit(THUMBNAILS, "thumbnails")
            self._referenced = None  # Release the index before any confirmation dialog.
        self.check()
        return self

    def _visit(self, area, key, *parts):
        try:
            folder = thumbnail_root(self.translate) if area == THUMBNAILS else _folder(self.translate, key, *parts)
            if area == "shortcuts" and not regular(os.lstat(os.path.join(folder, ".pirate-v2-imported"))):
                return
            if os.path.normcase(folder) in self._seen:
                return
            self._seen.add(os.path.normcase(folder))
        except FileNotFoundError:
            return  # Optional folders are created by Kodi on demand.
        except (OSError, ValueError, RuntimeError) as exc:
            self.report.error(area, exc)
            return
        self._walk(area, folder, folder)

    def _walk(self, area, folder, root):
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    self.check()
                    try:
                        info = os.lstat(entry.path)
                        if linked(info):
                            continue
                        if area == THUMBNAILS and stat.S_ISDIR(info.st_mode):
                            self._walk(area, directory(entry.path), root)
                        elif stat.S_ISREG(info.st_mode):
                            self._classify(area, entry.path, root, info)
                    except FileNotFoundError:
                        continue
                    except (OSError, ValueError, zipfile.LargeZipFile) as exc:
                        self.report.error(area, exc)
        except (OSError, ValueError) as exc:
            self.report.error(area, exc)

    def _classify(self, area, path, root, info):
        name = os.path.basename(path)
        age = self.now - info.st_mtime if info.st_mtime > 0 else -1
        kind = None
        if area == PACKAGES:
            if name.lower().endswith(".zip"):
                kind = PACKAGES
            elif _PART.fullmatch(name):
                kind = DOWNLOADS
        elif area == THUMBNAILS:
            kind = THUMBNAILS
        elif area == "filecache" and re.fullmatch(r"filecache[0-9]{3}\.cache", name):
            kind = TEMP
        elif area == "listing" and _DIRECTORY_CACHE.fullmatch(name):
            kind = TEMP
        elif area == "shortcuts" and re.fullmatch(r"\.pirate-import-[a-z0-9_]{8}", name):
            kind = PIRATE
        elif area == "logos" and re.fullmatch(r"[a-zA-Z0-9_-]+\.png\.[0-9]+\.tmp", name):
            kind = PIRATE
        if kind is None:
            return
        self.report.files[kind] += 1
        self.report.sizes[kind] += info.st_size
        if not regular(info) or kind not in self.scopes:
            return
        if area == PACKAGES:
            if not _installer(root, name, path, age):
                return
        elif age < DAY:
            return
        elif kind == THUMBNAILS:
            key = os.path.relpath(path, root).replace(os.sep, "/").lower()
            if not is_thumbnail(key) or not self._unreferenced(key):
                return
            signature = _PNG if key.endswith(".png") else b"\xff\xd8\xff"
            with open(path, "rb") as stream:
                if stream.read(len(signature)) != signature:
                    return
        self.candidates.append((kind, path, info))

    def _unreferenced(self, key):
        # Load only short cache keys, once, on the first old, hashed image.
        # A storage-only scan never opens the database.
        if self._index_state is None:
            try:
                self._index_state = _indexes(self.translate)
                self._referenced = _indexed_names(self._index_state, self.check)
                if self._index_state != _indexes(self.translate):
                    raise ValueError("Texture index changed during scan")
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                self.report.error(THUMBNAILS, exc)
                self._index_state = {}
                self._referenced = None
        return self._referenced is not None and key not in self._referenced

    def clean(self, scopes, before_remove):
        """Never expand a confirmed selection. Abort if Kodi starts using the cache."""
        selected = [item for item in self.candidates if item[0] in scopes]
        for i, (kind, path, info) in enumerate(selected):
            before_remove(i, len(selected), kind)
            if kind == THUMBNAILS:
                try:
                    if _indexes(self.translate) != self._index_state:
                        self.report.changed += len(selected) - i
                        break  # Thumbnails are last. Re-scan on a later run.
                except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                    self.report.error(kind, exc)
                    break
            remove_verified(self.report, kind, path, info)
        return self.report
