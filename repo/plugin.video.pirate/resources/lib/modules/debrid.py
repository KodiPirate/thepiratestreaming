# -*- coding: utf-8 -*-
from caches.debrid_cache import debrid_cache
from apis.real_debrid_api import RealDebridAPI
from apis.premiumize_api import PremiumizeAPI
from apis.alldebrid_api import AllDebridAPI
from apis.torbox_api import TorBoxAPI
from modules.kodi_utils import show_busy_dialog, hide_busy_dialog, notification
from modules.settings import enabled_debrids_check
# from modules.kodi_utils import logger

def debrid_enabled():
	return [
	i[0] for i in [('Real-Debrid', 'rd'), ('Premiumize.me', 'pm'), ('AllDebrid', 'ad'), ('TorBox', 'tb')] if enabled_debrids_check(i[1])]

def debrid_for_ext_cache_check(enabled_debrid=None):
	if not enabled_debrid: enabled_debrid = debrid_enabled()
	return any(i in ['Real-Debrid', 'AllDebrid'] for i in enabled_debrid)

def manual_add_magnet_to_cloud(params):
	show_busy_dialog()
	if params['provider'] == 'AllDebrid':
		try:
			provider = AllDebridAPI()
			result = provider.create_transfer(params['magnet_url'])
			provider.clear_cache()
		finally:
			hide_busy_dialog()
		if not result: notification('AllDebrid magnet submission failed. Check the Kodi log for the provider error.')
		else: notification('Success')
		return
	debrid_list_modules = [('Real-Debrid', RealDebridAPI), ('Premiumize.me', PremiumizeAPI), ('AllDebrid', AllDebridAPI), ('TorBox', TorBoxAPI)]
	function = [i[1] for i in debrid_list_modules if i[0] == params['provider']][0]
	provider = function()
	try:
		result = provider.create_transfer(params['magnet_url'])
		provider.clear_cache()
	except Exception:
		result = None
	finally:
		hide_busy_dialog()
	if isinstance(result, dict): success = result.get('status') == 'success'
	else: success = bool(result) and result != 'failed'
	if not success: notification('Failed')
	else: notification('Success')

def query_local_cache(hash_list):
	return debrid_cache.get_many(hash_list) or []

def cached_check(hash_list, cached_hashes, debrid):
	status = {row[0]: row[2] for row in cached_hashes if row[1] == debrid}
	cached = [key for key in hash_list if status.get(key) == 'True']
	unchecked = [key for key in hash_list if key not in status]
	return cached, unchecked

def _cache_status(service, keys, response):
	"""Return confirmed states only. A failed request says nothing about availability."""
	if not isinstance(response, dict) or response.get('error') or response.get('success') is False or response.get('status') == 'error':
		return {}
	if service == 'rd':
		return {key: bool(response[key].get('rd')) for key in keys if isinstance(response.get(key), dict)
				and isinstance(response[key].get('rd'), list)}
	if service == 'ad':
		rows = response.get('magnets')
		if not isinstance(rows, list) or len(rows) != len(keys): return {}
		return {key: item['instant'] for key, item in zip(keys, rows) if isinstance(item, dict)
				and isinstance(item.get('instant'), bool) and item.get('hash', key).lower() == key}
	if service == 'pm':
		rows = response.get('response')
		if not isinstance(rows, list) or len(rows) != len(keys): return {}
		return {key: value for key, value in zip(keys, rows) if isinstance(value, bool)}
	rows = response.get('data')
	if not isinstance(rows, list) or not all(isinstance(item, dict) and isinstance(item.get('hash'), str) for item in rows):
		return {}
	found = {item['hash'].lower() for item in rows}
	if not found.issubset(keys): return {}
	return {key: key in found for key in keys}

def check_availability(provider, hash_list, cached_hashes, stopped):
	service, factory = {'Real-Debrid': ('rd', RealDebridAPI), 'AllDebrid': ('ad', AllDebridAPI),
						'Premiumize.me': ('pm', PremiumizeAPI), 'TorBox': ('tb', TorBoxAPI)}[provider]
	hits, unchecked = cached_check(hash_list, cached_hashes, service)
	confirmed = {}
	if unchecked and not stopped():
		# Use the account's own client. Never send account tokens to a scraper.
		client = factory()
		for index in range(0, len(unchecked), 100):
			if stopped(): break
			keys = unchecked[index:index + 100]
			try: status = _cache_status(service, keys, client.check_cache(keys))
			except Exception: break
			if not status: break
			confirmed.update(status)
	# Optional checks may be unsupported. In that case retain normal resolution.
	if service in ('rd', 'ad'):
		hits.extend(key for key in unchecked if key not in confirmed)
	hits.extend(key for key, available in confirmed.items() if available)
	return set(hits), service, [(key, str(value)) for key, value in confirmed.items()]
