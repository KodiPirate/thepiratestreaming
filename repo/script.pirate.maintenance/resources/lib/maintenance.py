#!/usr/bin/python
# -*- coding: utf-8 -*-

import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from urllib.parse import unquote
import xml.etree.ElementTree as ET

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from resources.lib import housekeeping as hk

ADDON_ID = "script.pirate.maintenance"
ADDON = xbmcaddon.Addon(ADDON_ID)
label = ADDON.getLocalizedString
TITLE = label(32010) or ADDON.getAddonInfo("name")
MIB = 1024 * 1024
SCAN_INTERVAL = 6 * 3600
REMINDER_INTERVAL = 7 * hk.DAY
INSTALLERS = (hk.PACKAGES,)
ART = (hk.THUMBNAILS,)
BUSY_PROPERTIES = ("Pirate.Setup.Open", "skinshortcuts-isrunning")


def log(message, level=xbmc.LOGINFO):
    xbmc.log("The Pirate Maintenance: %s" % message, level)


def notify(message, heading=TITLE, duration=7000):
    xbmcgui.Dialog().notification(heading, message, ADDON.getAddonInfo("icon"), duration, False)


def timestamp(key):
    try:
        value = int(ADDON.getSetting(key))
        return value if 0 < value <= time.time() else 0
    except (TypeError, ValueError):
        return 0


def _remember(key):
    value = str(int(time.time()))
    ADDON.setSetting(key, value)
    if ADDON.getSetting(key) != value:
        log("Could not save " + key, xbmc.LOGWARNING)


def _last_success(report):
    at = report.last_success
    return label(32016) % time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else label(32017)


