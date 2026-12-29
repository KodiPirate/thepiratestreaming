# -*- coding: utf-8 -*-
import json
import math
import re
from collections import Counter, deque
from contextlib import nullcontext
from hashlib import sha256
from queue import Empty, Queue
from threading import BoundedSemaphore, Event, Thread
from time import monotonic

from caches.debrid_cache import debrid_cache
from caches.external_cache import external_cache
from caches.settings_cache import get_setting
from modules import kodi_utils, source_utils
from modules.debrid import check_availability, query_local_cache
from modules.utils import clean_file_name

MAX_WORKERS = 6
# Cancelled sockets may still be unwinding when the next search starts.
_PROVIDER_SLOTS = BoundedSemaphore(MAX_WORKERS)
_ACCOUNT_SLOTS = BoundedSemaphore(4)
MAGNET = re.compile(r'^magnet:\?xt=urn:btih:([0-9a-f]{40})(?:&|$)', re.I)


class source:
	def __init__(self, meta, source_dict, active_debrid, external_cache_check, internal_scrapers, prescrape_sources,
				 progress_dialog, disabled_ext_ignored=False, module_id='external', ignore_filters=False):
		self.meta, self.source_dict, self.module_id = meta, source_dict, module_id
		self.active_debrid, self.external_cache_check = active_debrid, external_cache_check
		self.internal = list(internal_scrapers)
		self.internal_results = list(prescrape_sources)
		self.monitor = kodi_utils.kodi_monitor()
		self.progress_dialog = progress_dialog
		self.background = meta.get('background', False)
		self.counts = Counter(item.get('quality') for item in self.internal_results)
		self.timeout = 60 if disabled_ext_ignored else int(get_setting('fenlight.results.timeout', '20'))
		self.session, self.filters = None, None
		self.ignore_filters = ignore_filters

	def results(self, info):
		if not self.source_dict or self._cancelled(): return []
		try:
			self.media_type, self.tmdb_id = info['media_type'], str(info['tmdb_id'])
			self.title, self.year = source_utils.normalize(info['title']), str(info['year'])
			self.single_expiry, self.season_expiry, self.show_expiry = info['expiry_times']
			self.data = {'imdb': info['imdb_id'], 'title': self.title, 'aliases': info['aliases'], 'year': self.year}
			self.season = self.episode = ''
			self.season_packs = self.show_packs = False
			if self.media_type != 'movie':
				self.season, self.episode = int(info['season']), int(info['episode'])
				self.total_seasons = info['total_seasons']
				self.season_packs, self.show_packs = source_utils.pack_enable_check(self.meta, self.season, self.episode)
				try:
					self.season_divider = next(max(1, int(item['episode_count'])) for item in self.meta.get('season_data') or ()
											   if int(item['season_number']) == self.season)
				except (StopIteration, KeyError, TypeError, ValueError): self.season_divider = 1
				try: self.show_divider = max(1, int(self.meta.get('total_aired_eps') or 1))
				except (TypeError, ValueError): self.show_divider = 1
				self.data.update(tvdb=info['tvdb_id'], tvshowtitle=self.title, title=source_utils.normalize(info['ep_name']),
								 season=str(self.season), episode=str(self.episode))
		except (KeyError, ValueError, TypeError): return []
		self.namespace = self.module_id
		if self.module_id == 'script.module.thepiratescrapers':
			from thepiratescrapers import client, filters
			self.session, self.filters = client.search_session, filters.snapshot(self.ignore_filters)
			self.namespace += ':' + sha256(repr(self.filters).encode()).hexdigest()[:16]
		return self.get_sources()

	def _cancelled(self):
		return self.monitor.abortRequested() or (not self.background and self.progress_dialog.iscanceled())

	def _progress(self, names, percent):
		counts = self.counts
		sd = sum(counts[key] for key in ('SD', 'CAM', 'TELE', 'SYNC'))
		self.progress_dialog.update_scraper(sd, counts['720p'], counts['1080p'], counts['4K'],
											sum(counts.values()), ', '.join(names).upper(), percent)

	def _run(self, tasks, work, timeout, include_internal=False):
		"""Workers return batches. Only this caller publishes results or writes caches."""
		start, stop = monotonic(), Event()
		deadline = start + timeout
		queue, pending, remaining = Queue(), deque(tasks.items()), dict.fromkeys(tasks)

		def stopped():
			return stop.is_set() or monotonic() >= deadline

		slots = _PROVIDER_SLOTS if include_internal else _ACCOUNT_SLOTS

		def worker():
			try:
				while not stopped():
					try: name, value = pending.popleft()
					except IndexError: return
					try:
						for batch in work(name, value, deadline, stopped):
							if stopped(): return
							queue.put((name, batch))
					except Exception as exc:
						if not stopped(): kodi_utils.logger('Scraper', '%s (%s)' % (name, type(exc).__name__))
					finally:
						queue.put((name, None))
			finally:
				slots.release()

		threads, refresh, received = [], start, False
		try:
			while not self._cancelled() and not stopped():
				while pending and len(threads) < MAX_WORKERS and slots.acquire(blocking=False):
					try:
						thread = Thread(target=worker, name='PirateScraper')
						thread.start()
						threads.append(thread)
					except RuntimeError:
						slots.release()
						break
				now = monotonic()
				# Keep Next Up responsive once the faster providers have returned.
				if self.background and include_internal and received and len(remaining) <= 5:
					deadline = min(deadline, start + 2.5)
				if not self.background and (now >= refresh or not remaining):
					if include_internal: self._internal_progress()
					names = list(remaining) + (self.internal if include_internal else [])
					self._progress(names, int(100 * (now - start) / timeout))
					refresh = now + 0.1
				if not remaining and (self.background or not include_internal or not self.internal): break
				try: name, batch = queue.get(timeout=min(0.04, max(0, deadline - now)))
				except Empty: continue
				if batch is None: del remaining[name]
				elif not self._cancelled() and not stopped():
					received = True
					yield name, batch
		finally:
			stop.set()
			# An outstanding socket may need its read timeout. Never wait for it on Back.
			if not remaining:
				for thread in threads: thread.join()

	def _internal_progress(self):
		for name in self.internal[:]:
			key = 'fenlight.internal_results.%s' % name
			value = kodi_utils.get_property(key)
			if not value: continue
			self.internal.remove(name)
			if value == 'checked': continue
			try: rows = json.loads(value)
			except ValueError: continue
			if isinstance(rows, list):
				self.internal_results.extend(rows)
				self.counts.update(item.get('quality') for item in rows if isinstance(item, dict))
			kodi_utils.set_property(key, 'checked')

	def _provider(self, name, factory, deadline, stopped):
		# The three parsers can share one connection and one identical response.
		with self.session(deadline, stopped, self.filters) if self.session else nullcontext() as search:
			jobs = [('', self.season, self.episode, self.single_expiry)]
			if self.season_packs and getattr(factory, 'pack_capable', False):
				jobs.append(('season', self.season, '', self.season_expiry))
				if self.show_packs: jobs.append(('show', '', '', self.show_expiry))
			for pack, season, episode, expiry in jobs:
				if stopped(): return
				key = (self.namespace + ':' + name, self.media_type, self.tmdb_id, self.title, self.year, season, episode)
				rows = external_cache.get(*key)
				if stopped(): return
				write = False
				if rows is None:
					try:
						instance = factory()
						if not pack: raw = instance.sources(self.data.copy(), [])
						elif pack == 'season': raw = instance.sources_packs(self.data.copy(), [])
						else: raw = instance.sources_packs(self.data.copy(), [], search_series=True, total_seasons=self.total_seasons)
						if stopped(): return
						rows = self.process_sources(name, raw)
						write = rows and (not search or not search.errors)
					except Exception as exc:
						if not stopped(): kodi_utils.logger('Scraper', '%s (%s)' % (name, type(exc).__name__))
						continue
				if rows: yield pack, rows, key if write else None, expiry

	def get_sources(self):
		capability = 'hasMovies' if self.media_type == 'movie' else 'hasEpisodes'
		tasks = {name: factory for name, factory in self.source_dict if getattr(factory, capability, True)}
		if not self.background: kodi_utils.hide_busy_dialog()
		results = {}
		for name, (pack, rows, key, expiry) in self._run(tasks, self._provider, self.timeout, include_internal=True):
			if key: external_cache.set(*key, rows, expiry)
			for row in rows:
				try:
					if pack == 'season' and 'episode_start' in row and not int(row['episode_start']) <= self.episode <= int(row['episode_end']): continue
					if pack == 'show' and int(row['last_season']) < self.season: continue
					if row['hash'] in results: continue
					self.counts[row['quality']] += 1
					results[row['hash']] = row
				except (KeyError, TypeError, ValueError): continue
		if not results or self._cancelled(): return []
		return self.process_results(results)

	def process_results(self, results):
		hashes = list(results)
		tasks = {name: None for name in self.active_debrid}
		direct = set() if self.external_cache_check else {'Real-Debrid', 'AllDebrid'}
		status = {name: results.keys() for name in tasks if name in direct}
		for name in status: tasks.pop(name)
		if tasks:
			cached = query_local_cache(hashes)
			self.counts = Counter(item.get('quality') for item in self.internal_results if isinstance(item, dict))

			def check(name, value, deadline, stopped):
				yield check_availability(name, hashes, cached, stopped)

			for name, (hits, service, updates) in self._run(tasks, check, 20):
				if updates: debrid_cache.set_many(updates, service)
				self.counts.update(results[key]['quality'] for key in hits)
				status[name] = hits
		if self._cancelled(): return []
		return [dict(row, cache_provider=name if key in status[name] else 'Uncached %s' % name, debrid=name)
				for name in self.active_debrid if name in status for key, row in results.items()]

	def process_sources(self, provider, sources):
		results = {}
		for raw in sources or ():
			try:
				key = raw['hash'].lower()
				match = MAGNET.match(raw['url'])
				if not match or match.group(1).lower() != key or key in results: continue
				display = clean_file_name(source_utils.normalize(raw['name'].replace('html', ' ').replace('+', ' ').replace('-', ' ')))
				if 'name_info' in raw: quality, extra = source_utils.get_file_info(name_info=raw['name_info'])
				else: quality, extra = source_utils.get_file_info(url=raw['url'])
				size = float(raw.get('size') or 0)
				if not math.isfinite(size) or size < 0: continue
				if 'package' in raw and provider not in ('torrentio', 'knightcrawler', 'selfhosted'):
					size /= self.season_divider if raw['package'] == 'season' else self.show_divider
				results[key] = dict(raw, hash=key, provider=provider, display_name=display, external=True, scrape_provider='external',
									extraInfo=extra, quality=quality, size_label='%.2f GB' % size, size=round(size, 2),
									seeders=int(raw.get('seeders') or 0))
			except (AttributeError, KeyError, ValueError, TypeError, OverflowError): continue
		return list(results.values())
