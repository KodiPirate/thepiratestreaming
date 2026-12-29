# -*- coding: utf-8 -*-
import ast
import json
import sqlite3
from contextlib import closing

from caches.base_cache import connect_database, get_timestamp

KEY = 'provider=? AND db_type=? AND tmdb_id=? AND title=? AND year=? AND season=? AND episode=?'


class ExternalCache:
    def get(self, source, media_type, tmdb_id, title, year, season, episode):
        key = (source, media_type, tmdb_id, title, year, season, episode)
        try:
            with closing(connect_database('external_db', timeout=0.05)) as db:
                row = db.execute('SELECT results, expires FROM results_data WHERE ' + KEY, key).fetchone()
                if not row:
                    return None
                if row[1] <= get_timestamp():
                    db.execute('DELETE FROM results_data WHERE ' + KEY + ' AND expires<=?', key + (get_timestamp(),))
                    return None
            try:
                results = json.loads(row[0])
            except ValueError:
                # Older versions stored Python literals. Never execute cached code.
                results = ast.literal_eval(row[0])
            if isinstance(results, list) and all(isinstance(item, dict) for item in results):
                return results
        except (sqlite3.Error, SyntaxError, TypeError, ValueError, RecursionError):
            return None

    def set(self, source, media_type, tmdb_id, title, year, season, episode, results, expire_time):
        try:
            payload = json.dumps(results, separators=(',', ':'), allow_nan=False)
            values = (source, media_type, tmdb_id, title, year, season, episode,
                      payload, int(get_timestamp(expire_time)))
            with closing(connect_database('external_db', timeout=0.05)) as db:
                db.execute('INSERT OR REPLACE INTO results_data VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', values)
        except (sqlite3.Error, TypeError, ValueError):
            return False
        return True

    def delete_cache_single(self, media_type, tmdb_id):
        return self._delete(' WHERE db_type=? AND tmdb_id=?', (media_type, tmdb_id))

    def clear_cache(self):
        return self._delete('', (), compact=True)

    def clean_database(self):
        return self._delete(' WHERE expires<=?', (get_timestamp(),), compact=True)

    @staticmethod
    def _delete(clause, args, compact=False):
        try:
            with closing(connect_database('external_db', timeout=0.05)) as db:
                db.execute('DELETE FROM results_data' + clause, args)
                if compact:
                    db.execute('VACUUM')
            return True
        except sqlite3.Error:
            return False


external_cache = ExternalCache()
