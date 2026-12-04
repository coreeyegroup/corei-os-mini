"""F&O daily preparation, broker login state and option positions — release 0.94.0.

Evidence for: the preparation waits for a weekday after 08:45 IST and a valid daily login; it syncs every underlying the
account reads and imports holidays on Mondays (or when none are known ahead); a done step is not repeated and a failed one
is retried only after 15 minutes, each outcome kept; the status reports the login (VALID / EXPIRING / EXPIRED / NONE) and the
contract master's age; a scheduled read with no valid login records LOGIN_NEEDED without calling the broker; positions keep
only NFO / BFO legs, map them through the contract master and compute P&L as exact decimals beside the broker's own figure.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from corei_os_mini.fno import positions, prep, scheduler

tf = importlib.import_module('test_fno') if importlib.util.find_spec('test_fno') else importlib.import_module('tests.test_fno')
tmd = tf.tmd
UTC, IST = timezone.utc, timezone(timedelta(hours=5, minutes=30))
MON = date(2026, 12, 7)
at = lambda d, h, m=0: datetime(d.year, d.month, d.day, h, m, tzinfo=IST).astimezone(UTC)   # noqa: E731


class Prep(tmd.MarketData):
    def account(self):
        prov, conn, acct = uuid4(), uuid4(), str(uuid4())
        with self.connect() as db:
            db.execute("INSERT INTO cfg_providers (id, code, name, kind) VALUES (%s,'UPX','Upstox','BROKER')", (prov,))
            db.execute("""INSERT INTO cfg_connections (id,provider_id,code,name,platform,environment,purpose,settings)
                          VALUES (%s,%s,'UPC','Upstox','REST_API','LIVE','BOTH','{"api_base_url":"https://api.upstox.com"}')""", (conn, prov))
            db.execute("INSERT INTO cfg_accounts (id,connection_id,code,name,external_account_id,base_currency) VALUES (%s,%s,'UP1','UP1','UP1','INR')", (acct, conn))
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'NIFTY', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 60}), 201)
        self.ok(self.alice.post('/api/oc/watches', json={'underlying': 'SENSEX', 'expiry_rule': 'NEAREST', 'account_id': acct, 'every_s': 60}), 201)
        return acct

    def login(self, acct, expires):
        with self.connect() as db:
            db.execute("""INSERT INTO cfg_session_tokens(account_id, ciphertext, key_id, obtained_at, expires_at, obtained_by)
                          VALUES (%s, %s, 'k', %s, %s, 'alice') ON CONFLICT (account_id) DO UPDATE SET expires_at=EXCLUDED.expires_at""",
                       (acct, b'not-a-token', expires - timedelta(hours=8), expires))

    def test_daily_preparation_waits_for_login_and_time_and_keeps_outcomes(self):
        acct = self.account()
        self.assertEqual(prep.due_today(at(MON, 9)), [], 'no login: nothing runs')
        self.assertEqual(prep.status(at(MON, 9))['accounts'][0]['login']['status'], 'NONE')
        self.login(acct, at(MON + timedelta(days=1), 3, 30))
        self.assertEqual(prep.due_today(at(MON, 8, 30)), [], 'before 08:45 IST')
        self.assertEqual(prep.due_today(at(MON - timedelta(days=2), 10)), [], 'Saturday')
        self.assertEqual(prep.due_today(at(MON, 9)), [(acct, ('CONTRACTS', 'HOLIDAYS'))])
        synced, fails = [], {'n': 1}

        def sync(actor, account_id, u):
            synced.append(u)
            if u == 'SENSEX' and fails['n']:
                fails['n'] -= 1
                raise RuntimeError('broker said no')
            return {'underlying': u, 'contracts': 100}
        out = prep.run(acct, 'scheduler', at(MON, 9), ('CONTRACTS', 'HOLIDAYS'), sync=sync, holidays=lambda a, x: {'added': 15, 'holidays': 15, 'not_stored': [1, 2]})
        self.assertEqual(sorted(synced), ['NIFTY', 'SENSEX'], 'every underlying the account reads')
        self.assertFalse(out['contracts']['ok'])
        self.assertIn('broker said no', out['contracts']['detail']['SENSEX']['error'])
        self.assertTrue(out['holidays']['ok'])
        self.assertEqual(prep.due_today(at(MON, 9, 10)), [], 'a failed step waits 15 minutes')
        self.assertEqual(prep.due_today(at(MON, 9, 16)), [(acct, ('CONTRACTS',))], 'then only the failed step again')
        prep.run(acct, 'scheduler', at(MON, 9, 16), ('CONTRACTS',), sync=sync)
        self.assertEqual(prep.due_today(at(MON, 9, 30)), [], 'done for the day')
        st = prep.status(at(MON, 9, 30))
        a = st['accounts'][0]
        self.assertEqual((a['code'], sorted(a['underlyings']), a['login']['status']), ('UP1', ['NIFTY', 'SENSEX'], 'VALID'))
        self.assertEqual((a['prep']['contracts']['ok'], a['prep']['contracts']['attempts']), (True, 2))
        self.assertEqual(a['prep']['holidays']['detail']['not_stored'], 2)
        self.assertEqual(prep.status(at(MON + timedelta(days=1), 3, 0))['accounts'][0]['login']['status'], 'EXPIRING')
        self.assertEqual(prep.status(at(MON + timedelta(days=1), 3, 31))['accounts'][0]['login']['status'], 'EXPIRED')
        tue = MON + timedelta(days=1)
        self.login(acct, at(tue + timedelta(days=1), 3, 30))
        self.assertEqual(prep.due_today(at(tue, 9)), [(acct, ('CONTRACTS', 'HOLIDAYS'))], 'no holidays known ahead: import them')
        with self.connect() as db:
            db.execute("INSERT INTO intel_events(id, at, currency, impact, title, source, created_by) VALUES (%s,%s,'NSE','HOLIDAY','h','MANUAL','t')",
                       (uuid4(), at(tue + timedelta(days=20), 0)))
        self.assertEqual(prep.due_today(at(tue, 9)), [(acct, ('CONTRACTS',))], 'holidays known: weekly (Mondays) only')
        b = self.ok(self.alice.get('/api/oc/broker'))
        self.assertEqual(b['accounts'][0]['code'], 'UP1')
        self.ok(self.alice.post('/api/oc/prep/run', json={'account_id': str(uuid4())}), 409)
        self.ok(self.alice.post('/api/oc/prep/run', json={'account_id': acct, 'steps': ['ORDERS']}), 422)

    def test_options_desk_indices_are_synced_too(self):
        """1.3.0: an index an Options desk trades (or picks an expiry for) is in the daily contract download, read or not."""
        acct = self.account()
        body = {'name': 'Options desk', 'template': 'OPTIONS', 'config': {'processing': {'options': {'underlyings': ['NIFTY', 'BANKNIFTY'],
                'expiry_rule': 'CURRENT_WEEK', 'expiry_overrides': {'BANKNIFTY': 'CURRENT_MONTH'}}}}}
        self.ok(self.alice.post('/api/trading/desks', json=body), 201)
        self.login(acct, at(MON + timedelta(days=1), 3, 30))
        synced = []
        prep.run(acct, 'scheduler', at(MON, 9), ('CONTRACTS',), sync=lambda actor, a, u: synced.append(u) or {'underlying': u, 'contracts': 1})
        self.assertEqual(sorted(synced), ['BANKNIFTY', 'NIFTY', 'SENSEX'], 'watched (NIFTY, SENSEX) and desk (BANKNIFTY) indices')

    def test_scheduled_read_without_login_records_it_and_calls_nobody(self):
        acct = self.account()
        with self.connect() as db:
            w = next(x for x in scheduler.watches(db) if x['underlying'] == 'NIFTY')
        r = scheduler.run_one(w, at(MON, 10))   # no fetch: a real broker call would be made if the login were valid
        self.assertTrue(r['error'].startswith('LOGIN_NEEDED'), r)
        self.login(acct, at(MON, 9, 0))
        with self.connect() as db:
            w = next(x for x in scheduler.watches(db) if x['underlying'] == 'NIFTY')
        r = scheduler.run_one(w, at(MON, 10))
        self.assertIn('expired at 07 Dec 09:00 IST', r['error'])
        ws = self.ok(self.alice.get('/api/oc/watches'))['items']
        self.assertTrue(next(x for x in ws if x['underlying'] == 'NIFTY')['last_error'].startswith('LOGIN_NEEDED'))

    def test_positions_are_fno_only_mapped_and_exact(self):
        with self.connect() as db:
            db.execute("""INSERT INTO fno_contracts(instrument_key, source, underlying, underlying_key, exchange, segment, instrument_type, expiry, strike, lot_size, trading_symbol, seen_on)
                          VALUES ('NSE_FO|1','UPSTOX','NIFTY','NSE_INDEX|Nifty 50','NSE','NSE_FO','CE','2026-12-08',26050,65,'NIFTY 26050 CE 08 DEC 26','2026-12-07')""")
        rows = [{'exchange': 'NFO', 'instrument_token': 'NSE_FO|1', 'quantity': 130, 'multiplier': 1.0, 'last_price': 131.35, 'buy_value': 16198.0,
                 'sell_value': 0.0, 'average_price': 124.6, 'pnl': 900.0, 'product': 'I'},
                {'exchange': 'NFO', 'instrument_token': 'NSE_FO|9', 'quantity': 0, 'multiplier': 1, 'last_price': 10.05, 'buy_value': 650.0, 'sell_value': 845.0, 'pnl': 195.0},
                {'exchange': 'NSE', 'instrument_token': 'NSE_EQ|X', 'quantity': 10, 'last_price': 100, 'buy_value': 900, 'sell_value': 0, 'pnl': 100}]
        r = positions.read(None, 'alice', fetch=lambda path: rows)
        self.assertEqual(len(r['items']), 2, 'equity legs are not shown on the options desk')
        a, b = r['items']
        self.assertEqual((a['underlying'], a['strike'], a['kind'], a['lots'], a['open']), ('NIFTY', '26050', 'CE', '2', True))
        self.assertEqual(Decimal(a['pnl']), Decimal('0') - Decimal('16198.0') + 130 * Decimal('131.35'))
        self.assertTrue(a['pnl_differs'], "the broker's 900 is not 877.50: flagged")
        self.assertEqual((b['mapped'], b['open'], b['pnl']), (False, False, '195.00'))
        self.assertEqual(Decimal(r['pnl']), Decimal('877.50') + Decimal('195.00'))
        self.assertEqual(r['by_underlying']['NIFTY'], {'pnl': '877.50', 'open': 1, 'closed': 0})
