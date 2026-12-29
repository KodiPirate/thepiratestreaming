"""External scraper selection. Never switch an existing installation at startup."""
import re
import sqlite3
import sys
from contextlib import closing
from importlib import import_module
from os.path import join

from caches.base_cache import database_locations
from caches.settings_cache import default_setting_values, get_setting, settings_cache
from modules import kodi_utils

PIRATE = 'script.module.thepiratescrapers'
COCO = 'script.module.cocoscrapers'


class ScraperError(ValueError):
    """A setup message that can be shown without exposing a provider exception."""


def load(module_id):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)+', module_id or ''):
        raise ScraperError('Choose a scraper in Settings > Media Sources.')
    if not kodi_utils.addon_enabled(module_id):
        raise ScraperError('Enable %s in Kodi Add-ons or choose another scraper.' % module_id)
    if module_id != PIRATE:
        # Optional third-party modules are outside Kodi's declared imports.
        folder = kodi_utils.translate_path(kodi_utils.addon(module_id).getAddonInfo('path'))
        path = join(folder, 'lib')
        if path not in sys.path:
            sys.path.append(path)
    module = import_module(module_id.rsplit('.', 1)[-1])
    if not callable(getattr(module, 'sources', None)):
        raise ScraperError('This add-on does not provide external scrapers.')
    return module


def providers(module_id, ret_all=False):
    module = load(module_id)
    items = module.sources(specified_folders=['torrents'], ret_all=ret_all)
    if items or module_id != COCO or sys.version_info < (3, 12):
        return items
    # CocoScrapers 1.0.11-1 uses find_module, removed in Python 3.12.
    # Keep its original settings and providers when users stay on Coco.
    from pkgutil import iter_modules
    package = import_module('cocoscrapers.sources_cocoscrapers.torrents')
    addon = kodi_utils.addon(COCO)
    items = []
    for _, name, is_package in iter_modules(package.__path__):
        if is_package or not (ret_all or addon.getSettingBool('provider.' + name)):
            continue
        try:
            items.append((name, import_module('.' + name, package.__name__).source))
        except (AttributeError, ImportError, SyntaxError) as error:
            kodi_utils.logger('CocoScrapers', '%s (%s)' % (name, type(error).__name__))
    return items


def choices():
    current = get_setting('fenlight.external_scraper.module')
    ids = [PIRATE, COCO]
    if current and current not in ('empty_setting', PIRATE, COCO):
        ids.append(current)
    try:
        installed = kodi_utils.jsonrpc_get_addons('xbmc.python.module') or []
    except (AttributeError, ValueError, RuntimeError):
        installed = []
    for item in installed:
        key = item.get('addonid') or ''
        if 'scraper' in key.lower() and key not in ids:
            ids.append(key)
    result = []
    for key in ids:
        if not kodi_utils.addon_enabled(key):
            continue
        try:
            addon = kodi_utils.addon(key)
            result.append({'addonid': key, 'name': addon.getAddonInfo('name'), 'thumbnail': addon.getAddonInfo('icon')})
        except RuntimeError:
            continue
    return result


def select(module_id, name):
    # An empty enabled list is valid if providers can still be configured.
    if not providers(module_id) and not providers(module_id, ret_all=True):
        raise ScraperError('Could not load providers. Check the scraper and its dependencies in Kodi Add-ons.')
    if module_id == PIRATE:
        if get_setting('fenlight.external_scraper.module') == COCO and kodi_utils.addon_enabled(COCO):
            from thepiratescrapers.migration import import_preferences
            try:
                import_preferences()
            except Exception as error:
                kodi_utils.logger('Scraper preferences', type(error).__name__)
                if not kodi_utils.confirm_dialog(
                    heading='ThePirateScrapers',
                    text='Could not copy CocoScrapers preferences. Switch using ThePirateScrapers settings instead?',
                    ok_label='Switch', cancel_label='Keep CocoScrapers', back_is_cancel=True
                ):
                    return False

    values = {'external_scraper.module': module_id, 'external_scraper.name': name, 'provider.external': 'true'}
    rows = []
    for key, value in values.items():
        spec = default_setting_values(key)
        rows.append((key, spec['setting_type'], spec['setting_default'], value))
    # Use a short transaction with SQLite's rollback journal, not the cache
    # connection's autocommit mode. Publish only committed values to Home.
    with closing(sqlite3.connect(database_locations('settings_db'), timeout=2)) as db:
        with db:
            db.executemany('INSERT OR REPLACE INTO settings VALUES (?, ?, ?, ?)', rows)
    try:
        for key, value in values.items():
            settings_cache.set_memory_cache(key, value)
    except RuntimeError:
        # Re-read the committed values on the next lookup.
        for key in values:
            settings_cache.delete_memory_cache(key)
    return True
