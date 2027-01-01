"""Part 3C · Strategy readiness and promotion evidence (1.49.0, DEC-214; audit ADD-01, ADD-02, N7, D3, D8, D9, T2, T3, T4,
T6, T9, T12): a gate judges one exact candidate version on its own records, and every screen shows one readiness answer.

Why it exists: gate G4 took the earliest Paper run of the strategy, whatever its version, account or timeframe, counted
calendar days since activation and passed with decay and health never measured, so a paused, losing Paper run read as
ready for Pilot. G2, G3, G5 and G6 read the latest record of any version. Three screens gave three next steps.
Purpose (each fixture fails on 1.48.0): a calendar-old Paper run with no evaluated bar, no closed trade and no measured
health does not pass; the measured, healthy record passes and stores which version and run it judged; a new approved
version makes the stored result expired and the old run no record; a losing record reads "Review paper results", paused
or not; a missing measure is "not measured", never a pass where the mode requires it; two Paper runs started at the same
moment need a named record; research gates read the candidate's own backtest and robustness run; a run on another
timeframe than the backtest fails the scope check; never evaluated, failed, passed, expired and waived are five
different states; a waiver holds for the version it was given for; the runtime counts a day once a bar is evaluated and
never for a paused run; the Strategy book, the case, the readiness list and the desk give the same label and next step.
Must never: rely on another test's data (own schema per test); place a real order (paper accounts only).
Dependencies: COREI_TEST_DATABASE_URL, tests.test_strategy_intelligence fixtures. Consumers: pytest.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import timedelta
from unittest.mock import patch


def _load(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


tsi = _load('test_strategy_intelligence')
tds = _load('test_decision_safety')
tt = tsi.tt
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.stratintel import evidence, gates, live, readiness  # noqa: E402
from corei_os_mini.trading import runtime  # noqa: E402

SI = tsi.SI
OPEN = patch('corei_os_mini.md.markets.is_open', return_value=True)


@tds.only_own_tests
class Readiness(tsi.StrategyIntelligence):
    def world(self, code='RD_EMA'):
        """One strategy with an approved v1, a collected EURUSD feed and the mapping its runs use."""
        self.connection, (self.a, self.b, self.c), self.instrument = self.setup_accounts()
        self.start(self.plan(self.a, self.instrument, 'EU_RD'))
        self.mapping = self.ok(self.alice.post('/api/config/mappings', json={'connection_id': self.connection['id'], 'instrument_id': self.instrument['id'],
                                                                            'broker_symbol': 'EURUSD', 'usage': 'BOTH'}), 201)
        s, v = self.strategy(code)
        self.approve(v)
        return s, v

    def approve(self, v):
        return self.ok(self.bob.post(f"/api/config/strategy-versions/{v['id']}/approve", json={'version': v['version']}))

    def version(self, s, **params):
        return self.ok(self.alice.post(f"/api/config/strategies/{s['id']}/versions",
                                       json={'algorithm': 'EMA_CROSSOVER', 'parameters': {'timeframe': 'M5', 'fast': 3, 'slow': 8, **params}}), 201)

    def deployed(self, s, v, account=None, activate=True, **extra):
        dep = self.ok(self.alice.post('/api/config/deployments', json={
            'strategy_id': s['id'], 'strategy_version_id': v['id'], 'instrument_id': self.instrument['id'], 'account_id': (account or self.a)['id'],
            'data_mapping_id': self.mapping['id'], 'sizing': {'method': 'FIXED_QTY', 'quantity': '0.10'}, **extra}), 201)
        if activate:
            dep = self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/activate", json={'version': dep['version'], 'reason': 'paper record run'}))
        return dep

    def backtest(self, v):
        """A backtest of this version on EURUSD M5 (three days of bars), as the Backtest tab runs it."""
        start = tt.NOW - timedelta(days=3)
        if not getattr(self, '_bars', False):
            closes = [1.10 + 0.002 * ((i // 20) % 2 and 20 - i % 20 or i % 20) / 20 + 0.00002 * i for i in range(600)]
            self.bars(self.a['id'], closes, start)
            self._bars = True
        return self.ok(self.alice.post('/api/trading/backtests', json={'strategy_version_id': v['id'], 'account_id': self.a['id'], 'broker_symbol': 'EURUSD',
                                                                       'range_from': start.isoformat(), 'range_to': tt.NOW.isoformat(), 'quantity': '1',
                                                                       'spread_ticks': 2}), 201)

    def sql(self, text, args=()):
        with self.connect() as db:
            return db.execute(text, args)

    def thresholds(self, **values):
        self.ok(self.bob.put(f'{SI}/settings', json={'values': {'thresholds': {'PROFESSIONAL': values}}, 'reason': 'fixture thresholds'}))

    def days(self, dep, n, version_id=None):
        """n days on which the runtime evaluated a bar of this run (what runtime.cycle writes, one row per day)."""
        for i in range(n):
            self.sql("INSERT INTO si_active_days(deployment_id, strategy_version_id, day, bars, source) VALUES (%s,%s,current_date - %s::int, 12, 'RUNTIME') "
                     'ON CONFLICT DO NOTHING', (dep['id'], version_id or dep['strategy_version_id'], i + 1))

    def trade(self, dep, bought, sold, account=None):
        """One closed paper trade through the order engine: buy at one quote, flatten at another."""
        acc = (account or self.a)['id']
        self.quote(acc, bought, bought + 0.0001)
        self.ok(self.alice.post('/api/trading/signals', json={'deployment_id': dep['id'], 'side': 'BUY', 'reason': 'fixture entry'}), 201)
        self.quote(acc, sold, sold + 0.0001)
        self.ok(self.alice.post('/api/trading/signals', json={'deployment_id': dep['id'], 'side': 'FLAT', 'reason': 'fixture exit'}), 201)

    def gate(self, s, g):
        return self.ok(self.alice.post(f"{SI}/cases/{s['id']}/gates/{g}"))

    def check(self, result, name):
        return next(c for c in result['checks'] if c['name'] == name)

    def ready(self, s):
        return self.ok(self.alice.get(f"{SI}/readiness/{s['id']}"))

    # ---------- ADD-01: G4 on the exact candidate's measured record ----------

    @OPEN
    def test_g4_needs_the_measured_record_of_the_exact_version(self, _open):
        s, v1 = self.world()
        self.thresholds(paper_days=3, paper_trades=2, paper_require_decay=False)
        self.backtest(v1)
        dep = self.deployed(s, v1)
        self.sql("UPDATE cfg_deployments SET activated_at = now() - interval '40 days' WHERE id=%s", (dep['id'],))
        g4 = self.gate(s, 'G4')
        self.assertFalse(g4['passed'], 'forty calendar days with no evaluated bar, no closed trade and no measured health are no Paper record')
        self.assertEqual((self.check(g4, 'active paper days')['value'], self.check(g4, 'active paper days')['threshold']), ('0', '3'))
        self.assertIn('40 calendar day', self.check(g4, 'active paper days')['detail'])
        self.assertFalse(self.check(g4, 'result after costs')['measured'], 'nothing closed: not measured, never zero')
        self.assertFalse(self.check(g4, 'operational health')['passed'], 'health that was never measured does not pass')
        r = self.ready(s)
        self.assertEqual((r['state'], r['label']), ('PAPER_INCOMPLETE', 'Paper active · Paper evidence incomplete'))
        # The measured, healthy record of this very version passes and says what it judged
        self.days(dep, 3)
        self.trade(dep, 1.0800, 1.0830)
        self.trade(dep, 1.0810, 1.0835)
        self.assertEqual(live.tick('test')['errors'], [])
        g4 = self.gate(s, 'G4')
        self.assertTrue(g4['passed'], [c for c in g4['checks'] if not c['passed']])
        self.assertEqual(g4['candidate']['version_id'], v1['id'])
        stored = self.sql("SELECT candidate_version_id, evidence FROM si_gate_results WHERE strategy_id=%s AND gate='G4' ORDER BY at DESC LIMIT 1", (s['id'],)).fetchone()
        self.assertEqual(str(stored['candidate_version_id']), v1['id'])
        rec = stored['evidence']['records']
        self.assertEqual((rec['paper_deployment_id'], rec['account'], rec['book'], rec['timeframe']), (dep['id'], 'VTM_A', 'PAPER', 'M5'))
        self.assertEqual((rec['active_days']['days'], rec['performance']['closed_trades']), (3, 2))
        self.assertGreater(float(rec['performance']['net_after_costs']), 0)
        r = self.ready(s)
        self.assertEqual((r['state'], r['label']), ('READY_FOR_PILOT', 'Paper active · Ready for Pilot'))
        self.assertEqual(r['record']['performance']['closed_trades'], 2)
        self.assertIsNotNone(r['record']['measured_at'], 'health is shown with the time it was measured')
        # A complete record stays a record when the run is paused; the label says so
        self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/pause", json={'version': self.dep_version(dep), 'reason': 'pause after the record'}))
        self.assertEqual(self.ready(s)['label'], 'Paper paused · Ready for Pilot')
        # A new approved version is a new candidate: the old run is no record of it, and the stored pass is expired
        v2 = self.version(s, fast=4)
        self.approve(v2)
        r = self.ready(s)
        self.assertEqual(r['candidate']['number'], 2)
        self.assertEqual(r['gates']['G4']['state'], 'EXPIRED', r['gates']['G4'])
        self.assertIn('candidate is now v2', r['gates']['G4']['text'])
        g4 = self.gate(s, 'G4')
        self.assertFalse(g4['passed'])
        self.assertIn('no Paper run of v2', self.check(g4, 'paper run of this version')['detail'])
        self.assertIn('v1', self.check(g4, 'paper run of this version')['detail'], 'it says whose record exists')
        # A person can name v1 as the candidate again (audited); then its record counts
        back = self.ok(self.alice.post(f"{SI}/cases/{s['id']}/candidate", json={'version_id': v1['id'], 'reason': 'promote v1, v2 is still in research'}))
        self.assertEqual((back['candidate']['number'], back['candidate']['basis']), (1, 'NAMED'))
        self.assertTrue(self.gate(s, 'G4')['passed'])
        kinds = [e['kind'] for e in self.ok(self.alice.get(f"{SI}/cases/{s['id']}/history"))['items']]
        self.assertIn('CANDIDATE', kinds)
        self.ok(self.alice.post(f"{SI}/cases/{s['id']}/candidate", json={'version_id': str(self.b['id']), 'reason': 'not a version of it'}), 422)

    def dep_version(self, dep):
        return self.sql('SELECT version FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()['version']

    @OPEN
    def test_losing_missing_and_paused_records_are_told_apart(self, _open):
        s, v1 = self.world()
        self.thresholds(paper_days=2, paper_trades=1, paper_require_decay=True)
        dep = self.deployed(s, v1)
        self.days(dep, 2)
        self.trade(dep, 1.0830, 1.0790)   # bought high, sold low: a measured loss
        self.assertEqual(live.tick('test')['errors'], [])
        g4 = self.gate(s, 'G4')
        net = self.check(g4, 'result after costs')
        self.assertTrue(net['measured'])
        self.assertFalse(net['passed'])
        self.assertLess(float(net['value']), 0)
        decay = self.check(g4, 'no edge decay')
        self.assertEqual((decay['passed'], decay['measured']), (False, False), 'decay not measured fails where the mode requires it')
        self.assertIn('not measured', decay['detail'])
        r = self.ready(s)
        self.assertEqual((r['state'], r['label']), ('REVIEW_PAPER', 'Paper active · Review paper results'))
        self.assertIn('result after costs', r['next_step'])
        self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/pause", json={'version': self.dep_version(dep), 'reason': 'losing on paper'}))
        r = self.ready(s)
        self.assertEqual(r['label'], 'Paper paused · Review paper results', 'the 7 Dec example')
        self.assertNotIn('Promote', r['next_step'])
        self.assertIn('no run is active', r['records_differ']['text'])
        self.assertIn('1 run(s) paused', r['records_differ']['text'])
        # Where the mode does not require the decay reading it is shown as not measured and does not decide
        self.thresholds(paper_require_decay=False)
        decay = self.check(self.gate(s, 'G4'), 'no edge decay')
        self.assertEqual((decay['passed'], decay['measured'], decay['kind']), (True, False, 'INFO'))

    @OPEN
    def test_two_paper_runs_need_a_named_record(self, _open):
        s, v1 = self.world()
        self.thresholds(paper_days=1, paper_trades=0, paper_require_decay=False)
        one, two = self.deployed(s, v1, self.a), self.deployed(s, v1, self.b)
        self.sql("UPDATE cfg_deployments SET activated_at = '2026-12-01T00:00:00+00' WHERE id = ANY(%s)", ([one['id'], two['id']],))
        g4 = self.gate(s, 'G4')
        pick = self.check(g4, 'paper run of this version')
        self.assertFalse(pick['passed'], 'two runs started at the same moment: neither is picked silently')
        self.assertIn('2 Paper runs of v1 qualify', pick['detail'])
        self.assertEqual(self.ready(s)['state'], 'PAPER_INCOMPLETE')
        named = self.ok(self.alice.post(f"{SI}/cases/{s['id']}/candidate", json={'version_id': v1['id'], 'paper_deployment_id': two['id'],
                                                                                 'reason': 'the VTM_B book is the record'}))
        self.assertEqual(named['record']['account'], 'VTM_B')
        self.assertIn('named on the case', self.check(self.gate(s, 'G4'), 'paper run of this version')['detail'])
        # A run of another version cannot be named as the record of this one
        v2 = self.version(s, fast=5)
        self.approve(v2)
        other = self.deployed(s, v2, self.c)
        r = self.alice.post(f"{SI}/cases/{s['id']}/candidate", json={'version_id': v1['id'], 'paper_deployment_id': other['id'], 'reason': 'wrong version run'})
        self.assertEqual(r.status_code, 422)
        self.assertIn('is of v2', r.json()['detail'])
        # Back to the rule: v2 is the candidate and has exactly one run
        self.ok(self.alice.post(f"{SI}/cases/{s['id']}/candidate", json={'reason': 'return to the rule'}))
        self.assertIn('the only Paper run of v2', self.check(self.gate(s, 'G4'), 'paper run of this version')['detail'])

    # ---------- ADD-02: the research, pilot and live gates read their own version ----------

    def test_research_and_live_gates_read_the_candidate_only(self):
        s, v1 = self.world()
        bt1 = self.backtest(v1)
        self.ok(self.alice.post(f"{SI}/research/robustness/{bt1['id']}"))
        self.assertEqual(self.check(self.gate(s, 'G2'), 'a backtest of this version')['passed'], True)
        v2 = self.version(s, fast=4)     # a new draft: the research gates now judge v2
        g2 = self.gate(s, 'G2')
        self.assertEqual(g2['candidate']['number'], 2)
        self.assertFalse(g2['passed'])
        self.assertIn('the latest backtest is of v1, not of the candidate v2', g2['checks'][0]['detail'])
        g3 = self.gate(s, 'G3')
        self.assertIn('the latest robustness run is of v1', g3['checks'][0]['detail'])
        bt2 = self.backtest(v2)
        g2 = self.gate(s, 'G2')
        self.assertTrue(self.check(g2, 'a backtest of this version')['passed'])
        stored = self.sql("SELECT evidence FROM si_gate_results WHERE strategy_id=%s AND gate='G2' ORDER BY at DESC LIMIT 1", (s['id'],)).fetchone()['evidence']
        self.assertEqual((stored['records']['backtest_id'], stored['candidate']['number'], stored['policy']['mode']), (bt2['id'], 2, 'PROFESSIONAL'))
        # G6 and the promotion gates judge the latest approved version, or the one named
        g6 = self.gate(s, 'G6')
        self.assertEqual((g6['candidate']['number'], g6['passed']), (1, True), 'v2 is a draft: the approved v1 is the promotion candidate')
        self.approve(self.sql_version(v2))
        self.assertEqual(self.gate(s, 'G6')['candidate']['number'], 2)
        self.ok(self.alice.post(f"{SI}/cases/{s['id']}/candidate", json={'version_id': v1['id'], 'reason': 'v1 is the one going live'}))
        self.assertEqual(self.gate(s, 'G6')['candidate']['number'], 1)
        # T6: an approval whose evidence snapshot was never stored is shown as such; nothing is inferred
        self.sql('UPDATE cfg_strategy_versions SET evidence=NULL, approval_exception=NULL WHERE id=%s', (v1['id'],))
        info = self.check(self.gate(s, 'G6'), 'approval evidence on record')
        self.assertEqual((info['passed'], info['kind']), (True, 'INFO'))
        self.assertIn('no evidence snapshot was stored', info['detail'])
        case = self.case(s['id'])
        self.assertEqual(next(v for v in case['versions'] if v['id'] == v1['id'])['approval_record'], 'no evidence snapshot was stored with this approval')
        # A run on another timeframe than the version's backtest fails the scope check of G4
        self.thresholds(paper_days=0, paper_trades=0, paper_require_decay=False)
        dep = self.deployed(s, self.sql_version(v1), timeframe='M15')
        scope = self.check(self.gate(s, 'G4'), "backtest on the run's instrument and timeframe")
        self.assertFalse(scope['passed'])
        self.assertIn('M15', scope['detail'])
        self.sql("UPDATE cfg_deployments SET timeframe='M5' WHERE id=%s", (dep['id'],))
        self.assertTrue(self.check(self.gate(s, 'G4'), "backtest on the run's instrument and timeframe")['passed'])
        # G5 counts the pilot run of the candidate only, in active days
        self.thresholds(pilot_days=2)
        self.sql("""UPDATE cfg_deployments SET mode='BROKER', pilot='{"fraction": "0.1"}'::jsonb WHERE id=%s""", (dep['id'],))
        self.days(dep, 2, version_id=v2['id'])      # days of another version on the same run do not count
        pilot = self.check(self.gate(s, 'G5'), 'pilot days')
        self.assertEqual((pilot['passed'], pilot['value']), (False, '0'))
        self.days(dep, 2)
        self.assertEqual(self.check(self.gate(s, 'G5'), 'pilot days')['value'], '2')

    def sql_version(self, v):
        return dict(self.sql('SELECT id::text AS id, version FROM cfg_strategy_versions WHERE id=%s', (v['id'],)).fetchone())

    # ---------- T2: five gate states; a waiver belongs to its version ----------

    def test_gate_states_and_waiver_scope(self):
        s, v1 = self.world()
        states = self.ready(s)['gates']
        self.assertEqual({g: x['state'] for g, x in states.items()}, {g: 'NEVER' for g in gates.GATES}, 'nothing evaluated is not "0 of 7 passed"')
        self.assertEqual(states['G2']['text'], 'Never evaluated')
        self.gate(s, 'G0')
        self.gate(s, 'G6')
        states = self.ready(s)['gates']
        self.assertEqual((states['G0']['state'], states['G6']['state'], states['G4']['state']), ('FAILED', 'PASSED', 'NEVER'))
        self.assertIn('hypothesis', states['G0']['failing'][0])
        self.assertIn('for v1', states['G6']['text'])
        self.sql("UPDATE si_gate_results SET at = now() - interval '45 days' WHERE strategy_id=%s AND gate='G6'", (s['id'],))
        self.assertEqual(self.ready(s)['gates']['G6']['state'], 'EXPIRED')
        self.assertIn('45 days ago', self.ready(s)['gates']['G6']['text'])
        # A waiver names the version it was given for and stops with that candidate
        w = self.ok(self.bob.post(f"{SI}/cases/{s['id']}/waive", json={'gate': 'G4', 'days': 7, 'reason': 'owner accepts the short record of v1'}))
        self.assertEqual(w['version_number'], 1)
        st = self.ready(s)['gates']['G4']
        self.assertEqual((st['state'], st['waiver']['by'], st['waiver']['scope']), ('WAIVED', 'bob', 'this version'))
        v2 = self.version(s, fast=4)
        self.approve(v2)
        with store.transaction('read') as db:
            self.assertFalse(gates.waived(db, s['id'], 'G4'), 'a waiver given for v1 does not carry over to v2')
        self.assertEqual(self.ready(s)['gates']['G4']['state'], 'NEVER')
        # A waiver recorded before this release (no version) keeps its scope: the whole strategy
        self.sql("""INSERT INTO si_case_events(id, strategy_id, kind, gate, data, actor, reason)
                    VALUES (gen_random_uuid(), %s, 'WAIVER', 'G5', jsonb_build_object('until', (now() + interval '5 days')::text), 'bob', 'older waiver')""", (s['id'],))
        st = self.ready(s)['gates']['G5']
        self.assertEqual((st['state'], st['waiver']['scope']), ('WAIVED', 'the strategy (recorded before 1.49.0)'))

    # ---------- the runtime's active-day ledger ----------

    @OPEN
    def test_a_day_counts_once_a_bar_is_evaluated_never_when_paused(self, _open):
        s, v1 = self.world()
        dep = self.deployed(s, v1)
        start = tt.NOW - timedelta(minutes=5 * 41)
        self.bars(self.a['id'], tt.series(40, False), start)
        self.quote(self.a['id'], 1.08000, 1.08010)
        runtime.cycle(tt.NOW)
        with store.transaction('read') as db:
            d = evidence.active_days(db, dep['id'], v1['id'])
        self.assertEqual((d['days'], d['bars'], d['from_signals']), (1, 1, 0))
        runtime.cycle(tt.NOW)
        with store.transaction('read') as db:
            self.assertEqual(evidence.active_days(db, dep['id'], v1['id'])['bars'], 1, 'the same bar is counted once')
        self.bars(self.a['id'], tt.series(41, True)[40:], start + timedelta(minutes=5 * 40))
        runtime.cycle(tt.NOW)
        with store.transaction('read') as db:
            d = evidence.active_days(db, dep['id'], v1['id'])
        self.assertEqual((d['days'], d['bars']), (1, 2), 'a second bar of the same day adds a bar, not a day')
        self.ok(self.bob.post(f"/api/config/deployments/{dep['id']}/pause", json={'version': self.dep_version(dep), 'reason': 'stop counting'}))
        self.bars(self.a['id'], [1.0850, 1.0860], start + timedelta(minutes=5 * 41))
        runtime.cycle(tt.NOW + timedelta(days=1))
        with store.transaction('read') as db:
            self.assertEqual(evidence.active_days(db, dep['id'], v1['id'])['bars'], 2, 'a paused run is not evaluated, so its days do not grow')

    # ---------- N7, T4, D3: one answer on every screen ----------

    @OPEN
    def test_every_screen_gets_the_same_answer(self, _open):
        s, v1 = self.world()
        self.thresholds(paper_days=2, paper_trades=1, paper_require_decay=False)
        r0 = self.ready(s)
        self.assertEqual((r0['state'], r0['label']), ('VERSION_APPROVED', 'Version approved'))
        self.assertIn('Deploy v1 on paper', r0['next_step'])
        dep = self.deployed(s, v1)
        one = self.ready(s)
        every = self.ok(self.alice.get(f'{SI}/readiness'))
        book = next(c for c in self.ok(self.alice.get(f'{SI}/cases'))['items'] if c['strategy_id'] == s['id'])
        case = self.case(s['id'])
        for name, got in (('readiness list', every['items'][s['id']]), ('Strategy book', book['readiness']), ('the case', case['readiness'])):
            self.assertEqual((got['state'], got['label'], got['next_step']), (one['state'], one['label'], one['next_step']), name)
        self.assertEqual((book['next_action'], case['next_action']), (one['next_step'], one['next_step']), 'the old field carries the same sentence')
        self.assertEqual(one['label'], 'Paper active · Paper evidence incomplete')
        self.assertIn('1 run(s) active', every['runs']['text'])
        self.assertEqual(case['paper_runs'][0]['deployment_id'], dep['id'])
        self.assertTrue(any('real-money activation keeps its own checks' in x for x in one['also']))
        with store.transaction('read') as db:
            self.assertEqual(readiness.answer(db, s['id'])['label'], one['label'])
