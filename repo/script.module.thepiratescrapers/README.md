# ThePirateScrapers

The Pirate uses this Kodi module to search for movies, episodes, seasons and complete series. Use only providers and content you have permission to access. Index results do not establish distribution rights.

## Setup

Install from The Pirate Repo or install the module ZIP before the video add-on. Kodi supplies Python and the Requests module. No startup service is required.

Open **Settings > Media Sources** in The Pirate. Enable **External scrapers**, select **ThePirateScrapers** and open **Scraper settings** to choose providers and filters. Account authorization and playback stay in the video add-on.

Updating leaves the existing selection alone. The first switch from an enabled CocoScrapers copies provider choices and filters into an unconfigured profile. The original profile stays in place. To go back, select CocoScrapers again.

## Provider interface

The entry point is `thepiratescrapers.sources(specified_folders=['torrents'], ret_all=False)`. It returns pairs of provider names and classes. The host reads `hasMovies`, `hasEpisodes` and `pack_capable`, then calls `sources(data, hostDict)` or `sources_packs(data, hostDict, search_series=False, total_seasons=None)` on an instance.

Register each provider in `PROVIDERS` and add its matching `provider.<name>` switch and label. Keep network calls in `client` and check `client.stopped()` before following another link. The host owns scheduling, duplicate removal and persistent result caches. A provider session lasts one search and shares no cookies with other providers.

See [NOTICE.txt](NOTICE.txt) for upstream credits and [LICENSE](LICENSE) for the terms.
