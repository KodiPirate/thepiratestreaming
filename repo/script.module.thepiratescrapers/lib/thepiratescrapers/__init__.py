"""CocoScrapers-compatible entry points for The Pirate."""
from importlib import import_module

import xbmc
import xbmcaddon

ADDON_ID = 'script.module.thepiratescrapers'
PROVIDERS = (
    '1337x', 'bitcq', 'bitlord', 'bitsearch', 'ext', 'extratorrent', 'eztv',
    'glodls', 'ibit', 'isohunt2', 'kickass2', 'limetorrents', 'magnetdl', 'nyaa',
    'piratebay', 'torlock', 'torrentapi', 'torrentdownload', 'torrentfunk',
    'torrentgalaxy', 'torrentio', 'torrentproject2', 'torrentz2', 'yourbittorrent', 'ytsmx',
)


def sources(specified_folders=None, ret_all=False):
    if specified_folders and 'torrents' not in specified_folders:
        return []
    addon = xbmcaddon.Addon(ADDON_ID)
    result = []
    for name in PROVIDERS:
        if not ret_all and not addon.getSettingBool('provider.' + name):
            continue
        try:
            module = import_module('.providers.' + name, __name__)
            result.append((name, module.source))
        except (ImportError, AttributeError, SyntaxError) as exc:
            xbmc.log('ThePirateScrapers: cannot load %s (%s)' % (name, type(exc).__name__), xbmc.LOGWARNING)
    return result


def pack_sources(sourceSubFolder='torrents'):
    return [name for name, factory in sources([sourceSubFolder], ret_all=True) if factory.pack_capable]
