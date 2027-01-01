"""Recover collection plans after a disk pause (1.50.0, audit L-01): a person lists and resumes the plans the disk guard
paused, together, with a reason, once the disk is below the pause level. Nothing resumes by itself.

Why it exists: on 21–25 Dec 2026 the disk guard paused 9 of 13 collection plans ("Paused automatically: disk 92%"). After
space was freed nothing said which plans the guard had paused, and each had to be resumed one at a time.
Purpose: the guard pauses research and monitoring plans and leaves trading feeds; the preview lists exactly the plans
the guard paused, not one a person paused; resume is refused while the disk is at or above the pause level; below it,
the listed plans resume in one audited step with one event; a plan a person paused stays paused; a second request
resumes nothing more; a chosen subset resumes only that subset; a view-only login cannot resume.
Must never: rely on another test's data (own schema per test); touch a strategy run, a cockpit watch or an order.
Dependencies: COREI_TEST_DATABASE_URL, tests.test_market_data fixtures. Consumers: pytest.
"""
from __future__ import annotations

import importlib
import importlib.util
from unittest.mock import patch


def _load(name):
    return importlib.import_module(name) if importlib.util.find_spec(name) else importlib.import_module('tests.' + name)


tm = _load('test_market_data')
tds = _load('test_decision_safety')
from corei_os_mini.md import store as mdstore  # noqa: E402

DISK = 'corei_os_mini.md.plans.disk_state'


def disk(used):
    return patch(DISK, return_value={'used_pct': used, 'free_gb': 10.0, 'warn_pct': 85.0, 'pause_pct': 92.0})


@tds.only_own_tests
class DiskPauseRecovery(tm.MarketData):
    def world(self):
        _, (a, b, _c), instrument = self.setup_accounts()
        feed = self.plan(a, instrument, 'EU_FEED')                                       # a trading feed: the guard leaves it
        research = self.plan(b, None, 'EU_RESEARCH', purpose='RESEARCH')
        monitor = self.plan(_c, None, 'EU_MONITOR', purpose='MONITORING')
        for p in (feed, research, monitor):
            self.start(p)
        return feed, research, monitor

    def status(self, plan):
        with self.connect() as db:
            return db.execute('SELECT status, status_reason, updated_by FROM md_collection_plans WHERE id=%s', (plan['id'],)).fetchone()

    def test_guard_pauses_and_a_person_resumes_once_the_disk_is_below_the_level(self):
        feed, research, monitor = self.world()
        self.assertEqual(sorted(mdstore.pause_for_disk(93.4, 92)), ['EU_MONITOR', 'EU_RESEARCH'])
        self.assertEqual(self.status(feed)['status'], 'ACTIVE', 'a trading feed is never paused by the guard')
        with disk(93.4):
            pre = self.ok(self.alice.get('/api/md/plans/disk-paused'))
            self.assertEqual([p['code'] for p in pre['items']], ['EU_MONITOR', 'EU_RESEARCH'])
            self.assertFalse(pre['can_resume'])
            self.assertIn('93.4% full', pre['why_not'])
            r = self.alice.post('/api/md/plans/disk-paused/resume', json={'reason': 'space was freed'})
            self.assertEqual(r.status_code, 409, 'the guard would pause them again at once')
        self.assertEqual(self.status(research)['status'], 'PAUSED')
        with disk(81.0):
            pre = self.ok(self.alice.get('/api/md/plans/disk-paused'))
            self.assertTrue(pre['can_resume'])
            out = self.ok(self.alice.post('/api/md/plans/disk-paused/resume', json={'reason': 'space was freed'}))
            self.assertEqual((sorted(out['resumed']), out['skipped']), (['EU_MONITOR', 'EU_RESEARCH'], []))
            again = self.ok(self.alice.post('/api/md/plans/disk-paused/resume', json={'reason': 'pressed twice'}))
            self.assertEqual(again['resumed'], [], 'a second request resumes nothing more')
            self.assertEqual(self.ok(self.alice.get('/api/md/plans/disk-paused'))['items'], [])
        st = self.status(research)
        self.assertEqual((st['status'], st['updated_by']), ('ACTIVE', 'alice'))
        self.assertIn('Resumed after the disk pause: space was freed', st['status_reason'])
        with self.connect() as db:
            audits = db.execute("SELECT actor, reason FROM cfg_audit_log WHERE action='MD_DISK_RESUME'").fetchall()
            events = db.execute("SELECT severity, detail FROM md_events WHERE kind='DISK' ORDER BY at DESC LIMIT 1").fetchone()
        self.assertEqual([(a['actor'], a['reason']) for a in audits], [('alice', 'space was freed')] * 2, 'one audit row per plan')
        self.assertEqual((events['severity'], sorted(events['detail']['resumed_plans']), events['detail']['by']), ('INFO', ['EU_MONITOR', 'EU_RESEARCH'], 'alice'))

    def test_a_plan_a_person_paused_is_never_resumed_and_a_subset_stays_a_subset(self):
        feed, research, monitor = self.world()
        mdstore.pause_for_disk(95.0, 92)
        # A person takes over one of them: their pause and their reason now stand
        with self.connect() as db:
            v = db.execute('SELECT version FROM md_collection_plans WHERE id=%s', (monitor['id'],)).fetchone()['version']
        self.ok(self.alice.post(f"/api/md/plans/{monitor['id']}/status", json={'status': 'ACTIVE', 'version': v, 'reason': 'try it'}))
        self.ok(self.alice.post(f"/api/md/plans/{monitor['id']}/status", json={'status': 'PAUSED', 'version': v + 1, 'reason': 'paused by hand: not needed'}))
        with disk(70.0):
            pre = self.ok(self.alice.get('/api/md/plans/disk-paused'))
            self.assertEqual([p['code'] for p in pre['items']], ['EU_RESEARCH'], 'a plan a person paused is not offered')
            out = self.ok(self.alice.post('/api/md/plans/disk-paused/resume', json={'plan_ids': [monitor['id']], 'reason': 'only this one'}))
            self.assertEqual(out['resumed'], [])
            self.assertIn('not paused by the disk guard any more', out['skipped'][0]['why'])
            self.assertEqual(self.status(monitor)['status'], 'PAUSED')
            self.assertEqual(self.status(research)['status'], 'PAUSED', 'a subset that names another plan leaves this one alone')
            self.ok(self.alice.post('/api/md/plans/disk-paused/resume', json={'reason': 'x'}), 422)
            self.assertEqual(self.ok(self.alice.post('/api/md/plans/disk-paused/resume', json={'plan_ids': [research['id']], 'reason': 'this one'}))['resumed'],
                             ['EU_RESEARCH'])
        self.assertEqual(self.status(monitor)['status_reason'], 'paused by hand: not needed')
