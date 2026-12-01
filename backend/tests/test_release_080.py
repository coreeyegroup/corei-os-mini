"""Release 0.80.0 unit evidence (no database): several environments per desk and per-strategy confirmation timeframes.

Evidence for: env_for picks each account's environment (own DEMO / LIVE when chosen, else Paper, else Observe, else none);
OutputCfg reads older single-environment settings and keeps `environment` as the highest chosen; ideas.confirmed holds an
entry back unless every confirmation timeframe agrees with the side, and a timeframe without data is not a yes.
"""
from __future__ import annotations

import unittest

from pydantic import ValidationError

from corei_os_mini.trading import ideas
from corei_os_mini.trading.workspace_control import OutputCfg, env_for


class Environments(unittest.TestCase):
    def test_env_for(self):
        self.assertEqual(env_for(['PAPER', 'DEMO'], 'DEMO'), 'DEMO')
        self.assertEqual(env_for(['PAPER', 'DEMO'], 'LIVE'), 'PAPER')
        self.assertEqual(env_for(['OBSERVE', 'LIVE'], 'DEMO'), 'OBSERVE')
        self.assertEqual(env_for(['OBSERVE', 'PAPER'], 'PAPER'), 'PAPER')
        self.assertIsNone(env_for(['LIVE'], 'DEMO'))

    def test_output_cfg(self):
        self.assertEqual(OutputCfg().environments, ['OBSERVE'])
        self.assertEqual(OutputCfg(environment='DEMO').environments, ['DEMO'])
        o = OutputCfg(environment='OBSERVE', environments=['LIVE', 'PAPER'])
        self.assertEqual((o.environments, o.environment), (['PAPER', 'LIVE'], 'LIVE'))
        with self.assertRaises(ValidationError):
            OutputCfg(environments=['PAPER', 'PAPER'])


class Confirmation(unittest.TestCase):
    idea = {'side': 'BUY', 'mtf': {'now': [{'timeframe': 'M5', 'state': 'UP'}, {'timeframe': 'H1', 'state': 'UP'},
                                           {'timeframe': 'H4', 'state': 'DOWN'}]}}

    def test_confirmed(self):
        self.assertEqual(ideas.confirmed(self.idea, ideas.Selection()), [])
        self.assertEqual(ideas.confirmed(self.idea, ideas.Selection(confirm=['H1'])), [])
        why = ideas.confirmed(self.idea, ideas.Selection(confirm=['H1', 'H4', 'D1']))
        self.assertEqual(why, ['CONFIRM_TIMEFRAMES: H4 DOWN, D1 no data (each must be UP)'])
        self.assertTrue(ideas.confirmed({'error': 'boom'}, ideas.Selection(confirm=['H1']))[0].startswith('CONFIRM_NO_IDEA'))

    def test_verdict_includes_confirmation(self):
        idea = {**self.idea, 'strength': 50, 'rr': '2', 'expected_r': None, 'probability': None, 'samples': 0}
        self.assertTrue(any(w.startswith('CONFIRM_TIMEFRAMES') for w in ideas.verdict(idea, ideas.Selection(enabled=True, confirm=['H4']))))


if __name__ == '__main__':
    unittest.main()
