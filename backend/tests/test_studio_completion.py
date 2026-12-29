"""Strategy Studio completion (1.32.0, DEC-181) end to end on paper: one run service for every origin (Strategies, Studio,
desk, challenger, roll) with a SHADOW run beside the RUN that never orders; go-live applies the definition's execution
and risk; a confirmation timeframe that is no longer higher is refused at create and holds entries at run time; the
event window and option-chain readings as point-in-time rule inputs; a challenger running live as a shadow and compared
on its live signals; options structures through the order engine (hedges first, a leg that is not filled halts and is
never re-sent; the engine's answers are simulated here, the order engine itself is tested in test_execution); armed
structures that open and close on a run's target; AI drafting with the rule reader as the fallback; F&O contract rolls
of a flat paper run, and a roll proposal otherwise."""
from __future__ import annotations

import importlib
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from psycopg.types.json import Jsonb

tt = importlib.import_module('test_trading') if importlib.util.find_spec('test_trading') else importlib.import_module('tests.test_trading')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.intel import engine  # noqa: E402
from corei_os_mini.studio import context, rolls, structures, views  # noqa: E402
from corei_os_mini.trading import algorithms  # noqa: E402

UTC = timezone.utc
ST = '/api/studio'
SI = '/api/strategy-intel'


def _bars(closes, start, minutes=5):
    return [{'bar_time': start + timedelta(minutes=minutes * i), 'open': c, 'high': c + 0.0003, 'low': c - 0.0003, 'close': c, 'volume': 10, 'ticks': 10}
            for i, c in enumerate(closes)]