def _format_size(byte_count):
    if byte_count < 1024:
        return "%d B" % byte_count
    size = byte_count / 1024.0
    for unit in ("KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return "%.1f %s" % (size, unit)
        size /= 1024


def _translate(path):
    try:
        return xbmcvfs.translatePath(path)
    except Exception as exc:
        raise ValueError("Kodi path unavailable") from exc


@contextmanager
def _exclusive(report):
    """Share a process-safe lock between the service and RunScript interpreters."""
    profile = hk.base(_translate, "profile")
    for folder in ("addon_data", ADDON_ID):
        profile = os.path.join(profile, folder)
        try:
            os.mkdir(profile)
        except FileExistsError:
            pass
        hk.directory(profile)
    path = os.path.join(profile, "cleanup-lock.sqlite")
    if os.path.lexists(path) and not hk.regular(os.lstat(path)):
        raise ValueError("Unsafe maintenance lock")
    with closing(sqlite3.connect(path, timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower():
                raise hk.Interrupted(32018) from exc
            raise
        # Kodi can divert setSetting to an open settings dialog, where Back
        # discards the change. Keep the receipt in our existing private lock.
        lock.execute("CREATE TABLE IF NOT EXISTS cleanup (id INTEGER PRIMARY KEY, completed INTEGER)")
        row = lock.execute("SELECT completed FROM cleanup WHERE id=1").fetchone()
        report.last_success = row[0] if row else 0
        yield
        if report.complete and report.removed:
            at = int(time.time())
            lock.execute("INSERT OR REPLACE INTO cleanup VALUES (1, ?)", (at,))
            report.last_success = at
        lock.commit()


def installer_active():
    # This node includes local ZIP jobs, even when no progress dialog is visible.
    folders, _ = xbmcvfs.listdir("addons://")
    nodes = {name.rstrip("/").rsplit("/", 1)[-1] for name in folders}
    if "user" not in nodes:
        raise hk.Interrupted(32019)
    return "downloading" in nodes


class Guard:
    def __init__(self, monitor, automatic=False):
        self.monitor = monitor
        self.automatic = automatic
        self.wait_idle = automatic
        self.player = xbmc.Player()
        self.home = xbmcgui.Window(10000)
        self.progress = None
        self.next_check = 0.0
        self.next_installer_check = 0.0
        self.next_yield = time.monotonic() + 0.1

    def _active(self, key):
        return self.home.getProperty(key).lower() not in ("", "false", "0")

    def check(self, force=False, installer=False):
        # Sample Kodi while inventorying. Always recheck before a deletion.
        now = time.monotonic()
        if now >= self.next_yield:
            self.next_yield = now + 0.1
            if self.monitor.waitForAbort(0.005):
                raise hk.Interrupted(32015)
        if not force and now < self.next_check:
            return
        self.next_check = now + 0.25
        if self.monitor.abortRequested() or (self.progress and self.progress.iscanceled()):
            raise hk.Interrupted(32015)
        visible = xbmc.getCondVisibility
        try:
            # Background guide batches write to the add-on's own database.
            # Only the foreground directory load builds the channel rows.
            if self._active("fenlight.tvguide_loading") and visible("Window.IsActive(Videos)"):
                raise hk.Interrupted(32052)
            if self.player.isPlaying():
                raise hk.Interrupted(32054)
            if (visible("Window.IsActive(busydialog) | Window.IsActive(busydialognocancel) | "
                        "Window.IsVisible(extendedprogressdialog) | Library.IsScanningVideo | Library.IsScanningMusic")
                    or (self.automatic and visible(
                        "System.HasActiveModalDialog | Window.IsActive(addonbrowser) | Window.IsActive(addoninformation)"))
                    or (self.wait_idle and xbmc.getGlobalIdleTime() < 10)
                    or any(self._active(k) for k in BUSY_PROPERTIES)):
                raise hk.Interrupted(32013)
            # The add-ons root builds a repository listing. Always check it
            # before touching an installer, otherwise sample at most once a second.
            if installer or now >= self.next_installer_check:
                self.next_installer_check = now + 1.0
                if installer_active():
                    raise hk.Interrupted(32055)
            if self.monitor.abortRequested() or (self.progress and self.progress.iscanceled()):
                raise hk.Interrupted(32015)
        except hk.Interrupted:
            raise
        except Exception as exc:
            raise hk.Interrupted(32019) from exc

    def before_remove(self, index, total, kind=None):
        self.check(True, installer=kind in (hk.PACKAGES, hk.DOWNLOADS) or index == 0)
        if self.progress:
            self.progress.update(index * 100 // total, label(32022) % (index + 1, total))

    @contextmanager
    def show_progress(self, message):
        self.progress = xbmcgui.DialogProgress()
        try:
            self.progress.create(TITLE, label(message))
            yield
        finally:
            self.progress.close()
            self.progress = None


def _json_rpc(method, params=None):
    request = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params or {},
        "id": 1,
    }
    response = xbmc.executeJSONRPC(json.dumps(request))
    try:
        payload = json.loads(response)
    except Exception as exc:
        raise RuntimeError("Kodi returned an invalid JSON-RPC response") from exc

    if "error" in payload:
        error = payload["error"]
        raise RuntimeError("Kodi JSON-RPC error %s: %s" % (error.get("code"), error.get("message")))
    return payload.get("result")


def _artwork_key(url):
    if url.startswith("image://"):
        url = unquote(url[len("image://"):]).rstrip("/")
    url = url.split("|", 1)[0]
    return os.path.normcase(_translate(url)).replace("\\", "/")


def _pirate_artwork_urls():
    """Only add-on branding, never posters, fanart from widgets, or user media."""
    urls = set()
    ids = ("skin.pirate", "plugin.video.pirate", "repository.pirate",
           "resource.uisounds.pirate", "screensaver.pirate", "script.pirate.widgets",
           "plugin.video.tmdb.pirate.helper", "script.pirate.toolbox",
           "script.pirate.shortcuts", "script.pirate.helper", "script.module.pirate",
           "script.pirate.maintenance")
    for addon_id in ids:
        try:
            addon_path = xbmcaddon.Addon(addon_id).getAddonInfo("path")
            handle = xbmcvfs.File(os.path.join(addon_path, "addon.xml"))
            try:
                root = ET.fromstring(handle.read())
            finally:
                handle.close()
            assets = root.findall("./extension[@point='xbmc.addon.metadata']/assets/*")
            paths = [item.text for item in assets if item.tag in ("icon", "fanart") and item.text]
            paths += ["icon.png", "fanart.jpg"]
            if addon_id == "skin.pirate":
                paths += ["skin_icon.png", "media/branding/thepirate-logo.png"]
            elif addon_id == "plugin.video.pirate":
                paths += ["resources/media/addon_icons/pirate_icon.png",
                          "resources/media/fenlight_fanart_01.jpg", "resources/media/thepirate-logo.png"]
            for path in paths:
                urls.add(_artwork_key(os.path.join(addon_path, path)))
                urls.add(_artwork_key("special://home/addons/%s/%s" % (addon_id, path)))
        except Exception:
            # An optional Pirate component may not be installed on this profile.
            continue
    return urls


def _refresh_branding(report, guard):
    """Only an explicit manual refresh may evict a currently indexed brand image."""
    urls = _pirate_artwork_urls()
    entries = _json_rpc("Textures.GetTextures", {"properties": ["url", "cachedurl"]})
    if not isinstance(entries, dict):
        raise RuntimeError("Could not read Kodi textures")
    targets = [t for t in entries.get("textures", [])
               if "textureid" in t and _artwork_key(t.get("url", "")) in urls]
    root = hk.thumbnail_root(_translate)
    for index, item in enumerate(targets):
        guard.before_remove(index, len(targets))
        try:
            key = item["cachedurl"].replace("\\", "/")
            if not hk.is_thumbnail(key):
                raise ValueError("Unexpected thumbnail path")
            path = os.path.join(root, *key.split("/"))
            hk.directory(os.path.dirname(path))
            info = os.lstat(path)
            if not hk.regular(info):
                raise ValueError("Unexpected thumbnail file")
            # Kodi also deletes the .dds sibling. Never let a one-file
            # refresh remove a second, unverified file.
            try:
                os.lstat(os.path.splitext(path)[0] + ".dds")
            except FileNotFoundError:
                pass
            else:
                raise ValueError("Paired artwork")

            def evict(_):
                _json_rpc("Textures.RemoveTexture", {"textureid": item["textureid"]})

            hk.remove_verified(report, hk.THUMBNAILS, path, info, evict)
        except (OSError, KeyError, ValueError) as exc:
            report.error("branding", exc)


def _usage(report, kind, remaining=False):
    count = report.files[kind]
    size = report.sizes[kind]
    if remaining:
        count -= report.removed[kind]
        size -= report.recovered[kind]
    line = label(32036 if kind == hk.PACKAGES else 32037) % (count, _format_size(size))
    return line + " " + label(32038) if kind in report.problems else line


def _check_limits(report):
    for kind in (hk.PACKAGES, hk.THUMBNAILS):
        if kind in report.problems:
            continue
        count = report.files[kind] - report.removed[kind]
        size = report.sizes[kind] - report.recovered[kind]
        if kind == hk.PACKAGES:
            over = (count >= ADDON.getSettingInt("package_limit_count") or
                    size >= ADDON.getSettingInt("package_limit_mib") * MIB)
        else:
            over = size >= ADDON.getSettingInt("thumbnail_limit_mib") * MIB
        key = "last_warning_" + kind
        if over and time.time() - timestamp(key) >= REMINDER_INTERVAL:
            notify(_usage(report, kind, remaining=True) + ". " + label(32039))
            _remember(key)
    _remember("last_storage_check")


def _record(report, source):
    message = "%s checked %d files, removed %d (%d bytes), failed %d, changed %d" % (
        source, sum(report.files.values()), sum(report.removed.values()),
        report.freed, report.failures, report.changed)
    if report.interrupted:
        message += ", interrupted"
    if report.problems:
        message += ". " + ", ".join("%s %s" % item for item in report.problems.items())
    log(message, xbmc.LOGINFO if report.complete else xbmc.LOGWARNING)


def _summary(report):
    return label(32030) % (sum(report.removed.values()), _format_size(report.freed))


def _issues(report):
    return label(32032) % (report.failures, report.changed) if report.failures or report.changed else ""


def _consent(guard, artwork):
    if ADDON.getSettingBool("startup_consent"):
        return True
    guard.check(True)
    if not xbmc.getCondVisibility("Window.IsActive(home)"):
        raise hk.Interrupted(32013)
    choice = xbmcgui.Dialog().select(label(32051 if artwork else 32044),
                                     [label(32045), label(32046), label(32047)])
    if choice == 2:
        ADDON.setSetting("startup_cleanup", "false")
    if choice != 0:
        return False
    ADDON.setSetting("startup_consent", "true")
    guard.wait_idle = False  # Selecting Allow resets Kodi's idle timer.
    return True


def automatic(monitor, startup, measure):
    guard = Guard(monitor, automatic=True)
    guard.check(True)
    artwork = startup and ADDON.getSettingBool("startup_clear_artwork")
    scopes = (hk.ALL if artwork else hk.ROUTINE) if startup else ()
    plan = hk.Plan(_translate, guard.check, scopes)
    report = plan.report
    with _exclusive(report):
        plan.scan(measure=measure)
        guard.check(True)
        if (plan.candidates and ADDON.getSettingBool("startup_cleanup")
                and _consent(guard, artwork)):
            try:
                plan.clean(scopes, guard.before_remove)
            except hk.Interrupted:
                report.interrupted = True
                _record(report, "Startup")
                raise
    _record(report, "Startup" if startup else "Storage check")
    if measure and not report.changed:
        _check_limits(report)
    if not report.complete:
        if time.time() - timestamp("last_warning_incomplete") >= REMINDER_INTERVAL:
            result = (_summary(report) + " ") if report.removed else ""
            notify(result + _issues(report), label(32031))
            _remember("last_warning_incomplete")
    # An empty scan is a result. Skipping a proposed cleanup is not.
    elif startup and (report.removed or (not plan.candidates and ADDON.getSettingBool("startup_cleanup"))):
        return sum(report.removed.values()), _format_size(report.freed)


def show_startup_result(monitor, result):
    # The cleanup has already committed. Delay only its receipt if Kodi got busy.
    if xbmc.getCondVisibility("Window.IsVisible(startup) | System.ScreenSaverActive"):
        return False
    guard = Guard(monitor, automatic=True)
    guard.wait_idle = False
    try:
        guard.check(True)
    except hk.Interrupted:
        return False
    count, size = result
    if count:
        message = label(32057) % size if count == 1 else label(32056) % result
        notify(message, label(32035), 15000)
    else:
        notify(label(32058), label(32035), 5000)
    return True


def _manual_choice(plan):
    count, size = plan.eligible(hk.ALL)
    choices = [label(32011) % (label(32001), count, _format_size(size))]
    for kind, scopes in ((hk.PACKAGES, INSTALLERS), (hk.THUMBNAILS, ART)):
        choices.append(label(32020) % (_usage(plan.report, kind), plan.eligible(scopes)[0]))
    choices.append(label(32033))
    pick = xbmcgui.Dialog().select(_last_success(plan.report), choices)
    return (hk.ALL, INSTALLERS, ART, "branding")[pick] if 0 <= pick < 4 else None


def run_manual(direct=False):
    dialog = xbmcgui.Dialog()
    guard = Guard(xbmc.Monitor())
    plan = hk.Plan(_translate, guard.check, hk.ALL)
    report = plan.report
    lines = []
    try:
        with _exclusive(report):
            with guard.show_progress(32021):
                plan.scan()
                guard.check(True)
            scopes = hk.ALL if direct else _manual_choice(plan)
            if not scopes:
                return
            if scopes == "branding":
                if not dialog.yesno(label(32033), label(32042)):
                    return
                with guard.show_progress(32023):
                    _refresh_branding(report, guard)
            else:
                count, size = plan.eligible(scopes)
                if not count:
                    lines.append(label(32034 if report.complete else 32026))
                    lines.extend(_usage(report, k) for k in (hk.PACKAGES, hk.THUMBNAILS) if k in scopes)
                else:
                    message = (label(32014) % _format_size(size) if count == 1
                               else label(32012) % (count, _format_size(size)))
                    note = {INSTALLERS: 32040, ART: 32041, hk.ALL: 32024}
                    message += "\n" + label(note[scopes])
                    if not dialog.yesno(TITLE, message):
                        return
                    with guard.show_progress(32024):
                        plan.clean(scopes, guard.before_remove)
    except hk.Interrupted as exc:
        report.interrupted = True
        lines.append(label(exc.args[0]))
    except Exception as exc:
        report.error("manual", exc)

    _record(report, "Manual")
    if guard.monitor.abortRequested():
        return
    if report.removed or (not lines and report.complete):
        lines.insert(0, _summary(report))
    if report.failures or report.changed:
        lines.append(_issues(report))
    if report.last_success is not None:
        lines.append(_last_success(report))
    dialog.ok(TITLE if report.complete else label(32015 if report.interrupted else 32031), "\n".join(lines))
