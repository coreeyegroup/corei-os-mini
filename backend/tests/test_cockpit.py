"""Instrument cockpit, research factory and Command view against PostgreSQL (1.39.0, DEC-191, MW-87).

Why it exists: the cockpit decides, holds plans for approval and places orders; the factory moves formulas through
statuses that gate execution; the Command view shows other people's accounts. Each rule is checked through the API.
Purpose: a factory run writes cells (a formula without its data is NEEDS_DATA), the cockpit view, the formula card and the
cell list; promotion to Production only from Validated and only with the approval permission; research settings are
versioned, checked and admin-only; watches (one per instrument × timeframe; AUTO refused until its conditions hold);
evaluate on the last closed bar; an approved plan becomes two COCKPIT orders through the order engine and cannot be
approved twice; reject; the five Command lenses, the attention queue, the account drawer and saved views (owner only,
shared ones visible to others); an observer reads but cannot change.
Must never: rely on another test's data (own schema per test).
Dependencies: COREI_TEST_DATABASE_URL, tests.test_trading (accounts, plans, quotes). Consumers: pytest.
"""
from __future__ import annotations

from unittest.mock import patch
import importlib
import importlib.util
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
tmd = tt.tmd
from psycopg.types.json import Jsonb  # noqa: E402

from corei_os_mini.operator_auth import hash_password  # noqa: E402
from corei_os_mini.trading import truth  # noqa: E402

UTC = timezone.utc
KINDS = ['EMA_TREND', 'SUPERTREND', 'TRIPLE_MA', 'PAIRS_DISTANCE']