class StudioCompletion(tt.Trading):
    test_strategy_and_first_draft_are_created_together = None
    test_workspace_scan_is_scoped_and_read_only = None
    test_paper_trade_end_to_end = None
    test_tickets_limits_and_unknown = None
    test_broker_mode_refused_and_loss_limit_stops = None
    test_backtest_no_look_ahead = None

    def studio(self, code, guided=None, **kw):
        body = {'code': code, 'name': code, 'source': 'GUIDED',
                'guided': guided or {'idea': 'TREND_FOLLOW', 'timeframe': 'M5', 'stop_atr': '2', 'target_r': '2', 'quantity': '0.1'}} | kw
        out = self.ok(self.alice.post(f'{ST}/strategies', json=body), 201)
        return out['strategy'], out['version_id']

    def detail(self, vid):
        return self.ok(self.alice.get(f'{ST}/versions/{vid}'))

    def save(self, vid, definition, note='edit'):
        d = self.detail(vid)
        return self.ok(self.alice.put(f'{ST}/versions/{vid}/definition', json={'definition': definition, 'view': 'CODE', 'note': note, 'version': d['version']['version']}))

    def approve(self, vid):
        v = self.detail(vid)['version']
        self.ok(self.bob.post(f'/api/config/strategy-versions/{vid}/approve', json={'version': v['version']}))

    # ---------- one run service; shadow runs ----------

    @patch('corei_os_mini.md.markets.is_open', return_value=True)
    def test_shadow_beside_run_never_orders(self, _open):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        self.start(self.plan(a, instrument, 'EU_M5'))
        strat, ver, dep = self.deploy(connection, a, instrument, sizing={'method': 'FIXED_QTY', 'quantity': '0.10'})
        base = {'strategy_id': strat['id'], 'strategy_version_id': ver['id'], 'instrument_id': instrument['id'], 'account_id': a['id'],
                'data_mapping_id': dep['data_mapping_id'], 'sizing': {'method': 'FIXED_QTY', 'quantity': '0.10'}}
        self.ok(self.alice.post('/api/config/deployments', json=base), 409)                      # a second RUN: refused
        self.ok(self.alice.post('/api/config/deployments', json=base | {'role': 'SHADOW', 'mode': 'BROKER'}), 422)   # a shadow is paper
        sh = self.ok(self.alice.post('/api/config/deployments', json=base | {'role': 'SHADOW'}), 201)
        self.assertEqual((sh['role'], sh['origin'], sh['execution']['handoff']), ('SHADOW', 'STRATEGIES', 'SIGNAL_ONLY'))
        self.ok(self.alice.post('/api/config/deployments', json=base | {'role': 'SHADOW'}), 409)  # one shadow per version
        sh = self.ok(self.bob.post(f"/api/config/deployments/{sh['id']}/activate", json={'version': sh['version'], 'reason': 'shadow beside the run'}))
        cur = next(p for p in self.ok(self.alice.get('/api/trading/execution/policies'))['items'] if p['id'] == sh['id'])
        r = self.bob.put(f"/api/trading/execution/policies/{sh['id']}", json={**cur['policy'], 'handoff': 'AUTO', 'version': cur['version'], 'reason': 'try to order'})
        self.assertIn(r.status_code, (409, 422), 'a shadow run can never be switched to ordering')
        self.quote(a['id'], 1.08000, 1.08010)
        self.ok(self.alice.post('/api/trading/signals', json={'deployment_id': sh['id'], 'side': 'BUY', 'reason': 'even by hand'}), 201)
        with self.connect() as db:
            n = db.execute('SELECT count(*) AS n FROM oms_orders WHERE deployment_id=%s', (sh['id'],)).fetchone()['n']
            audit = db.execute("SELECT count(*) AS n FROM cfg_audit_log WHERE entity='deployment' AND entity_id=%s AND action='PROPOSE'", (sh['id'],)).fetchone()['n']
        self.assertEqual(n, 0, 'a shadow run never orders')
        self.assertEqual(audit, 1, 'created through the run service, audited')

    def test_go_live_applies_execution_and_risk_and_confirm_fit(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        mapping = self.ok(self.alice.post('/api/config/mappings', json={'connection_id': connection['id'], 'instrument_id': instrument['id'],
                                                                       'broker_symbol': 'EURUSD', 'usage': 'BOTH'}), 201)
        s, vid = self.studio('STU_APPLY')
        d = self.detail(vid)['definition']
        d['execution'] = {'handoff': 'APPROVE', 'order_type': 'LIMIT', 'limit_offset_ticks': 2, 'time_in_force': 'DAY'}
        d['risk'] = {'MAX_POSITION_QTY': '0.5', 'not_a_kind': 3}
        d['timeframes']['confirm'] = [{'timeframe': 'H1', 'field': 'close', 'op': '>', 'value': 'ema50', 'side': 'LONG'}]
        self.save(vid, d)
        self.approve(vid)
        body = {'instrument_id': instrument['id'], 'account_id': a['id'], 'data_mapping_id': mapping['id'], 'mode': 'PAPER', 'reason': 'apply the layers'}
        out = self.ok(self.alice.post(f'{ST}/versions/{vid}/go-live', json=body), 201)
        dep = out['deployment']
        self.assertEqual(dep['origin'], 'STUDIO')
        cur = next(p for p in self.ok(self.alice.get('/api/trading/execution/policies'))['items'] if p['id'] == dep['id'])
        self.assertEqual((cur['policy']['handoff'], cur['policy']['order_type'], cur['policy']['time_in_force']), ('APPROVE', 'LIMIT', 'DAY'))
        applied = {x['kind']: x['result'] for x in out['applied']['risk']}
        self.assertEqual(applied['MAX_POSITION_QTY'], 'created')
        self.assertTrue(applied['not_a_kind'].startswith('skipped'))
        with self.connect() as db:
            lim = db.execute("SELECT value FROM risk_limits WHERE scope='STRATEGY' AND target_id=%s AND kind='MAX_POSITION_QTY'", (s['id'],)).fetchone()
        self.assertEqual(Decimal(lim['value']), Decimal('0.5'))
        # a run on H1 would make the H1 confirmation no longer higher: refused at create
        self.ok(self.alice.put(f"/api/config/deployments/{dep['id']}", json={'timeframe': 'H1', 'reason': 'try H1', 'version': dep['version']}), 422)
        # and an existing run whose timeframe no longer fits holds its entries (exits still pass) rather than failing
        start = datetime(2026, 11, 2, tzinfo=UTC)
        bars = _bars([1.10 + 0.0001 * i * (1 if (i // 40) % 2 else -1) for i in range(600)], start, 60)
        walk = algorithms.run('EMA_CROSSOVER', {'timeframe': 'H1', 'fast': 3, 'slow': 5,
                                                'confirm': [{'timeframe': 'H1', 'field': 'close', 'op': '>', 'value': 'ema50', 'side': 'BOTH'}]}, bars, engine.features(bars, 'H1'))
        self.assertFalse(any(w['target'] in ('LONG', 'SHORT') for w in walk), 'entries held')
        self.assertTrue(any('entries held' in (w.get('reason') or '') for w in walk))

    # ---------- context features ----------

    def test_event_window_and_option_chain_are_point_in_time(self):
        self.setup_accounts()
        start = datetime(2026, 11, 2, 8, 0, tzinfo=UTC)
        bars = _bars([1.10] * 60, start)
        rows = engine.features(bars, 'M5')
        ev = start + timedelta(minutes=120)
        with self.connect() as db:
            db.execute("INSERT INTO intel_events(id, at, currency, impact, title, created_by) VALUES (%s,%s,'USD','HIGH','NFP','t')", (uuid4(), ev))
            db.execute("INSERT INTO intel_events(id, at, currency, impact, title, created_by) VALUES (%s,%s,'JPY','HIGH','BoJ','t')", (uuid4(), start + timedelta(minutes=20)))
            db.execute("INSERT INTO oc_snapshots(id, underlying, expiry, taken_at, source, rows, metrics, intel, actor) VALUES (%s,'EURUSD',%s,%s,'test','[]',%s,'{}','t')",
                       (uuid4(), (start + timedelta(days=7)).date(), start + timedelta(minutes=100), Jsonb({'pcr': '1.3', 'atm_iv': '12.5'})))
        with store.transaction('read') as db:
            out = context.enrich(db, None, 'EURUSD', bars, rows, 'M5')
        def at(minutes):   # the row whose bar closes at start + minutes
            return out[minutes // 5 - 1]
        self.assertEqual(at(20)['event_window'], 0.0, 'a JPY event does not touch EURUSD')
        self.assertEqual(at(55)['event_window'], 0.0)
        self.assertEqual(at(60)['event_window'], 1.0, 'within 60 minutes before NFP')
        self.assertEqual(at(60)['minutes_to_event'], 60.0)
        self.assertNotIn('oc_pcr', at(95), 'no snapshot yet: absent, never invented')
        self.assertEqual(at(100)['oc_pcr'], 1.3, 'taken at the bar close: usable')
        self.assertEqual(at(110)['oc_age_min'], 10.0)
        self.assertEqual(set(context.FEATURES) - set(at(110)), {'minutes_since_event', 'oc_iv_rank', 'oc_max_pain_gap_pct'})

    # ---------- challenger as a live shadow ----------

    def test_challenger_runs_live_as_a_shadow(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        strat, ver, dep = self.deploy(connection, a, instrument, sizing={'method': 'FIXED_QTY', 'quantity': '0.10'})
        v2 = self.ok(self.alice.post(f"/api/config/strategies/{strat['id']}/versions", json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 5, 'slow': 9}}), 201)
        ch = self.ok(self.alice.post(f'{SI}/challengers', json={'champion_deployment_id': dep['id'], 'challenger_version_id': v2['id'], 'reason': 'try 5/9'}), 201)
        self.assertTrue(ch['shadow_deployment_id'])
        with self.connect() as db:
            sh = db.execute('SELECT role, origin, status, strategy_version_id, execution FROM cfg_deployments WHERE id=%s', (ch['shadow_deployment_id'],)).fetchone()
            t0 = datetime.now(UTC) + timedelta(seconds=1)
            path = [('LONG', '1.1000'), ('LONG', '1.1010'), ('LONG', '1.1020'), ('LONG', '1.1030'), ('LONG', '1.1040'), ('FLAT', '1.1050')]
            for i, (target, close) in enumerate(path):
                for d_id, tg in ((dep['id'], 'FLAT'), (ch['shadow_deployment_id'], target)):
                    db.execute("INSERT INTO si_traces(id, at, deployment_id, outcome, stage, target, context) VALUES (%s,%s,%s,'RECORDED','decision',%s,%s)",
                               (uuid4(), t0 + timedelta(minutes=5 * i), d_id, tg, Jsonb({'close': close})))
        self.assertEqual((sh['role'], sh['origin'], sh['status'], str(sh['strategy_version_id']), sh['execution']['handoff']),
                         ('SHADOW', 'CHALLENGER', 'ACTIVE', v2['id'], 'SIGNAL_ONLY'))
        res = self.ok(self.alice.post(f"{SI}/challengers/{ch['id']}/evaluate"))
        self.assertEqual(res['live']['champion'], {'decisions': 6, 'pnl_per_unit': '0.00000'}, 'the champion stayed flat')
        self.assertEqual(res['live']['challenger']['pnl_per_unit'], '0.00500', 'long from 1.1000 to 1.1050 on its live signals')
        self.assertIn('live signal P&L', res['better_on'])
        end = self.ok(self.alice.post(f"{SI}/challengers/{ch['id']}/end", json={'outcome': 'KEEP', 'reason': 'enough'}))
        self.assertEqual(end['status'], 'KEEP')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (ch['shadow_deployment_id'],)).fetchone()['status'], 'ENDED')

    # ---------- options structures through the order engine; triggers ----------

    def _options(self):
        expiry = (datetime.now(UTC) + timedelta(days=7)).date()
        with self.connect() as db:
            for kind in ('CE', 'PE'):
                for k in range(23500, 24600, 50):
                    sym = f'NIFTYT{k}{kind}'
                    db.execute("INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision, tick_size, "
                               "min_quantity, quantity_step, contract_size, contract_unit, underlying, strike, expiry, option_type, lot_size) "
                               "VALUES (%s,%s,%s,'OPTION','INR','INR',2,0,0.05,1,1,1,'unit','NIFTY',%s,%s,%s,75)", (uuid4(), sym, sym, k, expiry, kind))

    def test_structure_legs_through_the_order_engine(self):
        _c, (a, _b, _c2), _i = self.setup_accounts()
        self._options()
        pv = {'underlying': 'NIFTY', 'structure': 'IRON_CONDOR', 'forward': '24000', 'vol_pct': '14', 'strike_step': '50', 'width_steps': 2, 'wing_steps': 4,
              'expiry_days': 7, 'lots': 1, 'lot_size': '75'}
        sent = []

        def fake(states):
            def ticket(actor, data):
                sent.append(data.ticket_key)
                st = states.pop(0)
                return {'id': uuid4(), 'state': st, 'avg_fill_price': Decimal('10') if st == 'FILLED' else None, 'reasons': []}
            return ticket
        self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'execution': 'OMS', 'reason': 'no account'}), 422)
        self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'execution': 'OMS', 'account_id': a['id'], 'mode': 'LIVE', 'reason': 'live is off'}), 409)
        with patch('corei_os_mini.trading.oms.ticket', side_effect=fake(['FILLED'] * 4)):
            run = self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'execution': 'OMS', 'account_id': a['id'], 'reason': 'paper condor via OMS'}), 201)
        self.assertEqual(run['status'], 'OPEN')
        sides = [e['side'] for e in run['events'] if e['event'] == 'LEG_FILLED']
        self.assertEqual(sides, ['BUY', 'BUY', 'SELL', 'SELL'], 'hedges first')
        self.assertTrue(all(x['symbol'].startswith('NIFTYT') and Decimal(x['quantity']) == 75 for x in run['legs']), run['legs'])
        self.assertEqual(len(set(sent)), 4, 'one idempotent ticket key per leg')
        # the second leg's outcome is UNKNOWN: the run halts, the rest are not sent, nothing is re-sent
        sent.clear()
        with patch('corei_os_mini.trading.oms.ticket', side_effect=fake(['FILLED', 'UNKNOWN'])):
            h = self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'execution': 'OMS', 'account_id': a['id'], 'reason': 'drill an unknown leg'}), 201)
        self.assertEqual(h['status'], 'HALTED')
        self.assertEqual(sorted(x['status'] for x in h['legs']), ['FILLED', 'NOT_SENT', 'NOT_SENT', 'UNKNOWN'])
        self.assertEqual(len(sent), 2)
        self.ok(self.alice.post(f"{ST}/structures/{h['id']}/close", json={'reason': 'close with an unknown leg'}), 409)
        unk = next(i for i, x in enumerate(h['legs']) if x['status'] == 'UNKNOWN')
        with patch('corei_os_mini.trading.oms.ticket', side_effect=fake(['FILLED', 'FILLED'])):
            r = self.ok(self.bob.post(f"{ST}/structures/{h['id']}/resolve", json={'leg': unk, 'outcome': 'FILLED', 'reason': 'broker shows it filled', 'evidence': 'BROKER_TERMINAL', 'observed': 'broker terminal checked by the operator'}))
        self.assertEqual(r['status'], 'OPEN')
        self.assertNotIn(sent[1], sent[2:], 'the unknown leg is never re-sent; the remaining legs get new keys')
        # closing: shorts bought back first, then the hedges sold
        with patch('corei_os_mini.trading.oms.ticket', side_effect=fake(['FILLED'] * 4)) as t:
            c = self.ok(self.alice.post(f"{ST}/structures/{run['id']}/close", json={'reason': 'done for the week'}))
        self.assertEqual(c['status'], 'CLOSED')
        self.assertEqual([call.args[1].side for call in t.call_args_list], ['BUY', 'BUY', 'SELL', 'SELL'])

    def test_armed_structure_opens_and_closes_on_the_run(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        _s, _v, dep = self.deploy(connection, a, instrument, sizing={'method': 'FIXED_QTY', 'quantity': '0.10'})
        pv = {'underlying': 'NIFTY', 'structure': 'BULL_CALL_SPREAD', 'forward': '24000', 'vol_pct': '14', 'strike_step': '50', 'width_steps': 2, 'wing_steps': 4,
              'expiry_days': 7, 'lots': 1, 'lot_size': '75'}
        armed = self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'trigger': {'deployment_id': dep['id'], 'on': 'LONG'}, 'reason': 'open on long'}), 201)
        self.assertEqual(armed['status'], 'ARMED')
        self.assertEqual(structures.auto_due(), 0, 'no target yet')

        def trace(target):
            with self.connect() as db:
                db.execute("INSERT INTO si_traces(id, at, deployment_id, outcome, stage, target) VALUES (%s, now(), %s, 'ORDERED', 'decision', %s)", (uuid4(), dep['id'], target))
        trace('SHORT')
        self.assertEqual(structures.auto_due(), 0, 'a SHORT target does not open a LONG trigger')
        trace('LONG')
        self.assertEqual(structures.auto_due(), 1)
        with self.connect() as db:
            r = db.execute('SELECT status, trigger FROM si_structure_runs WHERE id=%s', (armed['id'],)).fetchone()
        self.assertEqual((r['status'], r['trigger']['opened_on']), ('OPEN', 'LONG'))
        self.assertEqual(structures.auto_due(), 0, 'still long: stays open')
        trace('FLAT')
        self.assertEqual(structures.auto_due(), 1)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT status FROM si_structure_runs WHERE id=%s', (armed['id'],)).fetchone()['status'], 'CLOSED')
        # a person can disarm an armed structure
        again = self.ok(self.alice.post(f'{ST}/structures', json={'preview': pv, 'trigger': {'deployment_id': dep['id']}, 'reason': 'arm again'}), 201)
        self.assertEqual(self.ok(self.alice.post(f"{ST}/structures/{again['id']}/close", json={'reason': 'changed my mind'}))['status'], 'CLOSED')

    # ---------- AI drafting ----------

    def test_ai_draft_and_rule_reader_fallback(self):
        self.setup_accounts()
        text = 'Buy EURUSD on 15 min when ema 20 crosses above ema 50, stop 1.5 atr, target 2r'
        plain = self.ok(self.alice.post(f'{ST}/describe', json={'text': text}))
        self.assertEqual(plain['source'], 'RULE_READER', 'no AI configured: the rule reader drafts it')
        cfg = {'provider': 'anthropic', 'model': 'm', 'url': 'https://example.invalid', 'key': 'k', 'timeout': 5}
        answer = {'symbols': ['EURUSD'], 'timeframe': 'M15', 'direction': 'LONG_ONLY',
                  'long_entry': [{'field': 'ema20', 'op': 'CROSSES_ABOVE', 'value': 'ema50'}], 'long_exit': [{'field': 'ema20', 'op': '<', 'value': 'ema50'}],
                  'stop_atr': 1.5, 'target_r': 2, 'risk_pct': None, 'confirm': [], 'notes': 'exit when the averages cross back'}
        with patch('corei_os_mini.trading.decision.ai_config', return_value=cfg), \
             patch('corei_os_mini.trading.decision.ai_status', return_value={'configured': True, 'why': ''}), \
             patch('corei_os_mini.trading.decision._post', return_value={'content': [{'type': 'text', 'text': 'Here: ' + json.dumps(answer)}]}):
            ai = self.ok(self.alice.post(f'{ST}/describe', json={'text': text}))
            self.assertEqual(ai['source'], 'AI')
            self.assertEqual(ai['definition']['logic']['parameters']['long_entry'][0]['op'], 'CROSSES_ABOVE')
            self.assertEqual(ai['definition']['timeframes']['base'], 'M15')
            off = self.ok(self.alice.post(f'{ST}/describe', json={'text': text, 'use_ai': False}))
            self.assertEqual(off['source'], 'RULE_READER')
        with patch('corei_os_mini.trading.decision.ai_config', return_value=cfg), \
             patch('corei_os_mini.trading.decision.ai_status', return_value={'configured': True, 'why': ''}), \
             patch('corei_os_mini.trading.decision._post', return_value={'content': [{'type': 'text', 'text': '{"long_entry": [{"field": "nonsense(", "op": "??"}]}'}]}):
            bad = views.ai_draft(text)
        self.assertEqual(bad['source'], 'RULE_READER', 'an unusable AI answer falls back, and says so')
        self.assertIn('not usable', bad['ai'])

    # ---------- F&O contract rolls ----------

    def test_contract_roll_of_a_flat_paper_run(self):
        connection, (a, _b, _c), instrument = self.setup_accounts()
        fut = uuid4()
        with self.connect() as db:
            db.execute("INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision, tick_size, "
                       "min_quantity, quantity_step, contract_size, contract_unit, underlying, expiry, lot_size) "
                       "VALUES (%s,'EURXFUT','EURXFUT','FUTURE','USD','USD',5,2,0.00001,0.01,0.01,1,'unit','EURX',%s,1)", (fut, (datetime.now(UTC) + timedelta(days=10)).date()))
        mapping = self.ok(self.alice.post('/api/config/mappings', json={'connection_id': connection['id'], 'instrument_id': instrument['id'],
                                                                       'broker_symbol': 'EURUSD', 'usage': 'BOTH'}), 201)
        s, vid = self.studio('STU_ROLL')
        d = self.detail(vid)['definition']
        d['universe']['contract_rule'] = {'underlying': 'EURX', 'instrument': 'FUTURE', 'expiry': 'NEAREST_WEEKLY'}
        self.save(vid, d)
        self.approve(vid)
        dep = self.ok(self.alice.post(f'{ST}/versions/{vid}/go-live', json={'instrument_id': instrument['id'], 'account_id': a['id'], 'data_mapping_id': mapping['id'],
                                                                          'mode': 'PAPER', 'activate': True, 'reason': 'runs by contract rule'}), 201)['deployment']
        self.assertEqual(rolls.due(), 1, 'no mapping for the new contract: a proposal')
        self.assertEqual(rolls.due(), 0, 'proposed once a day')
        with self.connect() as db:
            prop = db.execute("SELECT reason FROM si_case_events WHERE strategy_id=%s AND kind='PROPOSAL' AND data->>'type'='ROLL'", (s['id'],)).fetchone()
        self.assertIn('mapping', prop['reason'])
        self.ok(self.alice.post(f"{ST}/deployments/{dep['id']}/roll"), 409)
        self.ok(self.alice.post('/api/config/mappings', json={'connection_id': connection['id'], 'instrument_id': str(fut), 'broker_symbol': 'EURXFUT', 'usage': 'BOTH'}), 201)
        self.assertEqual(rolls.due(), 1)
        with self.connect() as db:
            new = db.execute("SELECT * FROM cfg_deployments WHERE rolled_from=%s", (dep['id'],)).fetchone()
            old = db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()
        self.assertEqual((str(new['instrument_id']), new['origin'], new['status'], old['status']), (str(fut), 'ROLL', 'ACTIVE', 'ENDED'))
        self.assertEqual(rolls.due(), 0, 'the new run is on the contract the rule points at')
