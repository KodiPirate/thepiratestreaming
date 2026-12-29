"""Settings actions. Source searches do not start a Kodi service."""
import json
import sys

import xbmcaddon
import xbmcgui

from thepiratescrapers import ADDON_ID, PROVIDERS, pack_sources
from thepiratescrapers.filters import read_words


def main(action):
    addon = xbmcaddon.Addon(ADDON_ID)
    label = addon.getLocalizedString
    dialog = xbmcgui.Dialog()
    if action in ('enable', 'disable', 'packs'):
        enabled = pack_sources() if action == 'packs' else PROVIDERS if action == 'enable' else ()
        for name in PROVIDERS:
            key = 'provider.' + name
            if addon.getSettingBool(key) != (name in enabled):
                addon.setSettingBool(key, name in enabled)
        return
    if action == 'keywords':
        from thepiratescrapers.source_utils import UNDESIRABLES
        disabled = set(read_words(addon, 'filter.excluded'))
        words = sorted(set(UNDESIRABLES))
        selected = dialog.multiselect(label(32046), words, preselect=[i for i, word in enumerate(words) if word not in disabled])
        if selected is not None:
            omitted = sorted(set(words) - {words[i] for i in selected})
            addon.setSetting('filter.excluded', json.dumps(omitted, ensure_ascii=False))
        return
    words = read_words(addon, 'filter.custom')
    if action == 'edit':
        text = dialog.input(label(32005), defaultt=', '.join(words))
        if not text.strip():
            return
        words = sorted({item.strip().lower() for item in text.split(',') if item.strip()})
    elif action in ('remove', 'clear'):
        if not words:
            dialog.notification(addon.getAddonInfo('name'), label(32003))
            return
        if action == 'clear':
            if not dialog.yesno(label(32140), label(32004)):
                return
            words = []
        else:
            selected = dialog.multiselect(label(32049), words)
            if not selected:
                return
            words = [word for i, word in enumerate(words) if i not in selected]
    else:
        addon.openSettings()
        return
    addon.setSetting('filter.custom', json.dumps(words, ensure_ascii=False))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '')
