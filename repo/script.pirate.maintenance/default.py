#!/usr/bin/python
# -*- coding: utf-8 -*-

import sys

import xbmc

from resources.lib.maintenance import run_manual


def get_action():
    for argument in sys.argv[1:]:
        if argument.lower().startswith("action="):
            return argument.split("=", 1)[1].lower()
    return "menu"


action = get_action()
if action in ("menu", "cleanup"):
    run_manual(direct=action == "cleanup")
else:
    xbmc.log("The Pirate Maintenance: unsupported action", xbmc.LOGWARNING)
