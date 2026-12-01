"""Release 0.82.0 unit evidence (no database): the desk decision engine, the AI analyst and the route to execution.

Evidence for: the analyst's answer is parsed strictly (one JSON object, known decision, 0-100 confidence); the packet
carries only the parts the desk chose and never a key; the provider call sends the key only in its header; the AI is
"not configured" without provider, model and key; the verdict holds an entry exactly as the route and role say
(engine must agree; CONFIRM must agree at the confidence; VETO blocks only an opposite call at the confidence; ADVISE
never blocks; a failure holds only when the desk holds on failure).
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from corei_os_mini.trading import decision as dec

EV = {'symbol': 'EURUSD', 'timeframe': 'H1', 'bar_time': '2026-12-01T10:00:00Z', 'close': '1.08500', 'decision': 'BUY', 'score': 55.0,
      'agreement': 80, 'holds': [], 'method': 'WEIGHTED', 'groups': {'mi': 40.0, 'si': 60.0, 'st': 100.0},
      'components': [{'name': 'mi_trend', 'group': 'mi', 'value': 40}, {'name': 'si_lib_rsi', 'group': 'si', 'value': 60},
                     {'name': 'st_x', 'group': 'st', 'value': 100}],
      'market': {'regime': 'TREND_UP', 'volatility': 'NORMAL', 'confidence': 70, 'reasons': []}, 'levels': {'zones': []},
      'plan': {'entry': '1.085', 'stop': '1.08', 'targets': ['1.095'], 'rr': 2.0}, 'calibration': {'now': {'probability': 58, 'trades': 40}},
      'input_fingerprint': 'abc'}
ENV = {'COREI_AI_PROVIDER': 'anthropic', 'COREI_AI_MODEL': 'model-x', 'COREI_AI_KEY': 'sk-test-only-not-a-real-key'}


def cfg(route='STRATEGY', role='OFF', **ai):
    return dec.DecisionCfg.model_validate({'route': route, 'ai': {'role': role, **ai}})


class Parse(unittest.TestCase):
    def test_strict(self):
        a = dec.parse_answer('```json\n{"decision":"buy","confidence":72.4,"rationale":"trend","risks":["news"],"invalidation":"below 1.08"}\n```')
        self.assertEqual((a['decision'], a['confidence'], a['risks']), ('BUY', 72, ['news']))
        for bad in ('no json here', '{"decision":"HOLD","confidence":50}', '{"decision":"BUY","confidence":"high"}', '{"decision":"SELL","confidence":140}'):
            with self.assertRaises(dec.AiError):
                dec.parse_answer(bad)


class Packet(unittest.TestCase):
    def test_only_chosen_parts(self):
        p = dec.packet(EV, ['MARKET', 'ENGINE'])
        self.assertEqual(set(p), {'symbol', 'timeframe', 'bar_time', 'close', 'market', 'engine'})
        self.assertEqual(p['engine']['decision'], 'BUY')
        self.assertIn('signals', dec.packet(EV, ['SIGNALS']))


class Provider(unittest.TestCase):
    def test_not_configured(self):
        with mock.patch.dict(os.environ, {'COREI_AI_PROVIDER': '', 'COREI_AI_KEY': '', 'COREI_AI_KEY_FILE': ''}):
            self.assertFalse(dec.ai_status()['configured'])
            with self.assertRaises(dec.AiError):
                dec.ask_ai({'symbol': 'X'})

    def test_anthropic_call_keeps_the_key_in_the_header(self):
        seen = {}
        def post(url, headers, body, timeout):
            seen.update(url=url, headers=headers, body=body)
            return {'content': [{'type': 'text', 'text': '{"decision":"SELL","confidence":66,"rationale":"r","risks":[],"invalidation":"i"}'}]}
        with mock.patch.dict(os.environ, ENV), mock.patch.object(dec, '_post', post):
            st = dec.ai_status()
            a = dec.ask_ai(dec.packet(EV, dec.PARTS_DEFAULT), 'Be conservative.')
        self.assertTrue(st['configured']); self.assertNotIn('key', st)
        self.assertEqual((a['decision'], a['confidence'], a['model']), ('SELL', 66, 'model-x'))
        self.assertEqual(seen['headers']['x-api-key'], ENV['COREI_AI_KEY'])
        self.assertNotIn(ENV['COREI_AI_KEY'], str(seen['body']) + str(a), 'the key is only in the header')
        self.assertIn('Be conservative.', seen['body']['messages'][0]['content'])

    def test_openai_compatible_and_failures(self):
        with mock.patch.dict(os.environ, {**ENV, 'COREI_AI_PROVIDER': 'openai'}), \
             mock.patch.object(dec, '_post', lambda *a: {'choices': [{'message': {'content': '{"decision":"WAIT","confidence":40}'}}]}):
            self.assertEqual(dec.ask_ai({'s': 1})['decision'], 'WAIT')
        def boom(*a):
            raise TimeoutError()
        with mock.patch.dict(os.environ, ENV), mock.patch.object(dec, '_post', boom):
            with self.assertRaises(dec.AiError):
                dec.ask_ai({'s': 1})


class Verdict(unittest.TestCase):
    def test_routes_and_roles(self):
        self.assertEqual(dec.verdict(cfg(), 'SELL', EV, None), [], 'STRATEGY route, AI off: nothing held')
        self.assertTrue(dec.verdict(cfg('ENGINE_CONFIRM'), 'SELL', EV, None)[0].startswith('ENGINE: BUY'))
        self.assertEqual(dec.verdict(cfg('ENGINE_CONFIRM'), 'BUY', EV, None), [])
        buy70 = {'decision': 'BUY', 'confidence': 70, 'rationale': 'r'}
        sell80 = {'decision': 'SELL', 'confidence': 80, 'rationale': 'r'}
        self.assertEqual(dec.verdict(cfg(role='CONFIRM', min_confidence=60), 'BUY', EV, buy70), [])
        self.assertTrue(dec.verdict(cfg(role='CONFIRM', min_confidence=75), 'BUY', EV, buy70)[0].startswith('AI: BUY at 70%'))
        self.assertTrue(dec.verdict(cfg(role='VETO', min_confidence=75), 'BUY', EV, sell80)[0].startswith('AI_VETO'))
        self.assertEqual(dec.verdict(cfg(role='VETO', min_confidence=90), 'BUY', EV, sell80), [], 'a veto needs its confidence')
        self.assertEqual(dec.verdict(cfg(role='ADVISE'), 'BUY', EV, sell80), [], 'ADVISE never blocks')
        self.assertTrue(dec.verdict(cfg(role='CONFIRM'), 'BUY', EV, {'error': 'timeout'})[0].startswith('AI_UNAVAILABLE'))
        self.assertEqual(dec.verdict(cfg(role='CONFIRM', on_failure='IGNORE'), 'BUY', EV, {'error': 'timeout'}), [])
        self.assertTrue(any(h.startswith('AI') for h in dec.verdict(cfg('ENGINE_AND_AI'), 'BUY', EV, None)), 'engine + AI needs the AI')


if __name__ == '__main__':
    unittest.main()
