# -*- coding: utf-8 -*-
import sqlite3
from contextlib import closing

from caches.base_cache import connect_database, get_timestamp


class DebridCache:
    def get_many(self, hash_list):
        if not hash_list:
            return []
        try:
            rows = []
            now = get_timestamp()
            with closing(connect_database('debridcache_db', timeout=0.05)) as db:
                # Leave room for the timestamp on builds with SQLite's 999-variable limit.
                for start in range(0, len(hash_list), 900):
                    batch = hash_list[start:start + 900]
                    marks = ','.join('?' for _ in batch)
                    rows.extend(db.execute('SELECT hash, debrid, cached, expires FROM debrid_data '
                                           'WHERE expires > ? AND hash IN (%s)' % marks, [now, *batch]))
            return rows
        except sqlite3.Error:
            return []

    def set_many(self, hash_list, debrid, expires=24):
        if not hash_list:
            return
        try:
            until = get_timestamp(expires)
            rows = [(key, debrid, status, until) for key, status in hash_list]
            with closing(connect_database('debridcache_db', timeout=0.05)) as db, db:
                db.execute('BEGIN')
                db.executemany('INSERT OR REPLACE INTO debrid_data VALUES (?, ?, ?, ?)', rows)
        except sqlite3.Error:
            return False
        return True

    def clear_debrid_results(self, debrid):
        return self._delete(' WHERE debrid=?', (debrid,))

    def clear_cache(self):
        return self._delete('', ())

    def clean_database(self):
        return self._delete(' WHERE expires<=?', (get_timestamp(),))

    @staticmethod
    def _delete(clause, args):
        try:
            with closing(connect_database('debridcache_db', timeout=0.05)) as db:
                db.execute('DELETE FROM debrid_data' + clause, args)
                db.execute('VACUUM')
            return True
        except sqlite3.Error:
            return False


debrid_cache = DebridCache()
