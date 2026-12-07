"""1.25.0 (G-41): every COREI database session runs in UTC, whatever the server's or the database's own time zone is.

An Indian host commonly runs PostgreSQL in Asia/Kolkata. Before 1.25.0 a session there returned timestamps in +05:30
and evaluated `::date` / `current_date` in IST; the outage backfill test stored no broker bars and backtest times came
back as +05:30. The unit part needs no database; the integration part needs COREI_TEST_DATABASE_URL.
"""
from __future__ import annotations

import os
import unittest
from datetime import timedelta

import psycopg
import psycopg.sql

from corei_os_mini import persistence


class Options(unittest.TestCase):
    def test_utc_added_to_a_plain_url(self):
        self.assertEqual(persistence.utc_options('postgresql://u@localhost/db'), '-c TimeZone=UTC')

    def test_url_options_are_kept(self):
        url = 'postgresql://u@localhost/db?options=-csearch_path%3Dmine'
        self.assertEqual(persistence.utc_options(url), '-csearch_path=mine -c TimeZone=UTC')


@unittest.skipUnless(os.getenv('COREI_TEST_DATABASE_URL'), 'Set COREI_TEST_DATABASE_URL for PostgreSQL integration tests')
class Session(unittest.TestCase):
    def test_session_is_utc_even_when_the_database_default_is_ist(self):
        url = os.environ['COREI_TEST_DATABASE_URL']
        with psycopg.connect(url, autocommit=True) as admin:
            name = admin.execute('SELECT current_database()').fetchone()[0]
        with psycopg.connect(url) as fresh:   # the effective default of a new session (CI sets it to Asia/Kolkata)
            before = fresh.execute('SHOW timezone').fetchone()[0]
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(psycopg.sql.SQL("ALTER DATABASE {} SET timezone TO 'Asia/Kolkata'").format(psycopg.sql.Identifier(name)))
        try:
            with psycopg.connect(url) as raw:   # what an unpinned session sees
                self.assertEqual(raw.execute('SHOW timezone').fetchone()[0], 'Asia/Kolkata')
            with persistence._connect(url) as db:
                self.assertEqual(db.execute('SHOW timezone').fetchone()['TimeZone'], 'UTC')
                row = db.execute("SELECT '2026-12-07 23:30:00+00'::timestamptz AS t, ('2026-12-07 23:30:00+00'::timestamptz)::date AS d").fetchone()
                self.assertEqual(row['t'].utcoffset(), timedelta(0))
                self.assertEqual(str(row['d']), '2026-12-07')   # IST would make it the 8th
        finally:
            with psycopg.connect(url, autocommit=True) as admin:
                admin.execute(psycopg.sql.SQL('ALTER DATABASE {} SET timezone TO {}').format(psycopg.sql.Identifier(name), psycopg.sql.Literal(before)))

