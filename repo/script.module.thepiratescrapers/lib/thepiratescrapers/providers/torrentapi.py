# Adapted from CocoScrapers 1.0.11-1 by KodiPirate on 2026-12-27. See NOTICE.txt.
# modified by Venom for Fenomscrapers (updated 7-19-2022)
"""
	Fenomscrapers Project
"""

import re
from json import loads as jsloads
from urllib.parse import unquote_plus
from .. import client, source_utils

class source:
	priority = 1
	pack_capable = True
	hasMovies = True
	hasEpisodes = True
	def __init__(self):
		self.language = ['en']
		self.base_link = "https://torrentapi.org"

		self.tvshowsearch = "https://torrentapi.org/pubapi_v2.php?app_id=ThePirateScrapers&token={0}&mode=search&search_imdb={1}&search_string={2}&ranked=0&limit=100&format=json_extended" # imdb_id + string query
		self.msearch = "https://torrentapi.org/pubapi_v2.php?app_id=ThePirateScrapers&token={0}&mode=search&search_imdb={1}&ranked=0&limit=100&format=json_extended"
		self.getToken_url = "https://torrentapi.org/pubapi_v2.php?app_id=ThePirateScrapers&get_token=get_token"
		self.min_seeders = 0

	def _get_token(self):
		return jsloads(client.request(self.getToken_url, timeout=5))['token']

	def sources(self, data, hostDict):
		sources = []
		if not data: return sources
		sources_append = sources.append
		try:
			key = client.once(self._get_token)
			aliases = data['aliases']
			year = data['year']
			if 'tvshowtitle' in data:
				title = data['tvshowtitle'].replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
				episode_title = data['title']
				hdlr = 'S%02dE%02d' % (int(data['season']), int(data['episode']))
				years = None
				search_link = self.tvshowsearch.format(key, data['imdb'], hdlr)
			else:
				title = data['title'].replace('&', 'and').replace('/', ' ').replace('$', 's')
				episode_title = None
				hdlr = year
				years = [str(int(year)-1), str(year), str(int(year)+1)]
				search_link = self.msearch.format(key, data['imdb'])

			results = client.request(search_link, timeout=5)
			rjson = jsloads(results)
			if 'torrent_results' not in rjson: return sources
			files = rjson['torrent_results']
			undesirables = source_utils.get_undesirables()
			check_foreign_audio = source_utils.check_foreign_audio()
		except Exception:
			source_utils.scraper_error('TORRENTAPI')
			return sources

		for file in files:
			try:
				url = file["download"].split('&tr')[0]
				hash = re.search(r'btih:(.*?)&', url, re.I).group(1)
				name = source_utils.clean_name(unquote_plus(file["title"]))

				if not source_utils.check_title(title, aliases, name, hdlr, year, years): continue
				name_info = source_utils.info_from_name(name, title, year, hdlr, episode_title)
				if source_utils.remove_lang(name_info, check_foreign_audio): continue
				if undesirables and source_utils.remove_undesirables(name_info, undesirables): continue

				if not episode_title: #filter for eps returned in movie query (rare but movie and show exists for Run in 2020)
					ep_strings = [r'[.-]s\d{2}e\d{2}([.-]?)', r'[.-]s\d{2}([.-]?)', r'[.-]season[.-]?\d{1,2}[.-]?']
					name_lower = name.lower()
					if any(re.search(item, name_lower) for item in ep_strings): continue

				try:
					seeders = int(file["seeders"])
					if self.min_seeders > seeders: continue
				except Exception: seeders = 0

				quality, info = source_utils.get_release_quality(name_info, url)
				try:
					dsize, isize = source_utils.convert_size(file["size"], to='GB')
					info.insert(0, isize)
				except Exception: dsize = 0
				info = ' | '.join(info)

				sources_append({'provider': 'torrentapi', 'source': 'torrent', 'seeders': seeders, 'hash': hash, 'name': name, 'name_info': name_info,
											'quality': quality, 'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize})
			except Exception:
				source_utils.scraper_error('TORRENTAPI')
		return sources

	def sources_packs(self, data, hostDict, search_series=False, total_seasons=None, bypass_filter=False):
		sources = []
		if search_series: return sources # torrentapi does not have showPacks
		if not data: return sources
		sources_append = sources.append
		try:
			key = client.once(self._get_token)
			title = data['tvshowtitle'].replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
			aliases = data['aliases']
			year = data['year']
			season = data['season']
			season_xx = season.zfill(2)
			search_link = self.tvshowsearch.format(key, data['imdb'], 'S%s' % season_xx)
			results = client.request(search_link, timeout=5)
			rjson = jsloads(results)
			if 'torrent_results' not in rjson: return sources
			files = rjson['torrent_results']
			undesirables = source_utils.get_undesirables()
			check_foreign_audio = source_utils.check_foreign_audio()
		except Exception:
			source_utils.scraper_error('TORRENTAPI')
			return sources

		for file in files:
			try:
				url = file["download"].split('&tr')[0]
				hash = re.search(r'btih:(.*?)&', url, re.I).group(1)
				name = source_utils.clean_name(unquote_plus(file["title"]))

				episode_start, episode_end = 0, 0
				if not bypass_filter:
					valid, episode_start, episode_end = source_utils.filter_season_pack(title, aliases, year, season, name)
					if not valid: continue
				package = 'season'

				name_info = source_utils.info_from_name(name, title, year, season=season, pack=package)
				if source_utils.remove_lang(name_info, check_foreign_audio): continue
				if undesirables and source_utils.remove_undesirables(name_info, undesirables): continue
				try:
					seeders = int(file["seeders"])
					if self.min_seeders > seeders: continue
				except Exception: seeders = 0

				quality, info = source_utils.get_release_quality(name_info, url)
				try:
					dsize, isize = source_utils.convert_size(file["size"], to='GB')
					info.insert(0, isize)
				except Exception: dsize = 0
				info = ' | '.join(info)

				item = {'provider': 'torrentapi', 'source': 'torrent', 'seeders': seeders, 'hash': hash, 'name': name, 'name_info': name_info, 'quality': quality,
							'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize, 'package': package}
				if episode_start: item.update({'episode_start': episode_start, 'episode_end': episode_end}) # for partial season packs
				sources_append(item)
			except Exception:
				source_utils.scraper_error('TORRENTAPI')
		return sources
