# The Pirate Maintenance

Open Maintenance to compare total storage with the files eligible for removal. Select installer ZIPs or thumbnails for a targeted cleanup. **Clean now** covers all categories. Confirm the estimate before removal. Results count verified deletions and their file sizes. Actual free space can differ.

## Startup and warnings

Startup cleanup is enabled. The first time files qualify, choose to allow recurring cleanup, skip this launch or turn it off. Startup thumbnail cleanup is off by default.

The service waits 30 seconds for Kodi to start and requires 10 seconds of inactivity. It retries after playback, installation or other background work. Storage checks run independently every six hours, with one reminder per category per week. The editable defaults are 50 ZIPs or 200 MiB of installers, and 500 MiB of thumbnails.

## Cleanup rules

- Installer ZIPs must match their embedded add-on ID and version. A 15-minute grace period protects recent installations.
- Interrupted packages need a matching installed add-on and ZIP header. Other temporary files must match Kodi playback or listing caches, incomplete Pirate logo files or completed shortcut imports. A 24-hour buffer protects recent work.
- Only hashed thumbnails at least 24 hours old and absent from all local texture indexes qualify. Missing, unreadable or changing indexes block removal. **Refresh Pirate artwork** is a separate manual action for cached branding.

## 1.0.11

Background TV Guide refreshes no longer interrupt cleanup. Maintenance still waits while Kodi opens the guide, plays media or installs add-ons.

After a successful startup check, a banner shows the file count and space freed for 15 seconds or “Nothing to clean” for 5 seconds. It closes automatically on Home and while browsing. Playback and busy dialogs delay the banner without repeating cleanup.

## 1.0.10

Startup and manual cleanup now share the same checks. Busy launches retry. The menu shows eligible files and the last successful cleanup. Thumbnail cleanup keeps indexed artwork.

KodiPirate licenses the original Pirate Maintenance code in this edition under GPL-3.0-only (see LICENSE). Earlier releases retain their GPL v2.0 license (see COPYING-GPL-2.0.txt). Pirate artwork is copyright The Pirate Streaming, all rights reserved.

EZ Maintenance+ was inspected as a functional reference. Pirate Maintenance uses its own implementation and has no dependency on EZ Maintenance+.
