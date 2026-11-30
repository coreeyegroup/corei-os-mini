"""Every block says what's next (release 0.77.0).

Evidence for: each pre-LIVE blocker is in plain words (no rule codes in the text) and carries a title, a fix and where to
fix it, and what the Go LIVE checklist needs to fix it in place (the account and the limit kinds); setting the limits
and the second-person check clears them; every Home problem has a destination; DEMO minimum uses the same words;
a collection plan says its next step.
(UI: ui/tests/configuration.cjs "Go LIVE", and next-step lines in trading.cjs / marketdata.cjs.)
"""
from __future__ import annotations

import importlib
import importlib.util
import re
import unittest

te = importlib.import_module('test_execution') if importlib.util.find_spec('test_execution') else importlib.import_module('tests.test_execution')
from corei_os_mini import config_store as store  # noqa: E402

CODE = re.compile(r'\bMAX_[A-Z_]+\b|\bfour-eyes rule is\b')


class Pure(unittest.TestCase):
    def test_plain_words_for_missing_limits(self):
        from corei_os_mini.trading.risk import missing_words
        self.assertEqual(missing_words([('MAX_DAILY_LOSS',)]), 'a daily loss stop')
        self.assertEqual(missing_words([('MAX_ORDER_NOTIONAL',), ('MAX_DAILY_LOSS',), ('MAX_POSITION_QTY', 'MAX_GROSS_EXPOSURE')]),
                         'a largest order value, a daily loss stop and a largest position or total exposure cap')


class NextSteps(te.Execution):
    def test_live_blockers_are_plain_and_fixable_in_place(self):
        _c, a, _b, _ins = self.real_account('LIVE')
        pol = self.ok(self.alice.get('/api/config/live-readiness'))
        self.assertFalse(pol['ok'])
        for u in pol['unmet']:
            self.assertTrue(u.get('title') and u.get('fix') and u.get('goto'), u)
            self.assertIsNone(CODE.search(u['detail']), f"rule code in the words a trader reads: {u['detail']}")
        lims = [u for u in pol['unmet'] if u['step'] == 'LIMITS']
        self.assertIn(a['id'], [u['account_id'] for u in lims])
        self.assertEqual(lims[0]['missing'], [['MAX_ORDER_NOTIONAL'], ['MAX_DAILY_LOSS'], ['MAX_POSITION_QTY', 'MAX_GROSS_EXPOSURE']])
        # What the checklist sends (per account) clears the steps.
        for lim in lims:
            for kind, value in (('MAX_ORDER_NOTIONAL', '500000'), ('MAX_DAILY_LOSS', '25000'), ('MAX_GROSS_EXPOSURE', '2000000')):
                self.ok(self.alice.post('/api/trading/risk/limits', json={'scope': 'ACCOUNT', 'target_id': lim['account_id'], 'kind': kind, 'value': value,
                                                                         'reason': 'Pre-LIVE risk limits'}), 201)
        cur = self.ok(self.alice.get('/api/trading/settings'))   # exactly what the checklist sends
        keep = ('runtime_enabled', 'max_quote_age_seconds', 'max_spread_atr_pct', 'block_on_event', 'min_strength', 'decision_mode', 'agree_count',
                'paper_slippage_ticks', 'default_capital')
        self.ok(self.alice.put('/api/trading/settings', json={**{k: cur[k] for k in keep}, 'live_four_eyes': 'ALL', 'version': cur['version'],
                                                              'reason': 'Go LIVE: hold every LIVE order'}))
        steps = {u['step'] for u in self.ok(self.alice.get('/api/config/live-readiness'))['unmet']}
        self.assertFalse({'LIMITS', 'SECOND_PERSON'} & steps, steps)
        # Every problem on Home has somewhere to go.
        for item in self.ok(self.alice.get('/api/config/overview'))['attention']:
            self.assertTrue(item.get('goto', {}).get('view'), item)

    def test_demo_minimum_and_plan_next_step(self):
        from corei_os_mini.trading import governance
        _c, a, _b, ins = self.real_account('DEMO')
        with store.transaction('read') as db:
            items = governance.demo_unmet(db)
        if items:   # the default profile may need nothing on DEMO
            self.assertTrue(all(CODE.search(i['detail']) is None and i['title'] for i in items), items)
        self.start(self.plan(a, ins, 'EU_NEXT'))
        plans = self.ok(self.alice.get('/api/md/plans'))['items']
        self.assertTrue(all('next_step' in p for p in plans))


# Only the tests defined here run in this class; the fixture's own tests run in test_execution.py.
for _name in [n for n in dir(NextSteps) if n.startswith('test_') and n not in vars(NextSteps)]:
    setattr(NextSteps, _name, None)

if __name__ == '__main__':
    unittest.main()
