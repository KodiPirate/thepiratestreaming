"""Take one filter snapshot for all of the providers in a search."""
import json

import xbmcaddon
import xbmcgui

from . import ADDON_ID, client


def snapshot(ignore_filters=None):
    if ignore_filters is None:
        ignore_filters = xbmcgui.Window(10000).getProperty('fs_filterless_search') == 'true'
    if ignore_filters:
        return (), False
    addon = xbmcaddon.Addon(ADDON_ID)
    keywords = ()
    if addon.getSettingBool('filter.undesirables'):
        from .source_utils import UNDESIRABLES
        disabled = set(read_words(addon, 'filter.excluded'))
        custom = read_words(addon, 'filter.custom')
        keywords = tuple(sorted((set(UNDESIRABLES) - disabled) | set(custom)))
    return keywords, addon.getSettingBool('filter.foreign.single.audio')


def read_words(addon, key):
    try:
        words = json.loads(addon.getSetting(key) or '[]')
    except ValueError:
        return []
    if not isinstance(words, list):
        return []
    return [word for word in words if isinstance(word, str) and word]


def get_undesirables():
    return (client.current_filters() or snapshot())[0]


def check_foreign_audio():
    return (client.current_filters() or snapshot())[1]
