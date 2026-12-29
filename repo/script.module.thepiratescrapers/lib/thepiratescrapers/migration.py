"""Import only provider switches and title filters on an explicit switch from Coco."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree

import xbmcaddon
import xbmcvfs

from . import ADDON_ID, PROVIDERS

OLD_ID = 'script.module.cocoscrapers'


def import_preferences():
    target = xbmcaddon.Addon(ADDON_ID)
    state = target.getSetting('preferences.state')
    if state == 'ready':
        return
    # Respect edits made in the standalone settings before the first switch.
    settings = Path(xbmcvfs.translatePath(target.getAddonInfo('profile'))) / 'settings.xml'
    if state != 'copying' and settings.is_file():
        saved = ElementTree.parse(settings).findall('setting')
        if any(item.get('id', '').startswith(('provider.', 'filter.')) and
               item.get('default') != 'true' for item in saved):
            return
    legacy = xbmcaddon.Addon(OLD_ID)
    keys = ['provider.' + name for name in PROVIDERS]
    keys.extend(('filter.undesirables', 'filter.foreign.single.audio'))
    values = {key: legacy.getSetting(key) for key in keys}
    values = {key: value for key, value in values.items() if value in ('true', 'false')}
    path = Path(xbmcvfs.translatePath(legacy.getAddonInfo('profile'))) / 'undesirables.db'
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            rows = db.execute('SELECT keyword, user_defined, enabled FROM undesirables').fetchall()
        for key, custom in (('filter.custom', True), ('filter.excluded', False)):
            words = [word for word, user, enabled in rows if bool(user) == custom and bool(enabled) == custom]
            values[key] = json.dumps(words, ensure_ascii=False)
    # Set the marker last. Kodi may be interrupted between individual settings.
    previous = {key: target.getSetting(key) for key in values}
    previous['preferences.state'] = state
    try:
        changes = [('preferences.state', 'copying'), *values.items(), ('preferences.state', 'ready')]
        for key, value in changes:
            if target.getSetting(key) != value:
                target.setSetting(key, value)
                if target.getSetting(key) != value:
                    raise RuntimeError('Could not save provider preferences')
    except Exception:
        for key, value in previous.items():
            if target.getSetting(key) != value:
                target.setSetting(key, value)
        raise
