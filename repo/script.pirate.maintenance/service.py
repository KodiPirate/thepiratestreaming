#!/usr/bin/python
# -*- coding: utf-8 -*-

import time

import xbmc

from resources.lib.housekeeping import Interrupted
from resources.lib.maintenance import ADDON, SCAN_INTERVAL, automatic, log, show_startup_result, timestamp

STARTUP_DELAY = 30
RETRY_DELAY = 30


def run():
    monitor = xbmc.Monitor()
    if monitor.waitForAbort(STARTUP_DELAY):
        return
    pending = ADDON.getSettingBool("startup_cleanup")
    remaining = timestamp("last_storage_check") + SCAN_INTERVAL - time.time()
    next_scan = time.monotonic() + max(0, remaining)
    deferred = None
    receipt = None
    while not monitor.abortRequested():
        pending = pending and ADDON.getSettingBool("startup_cleanup")
        due = ADDON.getSettingBool("storage_monitor") and time.monotonic() >= next_scan
        wait = 300
        # Do not keep inventorying a large profile while waiting to ask for
        # consent. Monitoring remains independent of the startup choice.
        ready = pending and (ADDON.getSettingBool("startup_consent")
                             or xbmc.getCondVisibility("Window.IsActive(home)"))
        if pending and not ready:
            wait = RETRY_DELAY
        if ready or due:
            try:
                result = automatic(monitor, ready, due)
            except Interrupted as exc:
                # A busy startup, installer or playback can outlast any fixed
                # deadline. Keep the pass pending until an actual idle window.
                if deferred != exc.args and not monitor.abortRequested():
                    log("Deferred while Kodi is busy (%s)" % exc.args[0])
                deferred = exc.args
                wait = RETRY_DELAY
            except Exception as exc:
                log("Maintenance unavailable (%s)" % type(exc).__name__, xbmc.LOGWARNING)
            else:
                if ready:
                    pending = False
                    receipt = result
                deferred = None
                if due:
                    next_scan = time.monotonic() + SCAN_INTERVAL
        if receipt and not monitor.abortRequested():
            try:
                if show_startup_result(monitor, receipt):
                    receipt = None
                else:
                    wait = RETRY_DELAY
            except Exception as exc:
                log("Could not show cleanup result (%s)" % type(exc).__name__, xbmc.LOGWARNING)
                receipt = None
        if monitor.waitForAbort(wait):
            return


if __name__ == "__main__":
    run()