class Cockpit(tt.Trading):
    test_strategy_and_first_draft_are_created_together = None
    test_workspace_scan_is_scoped_and_read_only = None
    test_paper_trade_end_to_end = None
    test_tickets_limits_and_unknown = None
    test_broker_mode_refused_and_loss_limit_stops = None
    test_backtest_no_look_ahead = None
    test_bars_from_ticks = None
    test_quality_measures_and_flags_once = None
    test_spike_that_reverses = None
    test_consensus_and_schedules = None
    test_journal_appends_and_reads_back = None
    test_broker_errors_in_plain_words = None
    test_newest_installed_pg_dump_is_used = None

    def person(self, name, roles):
        with self.connect() as db:
            db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) VALUES (%s,%s,%s,%s,%s,false)",
                       (uuid4(), name, name.title(), hash_password(tmd.PASSWORD), roles))
        return self.sign_in(name)

    def held(self, w, hours_back=1, state='PENDING', plan=None, valid_hours=1, slot=0, **over):
        """A held plan as the loop records it from 1.47.0: with what it was made for (the watch as it is now) and a fresh
        H1 bar (`hours_back` 1 = the bar that closed at the top of this hour; `slot` makes further fresh plans distinct —
        one plan per watch and bar time). `over` changes single columns."""
        now = datetime.now(UTC)
        bar = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=hours_back) + timedelta(seconds=slot)
        plan = plan or {'side': 'BUY', 'entry': '1.08010', 'sl': '1.07800', 'tp1': '1.08220', 'tp2': '1.08430', 'order_type': 'MARKET', 'partial': 0.5,
                        'size': {'legs': [{'quantity': '0.05', 'take_profit': '1.08220'}, {'quantity': '0.05', 'take_profit': '1.08430'}]}}
        did = uuid4()
        with self.connect() as db:
            wr = db.execute('SELECT * FROM cockpit_watches WHERE id=%s', (w['id'],)).fetchone()
            ins = db.execute('SELECT instrument_id FROM md_collection_plans WHERE account_id=%s AND broker_symbol=%s AND instrument_id IS NOT NULL LIMIT 1',
                             (wr['account_id'], wr['broker_symbol'])).fetchone()
            row = {'id': did, 'watch_id': wr['id'], 'bar_time': bar, 'decision': 'TAKE', 'side': plan['side'], 'p_final': Decimal('0.61'),
                   'plan': Jsonb(plan), 'why': Jsonb({'research_only': False}), 'state': state, 'expires_at': now + timedelta(hours=valid_hours),
                   'watch_version': wr['version'], 'source_account_id': wr['account_id'], 'broker_symbol': wr['broker_symbol'], 'timeframe': wr['timeframe'],
                   'instrument_id': ins['instrument_id'], 'trade_account_id': wr['trade_account_id'], 'order_mode': wr['order_mode'],
                   'risk_pct': wr['risk_pct'], 'pick': Jsonb({'pick': wr['pick'], 'kinds': list(wr['kinds']), 'include_candidates': wr['include_candidates']}),
                   **over}
            db.execute(f"INSERT INTO cockpit_decisions({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})", list(row.values()))
        return did

    def seed(self):
        connection, (a, b, _c), ins = self.setup_accounts()
        self.plan(a, ins, 'EU_CK')
        rnd = random.Random(5)
        p, rows, d = 1.10, [], 0.0
        start = datetime(2026, 7, 1, tzinfo=UTC)
        for i in range(1500):
            if i % 100 == 0:
                d = rnd.choice([-1, 1]) * 0.0006
            o = p
            p += d + rnd.gauss(0, 0.0006)
            rows.append((a['id'], start + timedelta(hours=i), o, max(o, p) + 0.0004, min(o, p) - 0.0004, p))
        with self.connect() as db:
            with db.cursor() as cur:
                cur.executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                                "VALUES (%s,'EURUSD','H1',%s,%s,%s,%s,%s,10,'BROKER') ON CONFLICT DO NOTHING", rows)
        return a, b, ins

    def test_watch_skips_until_a_new_bar_can_close_and_researched_first(self):
        """1.40.6: the watch loop ran the full view every minute; it now looks up the newest bar first. The cockpit lists
        researched instruments first (it opened on one never researched)."""
        from corei_os_mini.trading import cockpit
        a, _b, _ins = self.seed()   # H1 bars from 2026-07-01 00:00, 1 500 of them
        last = datetime(2026, 7, 1, tzinfo=UTC) + timedelta(hours=1499)
        w = {'account_id': a['id'], 'broker_symbol': 'EURUSD', 'timeframe': 'H1', 'last_bar': last}
        with self.connect() as db:
            self.assertTrue(cockpit._no_new_bar(db, w), 'the newest bar is the one already decided')
            self.assertFalse(cockpit._no_new_bar(db, {**w, 'last_bar': last - timedelta(hours=1)}), 'a newer closed bar exists')
            self.assertFalse(cockpit._no_new_bar(db, {**w, 'last_bar': None}), 'never decided: compute')
            with db.cursor() as cur:   # one more hour of M1 data: a new H1 bar can be built from it
                cur.executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                                "VALUES (%s,'EURUSD','M1',%s,1.1,1.1,1.1,1.1,1,'BROKER') ON CONFLICT DO NOTHING",
                                [(a['id'], last + timedelta(minutes=60 + m)) for m in range(60)])
            self.assertFalse(cockpit._no_new_bar(db, w), 'M1 reached the next hour')
        with self.connect() as db:
            with db.cursor() as cur:
                cur.execute("INSERT INTO md_collection_plans SELECT (jsonb_populate_record(p, jsonb_build_object('id', gen_random_uuid(), 'code', 'AAA_FIRST', "
                            "'broker_symbol', 'AAA_FIRST'))).* FROM md_collection_plans p WHERE account_id=%s AND broker_symbol='EURUSD' LIMIT 1", (a['id'],))
                cur.execute("INSERT INTO truth_cells(id, kind, account_id, broker_symbol, timeframe, params_hash, status) VALUES (gen_random_uuid(), 'CAMARILLA', %s, 'EURUSD', 'H1', 'default', 'VALIDATED')",
                            (a['id'],))
            ts = cockpit.targets(db)
        self.assertEqual(ts[0]['broker_symbol'], 'EURUSD', 'the researched instrument comes first, before AAA_FIRST')
        self.assertEqual((ts[0]['proven'], ts[0]['measured']), (1, 1))
        self.assertEqual([t['proven'] for t in ts if t['broker_symbol'] == 'AAA_FIRST'], [0])

    def test_reset_of_cells_measured_off_grid(self):
        """1.40.7 migration 115: Validated and Watch cells go back to Candidate with a log row; Production stays."""
        from pathlib import Path
        a, _b, _ins = self.seed()
        with self.connect() as db:
            ids = {}
            for kind, status in (('A_VAL', 'VALIDATED'), ('B_WATCH', 'WATCH'), ('C_PROD', 'PRODUCTION'), ('D_CAND', 'CANDIDATE')):
                ids[kind] = db.execute("INSERT INTO truth_cells(id, kind, account_id, broker_symbol, timeframe, params_hash, status) "
                                       "VALUES (gen_random_uuid(), %s, %s, 'EURUSD', 'H1', 'default', %s) RETURNING id", (kind, a['id'], status)).fetchone()['id']
            db.execute((Path(__file__).resolve().parents[1] / 'sql' / '115_truth_reset_off_grid.sql').read_text())
            st = {k: db.execute('SELECT status FROM truth_cells WHERE id=%s', (i,)).fetchone()['status'] for k, i in ids.items()}
            logs = db.execute("SELECT count(*) AS n FROM truth_status_log WHERE actor='migration-115'").fetchone()['n']
        self.assertEqual(st, {'A_VAL': 'CANDIDATE', 'B_WATCH': 'CANDIDATE', 'C_PROD': 'PRODUCTION', 'D_CAND': 'CANDIDATE'})
        self.assertEqual(logs, 2)

    def test_pending_plans_on_the_wrong_grid_expire(self):
        """1.40.8 migration 116: PENDING cockpit decisions expire; others stay."""
        from pathlib import Path
        a, _b, _ins = self.seed()
        with self.connect() as db:
            wid = db.execute("INSERT INTO cockpit_watches(id, account_id, broker_symbol, timeframe, mode, created_by, updated_by) VALUES (gen_random_uuid(), %s, 'EURUSD', 'H1', 'ASK', 'test', 'test') RETURNING id",
                             (a['id'],)).fetchone()['id']
            for i, state in enumerate(('PENDING', 'PLACED', 'REJECTED')):
                db.execute("INSERT INTO cockpit_decisions(id, watch_id, bar_time, decision, state) VALUES (gen_random_uuid(), %s, %s, 'TAKE', %s)",
                           (wid, datetime(2026, 12, 15, 16, 45, tzinfo=UTC) + timedelta(hours=i), state))
            db.execute((Path(__file__).resolve().parents[1] / 'sql' / '116_expire_off_grid_decisions.sql').read_text())
            st = sorted(r['state'] for r in db.execute('SELECT state FROM cockpit_decisions WHERE watch_id=%s', (wid,)).fetchall())
        self.assertEqual(st, ['EXPIRED', 'PLACED', 'REJECTED'])

    def test_research_reads_every_stored_bar(self):
        """1.40.4: research reads every stored bar (history_bars 0) or the newest N; the cockpit keeps its usual window."""
        a, _b, _ins = self.seed()   # 1 500 H1 bars
        with self.connect() as db:
            with db.cursor() as cur:
                start = datetime(2026, 1, 1, tzinfo=UTC)   # 2 000 older bars before the seeded ones: 3 500 in all
                cur.executemany("INSERT INTO md_bars(account_id, broker_symbol, timeframe, bar_time, open, high, low, close, ticks, source) "
                                "VALUES (%s,'EURUSD','H1',%s,1.1,1.1004,1.0996,1.1,10,'BROKER') ON CONFLICT DO NOTHING",
                                [(a['id'], start + timedelta(hours=i)) for i in range(2000)])
        with self.connect() as db:
            every, feats, _m = truth.load(db, a['id'], 'EURUSD', 'H1', 0)
            newest, _f, _m2 = truth.load(db, a['id'], 'EURUSD', 'H1', 2500)
            usual, _f3, _m3 = truth.load(db, a['id'], 'EURUSD', 'H1')
        self.assertEqual(len(every), 3500, 'every stored bar')
        self.assertEqual(len(feats), len(every))
        self.assertEqual(len(newest), 2500)
        self.assertEqual(newest[-1]['bar_time'], every[-1]['bar_time'], 'the newest bars are kept')
        self.assertLessEqual(len(usual), 3000, 'the cockpit keeps the usual window')
        self.assertEqual(truth.DEFAULTS['history_bars'], 0)

    @patch('corei_os_mini.md.markets.is_open', return_value=True)   # not about market hours: must not depend on the wall clock
    def test_factory_cockpit_watches_and_command_view(self, _open):
        a, b, ins = self.seed()
        tom = self.person('tom', ['TRADING_OPS'])
        olga = self.person('olga', ['OBSERVER'])
        # --- the research factory
        out = truth.run('TEST', 'alice', {'timeframes': ['H1'], 'kinds': KINDS})
        self.assertEqual(out['cells'], 4, out)
        cells = self.ok(self.alice.get('/api/cockpit/truth/cells', params={'symbol': 'EURUSD'}))
        by = {c['kind']: c for c in cells['items']}
        self.assertEqual(by['PAIRS_DISTANCE']['status'], 'NEEDS_DATA', 'a pairs formula needs a second symbol the platform does not pass')
        ema = by['EMA_TREND']
        self.assertGreater(ema['n_events'], 10)
        self.assertIsNotNone(ema['p_tp1'])
        self.assertIn(ema['status'], ('CANDIDATE', 'VALIDATED'))
        runs = self.ok(self.alice.get('/api/cockpit/truth/runs'))['items']
        self.assertEqual(runs[0]['status'], 'DONE')
        # 1.43.1: the run tells what it covered, how far it got and what came out
        st0 = runs[0]['stats']
        self.assertEqual((st0['progress']['done'], st0['progress']['total'], st0['progress']['now']), (1, 1, ''))
        self.assertEqual((st0['targets'], st0['timeframes'], st0['formulas']), (['EURUSD'], ['H1'], 4))
        self.assertEqual({p['kind'] for p in st0['proven']}, {c['kind'] for c in cells['items'] if c['status'] in ('VALIDATED', 'PRODUCTION')})
        hist = self.ok(self.alice.get('/api/cockpit/history', params={'account_id': a['id'], 'symbol': 'EURUSD'}))
        self.assertEqual(hist['items']['H1']['bars'], 1500)
        self.assertNotIn('D1', hist['items'])
        # --- the cockpit
        v = self.ok(self.alice.get('/api/cockpit/view', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1'}))
        rows = {r['kind']: r for r in v['formulas']}
        self.assertGreater(len(rows), 60, 'every signal formula is listed')
        self.assertEqual(rows['EMA_TREND']['grade'], 'B')
        self.assertEqual(rows['TSMOM']['grade'], 'A')
        self.assertIn(rows['TSMOM']['status'], ('NOT_MEASURED',))
        self.assertIn(v['brain']['decision'], ('TAKE', 'SKIP', 'ABSTAIN'))
        self.assertGreater(v['brain']['independent_views'], 1)
        self.assertEqual(len(v['chart']['bars']), 300)
        self.assertIn('BUY', v['context'])
        card = self.ok(self.alice.get('/api/cockpit/formula', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1', 'kind': 'EMA_TREND'}))
        self.assertIn('calibration', card['stats']['oos'])
        self.assertTrue(card['events'])
        self.assertEqual(card['log'][0]['actor'], 'factory')
        # research view with candidates: decisions are research-only
        rv = self.ok(self.alice.get('/api/cockpit/view', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1', 'include_candidates': 'true'}))
        if rv['brain'].get('eligible'):
            self.assertTrue(rv['brain']['research_only'] or rv['brain']['eligible'] == 0 or all(
                x['status'] in ('VALIDATED', 'PRODUCTION') for x in rv['brain']['views']))
        # --- statuses
        with self.connect() as db:
            db.execute("UPDATE truth_cells SET status='CANDIDATE' WHERE id=%s", (ema['id'],))
        self.ok(self.alice.post(f"/api/cockpit/truth/cells/{ema['id']}/status", json={'status': 'PRODUCTION', 'reason': 'not yet validated'}), 409)
        with self.connect() as db:
            db.execute("UPDATE truth_cells SET status='VALIDATED' WHERE id=%s", (ema['id'],))
        self.ok(tom.post(f"/api/cockpit/truth/cells/{ema['id']}/status", json={'status': 'PRODUCTION', 'reason': 'trader may not promote'}), 403)
        prod = self.ok(self.alice.post(f"/api/cockpit/truth/cells/{ema['id']}/status", json={'status': 'PRODUCTION', 'reason': 'reviewed the evidence'}))
        self.assertEqual(prod['status'], 'PRODUCTION')
        # 1.41.0: the same status for every screen that lists the formula (Signals chips)
        st = self.ok(self.alice.get('/api/cockpit/truth/status', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1'}))['items']
        self.assertEqual(st['EMA_TREND']['status'], 'PRODUCTION')
        self.assertEqual(st['EMA_TREND']['cell_id'], str(ema['id']))
        self.assertIsInstance(st['EMA_TREND']['n'], int)
        self.assertEqual(self.ok(self.alice.get('/api/cockpit/truth/status', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'D1'}))['items'], {})
        self.ok(olga.get('/api/cockpit/truth/status', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1'}))
        self.ok(olga.post(f"/api/cockpit/truth/cells/{ema['id']}/status", json={'status': 'RETIRED', 'reason': 'observer cannot'}), 403)
        # 1.43.1: a proven formula outside the library shows in Explain and joins the library as it was proven
        tma = by['TRIPLE_MA']
        with self.connect() as db:
            db.execute("UPDATE truth_cells SET status='VALIDATED' WHERE id=%s", (tma['id'],))
            db.execute("DELETE FROM sig_definitions WHERE kind='TRIPLE_MA'")
        ex = self.ok(self.alice.get('/api/trading/signal-library/explain', params={'account_id': a['id'], 'symbol': 'EURUSD', 'timeframe': 'H1'}))['items']
        m_row = [r for r in ex if r['kind'] == 'TRIPLE_MA']
        self.assertEqual(len(m_row), 1, 'the proven formula is shown although it is not in the library')
        self.assertFalse(m_row[0]['in_library'])
        self.assertEqual(m_row[0]['threshold'], 40.0, 'with the threshold research used')
        self.assertTrue(all(r['in_library'] for r in ex if r['kind'] != 'TRIPLE_MA'))
        self.ok(olga.post(f"/api/cockpit/truth/cells/{tma['id']}/library", json={'reason': 'observer cannot'}), 403)
        made = self.ok(self.alice.post(f"/api/cockpit/truth/cells/{tma['id']}/library", json={'reason': 'proven on EURUSD H1'}))
        self.assertEqual((made['code'], made['kind'], float(made['threshold']), made['status']), ('TRIPLE_MA', 'TRIPLE_MA', 40.0, 'ACTIVE'))
        self.ok(self.alice.post(f"/api/cockpit/truth/cells/{tma['id']}/library", json={'reason': 'again please'}), 409)
        ex2 = self.ok(self.alice.get('/api/trading/signal-library/explain', params={'account_id': a['id'], 'symbol': 'EURUSD', 'timeframe': 'H1'}))['items']
        self.assertTrue([r for r in ex2 if r['kind'] == 'TRIPLE_MA'][0]['in_library'])
        # --- settings
        s = self.ok(self.alice.get('/api/cockpit/settings'))
        self.assertEqual(s['value']['take_p'], 0.55)
        bad = {**s['value'], 'sl_min_atr': 5.0, 'sl_max_atr': 1.0}
        self.ok(self.alice.put('/api/cockpit/settings', json={'value': bad, 'version': s['version'], 'reason': 'try a bad range'}), 422)
        self.ok(tom.put('/api/cockpit/settings', json={'value': s['value'], 'version': s['version'], 'reason': 'trader cannot'}), 403)
        good = self.ok(self.alice.put('/api/cockpit/settings', json={'value': {**s['value'], 'take_p': 0.56}, 'version': s['version'], 'reason': 'stricter take level'}))
        self.assertEqual(good['take_p'], 0.56)
        self.ok(self.alice.put('/api/cockpit/settings', json={'value': s['value'], 'version': s['version'], 'reason': 'stale version'}), 409)
        # --- watches
        body = {'account_id': a['id'], 'broker_symbol': 'EURUSD', 'timeframe': 'H1', 'trade_account_id': a['id'], 'mode': 'SHOW', 'reason': 'follow EURUSD'}
        self.ok(olga.post('/api/cockpit/watches', json=body), 403)
        w = self.ok(self.alice.post('/api/cockpit/watches', json=body), 201)
        self.ok(self.alice.post('/api/cockpit/watches', json=body), 409)
        r = self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'order_mode': 'BROKER', 'reason': 'try auto on broker'})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn('resolved live decisions', r.text)
        w = self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'ASK', 'reason': 'ask me', 'version': w['version']}))
        ev = self.ok(self.alice.post(f"/api/cockpit/watches/{w['id']}/evaluate"))
        self.assertIsNotNone(ev['decision'])
        again = self.ok(self.alice.post(f"/api/cockpit/watches/{w['id']}/evaluate"))
        self.assertIsNone(again['decision'], 'one decision per closed bar')
        # --- a held plan, approved: two COCKPIT orders through the order engine
        self.quote(a['id'], 1.08000, 1.08010)
        self.quote(a['id'], 1.08000, 1.08010, datetime.now(UTC))   # 1.47.0: a plan is placed only on a live price
        dec_id, rej_id = self.held(w, 1), self.held(w, 2)
        att = self.ok(self.alice.get('/api/command/attention'))['items']
        self.assertTrue(any(x['area'] == 'Cockpit' for x in att), att)
        self.ok(olga.post(f'/api/cockpit/decisions/{dec_id}/approve', json={'reason': 'observer cannot'}), 403)
        placed = self.ok(tom.post(f'/api/cockpit/decisions/{dec_id}/approve', json={'reason': 'plan looks right'}))
        self.assertEqual(len(placed['placed']), 2)
        self.assertTrue(all(o['source'] == 'COCKPIT' for o in placed['placed']))
        self.assertEqual({Decimal(o['take_profit']) for o in placed['placed']}, {Decimal('1.0822'), Decimal('1.0843')})
        self.ok(tom.post(f'/api/cockpit/decisions/{dec_id}/approve', json={'reason': 'twice'}), 409)
        self.ok(tom.post(f'/api/cockpit/decisions/{rej_id}/reject', json={'reason': 'not today'}))
        states = {d['id']: d['state'] for d in self.ok(self.alice.get('/api/cockpit/decisions'))['items']}
        self.assertIn(states[str(dec_id)], ('PLACED', 'FAILED'))
        self.assertEqual(states[str(rej_id)], 'REJECTED')
        self.ok(self.alice.request('DELETE', f"/api/cockpit/watches/{w['id']}", json={'reason': 'remove it'}), 409)
        # AUTO on paper is allowed once a formula here is in Production (it is, above); the loop step runs clean
        w2 = self.ok(self.alice.get('/api/cockpit/watches'))['items'][0]
        auto = self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'reason': 'paper auto', 'version': w2['version']}))
        self.assertEqual(auto['mode'], 'AUTO')
        self.ok(self.alice.put(f"/api/cockpit/watches/{w['id']}", json={**body, 'mode': 'AUTO', 'pick': 'MANUAL', 'kinds': ['EMA_TREND'],
                                                                     'reason': 'manual auto', 'version': auto['version']}), 409)
        from corei_os_mini.trading import cockpit
        tick = cockpit.tick(datetime.now(UTC), force=True)
        self.assertEqual(tick['errors'], [], tick)
        # --- the Command view
        for lens in ('PERSON', 'BROKER', 'STRATEGY', 'RISK', 'EXECUTION'):
            out = self.ok(self.alice.get('/api/command', params={'lens': lens}))
            self.assertEqual(out['kpis']['accounts'], 3)
        ex = self.ok(self.alice.get('/api/command', params={'lens': 'EXECUTION'}))
        self.assertTrue(any(o['source'] == 'COCKPIT' for o in ex['blotter']))
        person = self.ok(self.alice.get('/api/command', params={'lens': 'PERSON', 'q': 'VTM_A'}))
        self.assertEqual([x['code'] for x in person['accounts']], ['VTM_A'])
        drawer = self.ok(self.alice.get(f"/api/command/accounts/{a['id']}"))
        self.assertTrue(drawer['orders'])
        # saved views: owner edits, others see shared only
        sv = self.ok(self.alice.post('/api/command/views', json={'name': 'My LIVE risk', 'lens': 'RISK', 'config': {'env': 'LIVE'}, 'shared': True}), 201)
        self.ok(self.alice.post('/api/command/views', json={'name': 'My LIVE risk', 'lens': 'RISK'}), 409)
        self.assertTrue(any(x['id'] == sv['id'] and not x['mine'] for x in self.ok(olga.get('/api/command/views'))['items']))
        self.ok(olga.put(f"/api/command/views/{sv['id']}", json={'name': 'Hijack', 'lens': 'RISK'}), 404)
        self.ok(self.alice.put(f"/api/command/views/{sv['id']}", json={'name': 'LIVE risk', 'lens': 'RISK', 'pinned': True, 'version': sv['version']}))
        self.ok(olga.delete(f"/api/command/views/{sv['id']}"), 404)
        self.ok(self.alice.delete(f"/api/command/views/{sv['id']}"), 204)
        # audit
        with self.connect() as db:
            acts = {(r['entity'], r['action']) for r in db.execute("SELECT entity, action FROM cfg_audit_log WHERE entity LIKE 'cockpit%%' OR entity LIKE 'truth%%'").fetchall()}
        self.assertTrue({('cockpit watch', 'CREATE'), ('cockpit decision', 'APPROVE'), ('cockpit decision', 'REJECT'), ('truth cell', 'STATUS'),
                         ('truth settings', 'UPDATE')} <= acts, acts)
        # 1.40.9: the plan's stop is the one research measured; a TAKE needs the plan's own expected result above min_plan_r
        v = self.ok(self.alice.get('/api/cockpit/view', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1'}))
        if v['plan']:
            lrn = v['plan']['learned']['sl_atr']
            self.assertAlmostEqual(v['plan']['sl_atr'], min(max(lrn, 0.5), 3.0), places=2)
            self.assertIn('learned stop', v['plan']['sl_basis'])
            if v['brain']['decision'] == 'TAKE' and v['plan']['odds'].get('n'):
                self.assertGreater(v['plan']['odds']['exp_r'], 0)
            s = self.ok(self.alice.get('/api/cockpit/settings'))
            self.ok(self.alice.put('/api/cockpit/settings', json={'value': {**s['value'], 'min_plan_r': 5.0}, 'version': s['version'], 'reason': 'demand 5 R'}))
            v2 = self.ok(self.alice.get('/api/cockpit/view', params={'account_id': a['id'], 'symbol': 'EURUSD', 'tf': 'H1'}))
            if v2['plan'] and v2['plan']['odds'].get('n'):
                self.assertNotEqual(v2['brain']['decision'], 'TAKE')
                if v['brain']['decision'] == 'TAKE':
                    self.assertIn("this plan's own expected result", ' '.join(v2['brain']['why']))


if __name__ == '__main__':
    import unittest
    unittest.main()
