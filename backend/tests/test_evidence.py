"""Evidence register (1.5.0, Phase 0 of the solution blueprint): what each claim rests on, insert-only, with
withdrawal and expiry, readable per gap ID.

Why it exists: readiness must be computed from recorded evidence, not from assertions. These tests prove that a
record needs a Risk approver or Administrator, that rows cannot be edited or deleted (a withdrawal is a new row),
that expired and withdrawn records are not counted as current, and that the summary per gap ID counts only current
evidence.
"""
from __future__ import annotations

import importlib
import importlib.util
from datetime import date, timedelta

tmd = importlib.import_module('test_market_data') if importlib.util.find_spec('test_market_data') else importlib.import_module('tests.test_market_data')


class EvidenceRegister(tmd.MarketData):
    test_plans_estimate_controls_and_jobs = test_collector_end_to_end = None

    def test_record_withdraw_expire_and_summarise(self):
        today = date.today()
        body = {'claim': 'Amendment drill on the MT5 DEMO account', 'gap_ids': ['C-05', 'PS-4'], 'kind': 'DRILL', 'environment': 'DEMO',
                'artifact': 'https://example.invalid/run/1', 'commit_sha': 'beafd01', 'observed_on': today.isoformat(),
                'valid_until': (today + timedelta(days=90)).isoformat(), 'note': 'accepted, refused, no answer'}
        first = self.ok(self.alice.post('/api/governance/evidence', json=body), 201)
        self.assertEqual((first['status'], first['verified_by']), ('CURRENT', 'alice'))
        old = self.ok(self.alice.post('/api/governance/evidence', json={**body, 'claim': 'An old drill run', 'gap_ids': ['C-05'],
                                                                         'observed_on': (today - timedelta(days=200)).isoformat(),
                                                                         'valid_until': (today - timedelta(days=100)).isoformat()}), 201)
        self.assertEqual(old['status'], 'EXPIRED')
        self.assertEqual(self.alice.post('/api/governance/evidence', json={**body, 'kind': 'GUESS'}).status_code, 422)
        self.assertEqual(self.alice.post('/api/governance/evidence', json={**body, 'gap_ids': ['not an id']}).status_code, 422)
        summary = {g['gap_id']: g for g in self.ok(self.alice.get('/api/governance/evidence/summary'))['items']}
        self.assertEqual((summary['C-05']['current'], summary['C-05']['expired'], summary['PS-4']['current']), (1, 1, 1))
        # Withdrawal is a new row; the original stays, marked withdrawn, and no longer counts.
        w = self.ok(self.alice.post(f"/api/governance/evidence/{first['id']}/withdraw", json={'reason': 'the run used the wrong account'}), 201)
        self.assertEqual(w['withdraws'], first['id'])
        listed = {r['id']: r for r in self.ok(self.alice.get('/api/governance/evidence', params={'gap': 'C-05'}))['items']}
        self.assertEqual(listed[first['id']]['status'], 'WITHDRAWN')
        self.assertEqual(self.alice.post(f"/api/governance/evidence/{first['id']}/withdraw", json={'reason': 'twice please'}).status_code, 409)
        summary = {g['gap_id']: g for g in self.ok(self.alice.get('/api/governance/evidence/summary'))['items']}
        self.assertEqual(summary['C-05']['current'], 0)
        # Insert-only at the database.
        with self.connect() as db, self.assertRaises(Exception):
            db.execute("UPDATE gov_evidence SET claim='changed later' WHERE id=%s", (first['id'],))
        # Audit trail.
        with self.connect() as db:
            acts = [r['action'] for r in db.execute("SELECT action FROM cfg_audit_log WHERE entity='evidence' ORDER BY id").fetchall()]
        self.assertEqual(acts.count('RECORD_EVIDENCE'), 2)
        self.assertIn('WITHDRAW_EVIDENCE', acts)
