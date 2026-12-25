"""Part 1 · Recovery and disk (OPS-01, OPS-02, OPS-03): the recovery chain tool.

Each test names the failure it guards against. The last class runs a real PostgreSQL cluster in a temporary folder
(archive → base backup → restore to a chosen time) and is skipped where PostgreSQL's server programs are not installed
or the tests run as root (PostgreSQL refuses to start as root)."""
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import corei_recovery as cr  # noqa: E402

SEG = 1 << 20   # 1 MB segments keep the fixtures small; PostgreSQL allows this size


def seg(n: int, tl: int = 1) -> str:
    return cr.seg_name(tl, n, SEG)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='corei-recovery-test-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / 'backups'
        self.wal = self.root / 'wal'
        self.wal.mkdir(parents=True)
        (self.root / 'base').mkdir()
        (self.wal / cr.MARKER).write_text(json.dumps({'system_id': '111', 'seg_size': SEG}))
        self.conf = {**cr.DEFAULTS, 'BACKUP_DIR': str(self.root), 'PORT': '1'}
        self.src = self.tmp / 'src'
        self.src.mkdir()

    def source(self, name: str, fill: bytes = b'a') -> Path:
        p = self.src / name
        p.write_bytes(fill * SEG)
        return p

    def put(self, n: int, form: str = 'gz', fill: bytes = b'a', tl: int = 1) -> None:
        data = fill * SEG
        if form in ('gz', 'both'):
            (self.wal / (seg(n, tl) + '.gz')).write_bytes(gzip.compress(data, 1))
        if form in ('plain', 'both'):
            (self.wal / seg(n, tl)).write_bytes(data)

    def backup(self, name: str, start: int, finished: datetime, sha: bool = True, system_id: str = '111', tamper: bool = False) -> Path:
        """A tar-format base backup with a real manifest: one data file, start position at segment `start`."""
        folder = self.root / 'base' / name
        folder.mkdir()
        body = b'table-data-' + name.encode()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as t:
            info = tarfile.TarInfo('base/1/1234')
            info.size = len(body)
            t.addfile(info, io.BytesIO(b'X' + body[1:] if tamper else body))
        (folder / 'base.tar.gz').write_bytes(buf.getvalue())
        lsn = lambda n: f'{(n * SEG) >> 32:X}/{(n * SEG) & 0xFFFFFFFF:X}'   # noqa: E731
        entry = {'Path': 'base/1/1234', 'Size': len(body), 'Last-Modified': '2026-12-01 00:00:00 GMT'}
        entry |= {'Checksum-Algorithm': 'SHA256', 'Checksum': hashlib.sha256(body).hexdigest()} if sha else {'Checksum-Algorithm': 'CRC32C', 'Checksum': '00000000'}
        head = json.dumps({'PostgreSQL-Backup-Manifest-Version': 1, 'Files': [entry],
                           'WAL-Ranges': [{'Timeline': 1, 'Start-LSN': lsn(start), 'End-LSN': lsn(start) + '1'}]}, indent=0)[:-2] + ',\n'
        (folder / 'backup_manifest').write_text(head + f'"Manifest-Checksum": "{hashlib.sha256(head.encode()).hexdigest()}"}}\n')
        (folder / 'corei-backup.json').write_text(json.dumps({'id': name, 'finished_at': finished.isoformat(), 'system_id': system_id, 'status': 'COMPLETE'}))
        return folder

    def plan(self, now: datetime):
        inv = cr.inventory(self.conf)
        return cr.plan(inv, cr.base_backups(self.conf, SEG, check=True), self.conf, now=now), inv


class ArchiveWriter(Base):
    def test_a_new_file_is_stored_compressed_and_restores_to_the_same_bytes(self):
        src = self.source(seg(5))
        self.assertEqual(cr.archive(src, seg(5), self.wal), 'stored')
        self.assertEqual([p.name for p in self.wal.iterdir() if p.name != cr.MARKER], [seg(5) + '.gz'])
        back = self.tmp / 'back'
        self.assertEqual(cr.restore(seg(5), back, self.wal), 'restored')
        self.assertEqual(back.read_bytes(), src.read_bytes())

    def test_a_repeat_of_the_same_file_succeeds_in_either_stored_form(self):
        src = self.source(seg(5))
        cr.archive(src, seg(5), self.wal)
        self.assertEqual(cr.archive(src, seg(5), self.wal), 'already stored')
        self.put(6, 'plain')                         # a copy made by the old plain-copy step
        self.assertEqual(cr.archive(self.source(seg(6)), seg(6), self.wal), 'already stored')
        self.assertFalse((self.wal / (seg(6) + '.gz')).exists(), 'a second form is never added beside a good one')

    def test_a_file_cut_short_by_a_full_disk_is_refused_and_kept_for_review(self):
        """21 Dec 2026: the old step saw the name, said 'exists' and blocked archiving for ever. Now it says why."""
        (self.wal / seg(7)).write_bytes(b'a' * (SEG // 3))
        with self.assertRaisesRegex(cr.Refused, 'already in the archive with other content'):
            cr.archive(self.source(seg(7)), seg(7), self.wal)
        self.assertEqual((self.wal / seg(7)).stat().st_size, SEG // 3, 'the file in doubt is left as it is')

    def test_other_bytes_under_the_same_name_are_refused(self):
        cr.archive(self.source(seg(8), b'a'), seg(8), self.wal)
        before = (self.wal / (seg(8) + '.gz')).read_bytes()
        with self.assertRaises(cr.Refused):
            cr.archive(self.source(seg(8), b'b'), seg(8), self.wal)
        self.assertEqual((self.wal / (seg(8) + '.gz')).read_bytes(), before)

    def test_an_interrupted_write_leaves_no_accepted_file_and_no_leftover(self):
        with mock.patch.object(cr.os, 'link', side_effect=OSError('power cut')):
            with self.assertRaises(OSError):
                cr.archive(self.source(seg(9)), seg(9), self.wal)
        self.assertEqual([p.name for p in self.wal.iterdir() if p.name != cr.MARKER], [])
        self.assertEqual(cr.archive(self.source(seg(9)), seg(9), self.wal), 'stored', 'the retry then succeeds')

    def test_low_space_refuses_before_writing(self):
        usage = shutil.disk_usage(self.wal)
        with mock.patch.object(cr.shutil, 'disk_usage', return_value=usage._replace(free=SEG)):
            with self.assertRaisesRegex(cr.Refused, 'not enough free space'):
                cr.archive(self.source(seg(10)), seg(10), self.wal)
        self.assertEqual([p.name for p in self.wal.iterdir() if p.name != cr.MARKER], [])

    def test_two_writers_for_one_name_end_with_one_file_and_both_succeed(self):
        src = self.source(seg(11))
        results, errors = [], []

        def go():
            try:
                results.append(cr.archive(src, seg(11), self.wal))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
        threads = [threading.Thread(target=go) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(sorted(set(results)), ['already stored', 'stored'][-len(set(results)):])
        self.assertEqual([p.name for p in self.wal.iterdir() if p.name != cr.MARKER], [seg(11) + '.gz'])

    def test_another_cluster_cannot_write_into_this_archive(self):
        cluster = self.tmp / 'cluster'
        (cluster / 'global').mkdir(parents=True)
        (cluster / 'global' / 'pg_control').write_bytes((222).to_bytes(8, 'little') + b'\0' * 100)
        with self.assertRaisesRegex(cr.Refused, 'another PostgreSQL cluster'):
            cr.archive(self.source(seg(12)), seg(12), self.wal, cluster)
        (cluster / 'global' / 'pg_control').write_bytes((111).to_bytes(8, 'little') + b'\0' * 100)
        self.assertEqual(cr.archive(self.source(seg(12)), seg(12), self.wal, cluster), 'stored')

    def test_history_and_backup_label_files_are_archived_and_other_names_refused(self):
        for name in ('00000002.history', seg(3) + '.00000028.backup', seg(4) + '.partial'):
            (self.src / name).write_text('x')
            self.assertEqual(cr.archive(self.src / name, name, self.wal), 'stored')
        (self.src / 'notes.txt').write_text('x')
        with self.assertRaises(cr.Refused):
            cr.archive(self.src / 'notes.txt', 'notes.txt', self.wal)

    def test_command_line_reports_failure_to_postgresql(self):
        (self.wal / seg(7)).write_bytes(b'short')
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / 'scripts' / 'corei_recovery.py'), *a], capture_output=True, text=True)   # noqa: E731
        bad = run('archive', str(self.source(seg(7))), seg(7), '--dir', str(self.wal), '--cluster-dir', str(self.tmp))
        self.assertEqual(bad.returncode, 1)
        self.assertIn('other content', bad.stderr)
        self.assertEqual(run('archive', str(self.source(seg(13))), seg(13), '--dir', str(self.wal), '--cluster-dir', str(self.tmp)).returncode, 0)


class RestoreReader(Base):
    def test_reads_the_old_plain_form_the_compressed_form_and_both_when_they_agree(self):
        for n, form in ((1, 'plain'), (2, 'gz'), (3, 'both')):
            self.put(n, form)
            out = self.tmp / f'out{n}'
            self.assertEqual(cr.restore(seg(n), out, self.wal), 'restored')
            self.assertEqual(out.stat().st_size, SEG)

    def test_a_file_not_in_the_archive_is_reported_as_missing_not_as_an_error(self):
        self.assertEqual(cr.restore(seg(99), self.tmp / 'x', self.wal), 'missing')
        self.assertFalse((self.tmp / 'x').exists())

    def test_two_forms_that_disagree_stop_recovery(self):
        self.put(4, 'plain', b'a')
        (self.wal / (seg(4) + '.gz')).write_bytes(gzip.compress(b'b' * SEG, 1))
        with self.assertRaisesRegex(cr.Refused, 'two forms that disagree'):
            cr.restore(seg(4), self.tmp / 'x', self.wal)

    def test_a_damaged_or_short_file_stops_recovery_and_leaves_no_target(self):
        good = gzip.compress(b'a' * SEG, 1)
        (self.wal / (seg(5) + '.gz')).write_bytes(good[:len(good) // 2])
        with self.assertRaisesRegex(cr.Refused, 'damaged'):
            cr.restore(seg(5), self.tmp / 'x', self.wal)
        (self.wal / seg(6)).write_bytes(b'a' * (SEG // 2))
        with self.assertRaisesRegex(cr.Refused, 'cut short'):
            cr.restore(seg(6), self.tmp / 'y', self.wal)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name in ('x', 'y')], [])

    def test_exit_codes_tell_postgresql_missing_from_damaged(self):
        self.put(7, 'gz')
        (self.wal / (seg(8) + '.gz')).write_bytes(b'not gzip')
        run = lambda n: subprocess.run([sys.executable, str(ROOT / 'scripts' / 'corei_recovery.py'), 'restore', seg(n), str(self.tmp / f'o{n}'),   # noqa: E731
                                        '--dir', str(self.wal)], capture_output=True, text=True).returncode
        self.assertEqual((run(7), run(99), run(8)), (0, 1, cr.STOP_RECOVERY))
        self.assertGreater(cr.STOP_RECOVERY, 128, 'PostgreSQL aborts recovery only on an exit above 128')


    def test_an_unexpected_error_while_reading_stops_the_restore_instead_of_ending_it_early(self):
        self.put(5)
        with mock.patch.object(cr, 'restore', side_effect=PermissionError('archive folder not readable')):
            code = cr.main(['restore', seg(5), str(self.tmp / 'out'), '--dir', str(self.wal)])
        self.assertEqual(code, cr.STOP_RECOVERY, 'exit 1 would mean "the archive ends here" to PostgreSQL')


class BaseBackups(Base):
    def test_a_backup_counts_only_when_every_file_matches_its_manifest(self):
        now = datetime.now(timezone.utc)
        self.backup('20261201T000000Z', 10, now - timedelta(days=9))
        self.backup('20261208T000000Z', 20, now - timedelta(days=2), tamper=True)
        recs = {b['id']: b for b in cr.base_backups(self.conf, SEG, check=True)}
        self.assertEqual(recs['20261201T000000Z']['verified']['level'], 'FILES')
        self.assertEqual(recs['20261201T000000Z']['start_segment'], seg(10))
        self.assertEqual(recs['20261208T000000Z']['verified']['level'], 'NO')
        self.assertEqual([b['id'] for b in recs.values() if cr.usable(b)], ['20261201T000000Z'])

    def test_an_older_backup_without_sha_sums_is_readable_but_labelled(self):
        self.backup('20261201T000000Z', 10, datetime.now(timezone.utc), sha=False)
        rec = cr.base_backups(self.conf, SEG, check=True)[0]
        self.assertEqual(rec['verified']['level'], 'READABLE')
        self.assertIn('older backup', rec['verified']['why'])

    def test_unfinished_and_failed_folders_are_never_usable(self):
        for name in ('20261209T000000Z.incoming', '20261210T000000Z.failed'):
            self.backup(name, 30, datetime.now(timezone.utc))
        self.assertEqual([(b['status'], cr.usable(b)) for b in cr.base_backups(self.conf, SEG, check=True)], [('INCOMPLETE', False), ('FAILED', False)])

    def test_a_manifest_that_does_not_match_its_own_checksum_is_refused(self):
        folder = self.backup('20261201T000000Z', 10, datetime.now(timezone.utc))
        m = folder / 'backup_manifest'
        m.write_text(m.read_text().replace('1234', '9999', 1))
        self.assertEqual(cr.verify_base(folder)['level'], 'NO')


class ExpiryPlan(Base):
    def setUp(self):
        super().setUp()
        self.now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        for n in range(1, 41):
            self.put(n)

    def test_one_verified_backup_blocks_everything(self):
        self.backup('A', 5, self.now - timedelta(days=10))
        p, _ = self.plan(self.now)
        self.assertEqual(p['expire']['files'], 0)
        self.assertTrue(any('at least 2' in b for b in p['blocked']))

    def test_expiry_starts_before_the_backup_that_covers_the_window_and_touches_nothing(self):
        self.backup('A', 5, self.now - timedelta(days=20))
        self.backup('B', 12, self.now - timedelta(days=9))    # the newest backup older than the 7-day edge: it must stay
        self.backup('C', 30, self.now - timedelta(days=2))
        before = sorted(p.name for p in self.wal.iterdir())
        p, _ = self.plan(self.now)
        self.assertEqual(p['blocked'], [])
        self.assertEqual(p['mode'], 'REPORT_ONLY')
        self.assertEqual(p['keep']['backups'], ['B', 'C'])
        self.assertEqual((p['expire']['files'], p['expire']['first'], p['expire']['last']), (11, seg(1), seg(11)))
        self.assertEqual(p['expire']['backups'], ['A'])
        self.assertTrue(p['window_covered'])
        self.assertEqual(sorted(x.name for x in self.wal.iterdir()), before, 'the plan removes nothing')
        self.assertTrue(all((self.root / 'base' / b).is_dir() for b in 'ABC'))

    def test_two_recent_backups_keep_the_older_one_even_though_the_window_is_not_covered(self):
        self.backup('A', 5, self.now - timedelta(days=3))
        self.backup('B', 30, self.now - timedelta(days=1))
        p, _ = self.plan(self.now)
        self.assertEqual(p['keep']['backups'], ['A', 'B'])
        self.assertFalse(p['window_covered'])
        self.assertEqual(p['expire']['files'], 4)

    def test_a_failed_newest_backup_is_not_counted(self):
        self.backup('A', 5, self.now - timedelta(days=9))
        self.backup('B', 30, self.now - timedelta(days=1), tamper=True)
        p, _ = self.plan(self.now)
        self.assertEqual(p['usable_backups'], 1)
        self.assertEqual(p['expire']['files'], 0)

    def test_a_gap_after_the_oldest_kept_backup_blocks_and_is_named(self):
        self.backup('A', 5, self.now - timedelta(days=9))
        self.backup('B', 30, self.now - timedelta(days=1))
        (self.wal / (seg(17) + '.gz')).unlink()
        p, _ = self.plan(self.now)
        self.assertEqual(p['expire']['files'], 0)
        self.assertTrue(any(seg(17) in b for b in p['blocked']))
        self.assertFalse(p['keep']['chain_complete'])
        self.assertEqual(p['restorable_from'], (self.now - timedelta(days=1)).isoformat(), 'only the backup after the gap is restorable')

    def test_damaged_conflicting_unknown_or_unchecked_files_block(self):
        self.backup('A', 5, self.now - timedelta(days=9))
        self.backup('B', 30, self.now - timedelta(days=1))
        (self.wal / (seg(20) + '.gz')).write_bytes(b'broken')
        (self.wal / seg(21)).write_bytes(b'z' * SEG)
        (self.wal / 'stray.file').write_text('?')
        p, inv = self.plan(self.now)
        self.assertEqual((inv['damaged_count'], inv['conflicts_count'], inv['other_count']), (1, 1, 1))
        self.assertEqual(p['expire']['files'], 0)
        self.assertEqual(len([b for b in p['blocked'] if 'damaged' in b or 'disagree' in b or 'not recognised' in b]), 3)
        fresh = cr.plan(cr.inventory({**self.conf, 'VERIFY_PER_RUN': '0'} | {'BACKUP_DIR': str(self.root)}, budget=0) | {}, cr.base_backups(self.conf, SEG), self.conf, now=self.now)
        self.assertEqual(fresh['expire']['files'], 0)

    def test_files_not_yet_read_to_their_end_block_until_checked(self):
        self.backup('A', 5, self.now - timedelta(days=9))
        self.backup('B', 30, self.now - timedelta(days=1))
        shutil.rmtree(self.root / 'recovery', ignore_errors=True)
        inv = cr.inventory(self.conf, budget=10)
        self.assertEqual(inv['unchecked'], 30)
        p = cr.plan(inv, cr.base_backups(self.conf, SEG, check=True), self.conf, now=self.now)
        self.assertTrue(any('not been read' in b for b in p['blocked']))
        self.assertEqual(cr.inventory(self.conf, budget=100)['unchecked'], 0, 'earlier results are remembered')

    def test_pinned_files_and_backups_are_never_candidates(self):
        self.backup('A', 5, self.now - timedelta(days=20))
        self.backup('B', 12, self.now - timedelta(days=9))
        self.backup('C', 30, self.now - timedelta(days=2))
        inv = cr.inventory(self.conf)
        p = cr.plan(inv, cr.base_backups(self.conf, SEG, check=True), self.conf, now=self.now, pins={seg(3), 'A'})
        self.assertEqual((p['expire']['files'], p['expire']['backups']), (10, []))

    def test_a_backup_of_another_cluster_or_a_later_timeline_without_history_blocks(self):
        self.backup('A', 5, self.now - timedelta(days=9), system_id='999')
        self.backup('B', 30, self.now - timedelta(days=1))
        self.put(41, tl=2)
        p, _ = self.plan(self.now)
        self.assertTrue(any('another PostgreSQL cluster' in b for b in p['blocked']))
        self.assertTrue(any('timeline 2 has no history file' in b for b in p['blocked']))


class StatusAndAlerts(Base):
    def status(self, **over):
        st = {'database_reachable': True, 'archiver': {'mode': 'on', 'failing': False}, 'backups': [], 'plan': {}, 'drill': {},
              'volumes': [{'holds': ['backups', 'database'], 'used_pct': 50.0, 'free_bytes': 90 << 30, 'inodes_used_pct': 3.0}]}
        return {**st, **over}

    def keys(self, st):
        return [(p['key'], p['level']) for p in cr.problems(st, self.conf)]

    def test_disk_levels_use_bytes_inodes_and_a_minimum_of_free_space(self):
        vol = lambda **k: [{'holds': ['backups'], 'used_pct': 50.0, 'free_bytes': 90 << 30, 'inodes_used_pct': 3.0} | k]   # noqa: E731
        self.assertNotIn(('disk:backups', 'WARNING'), self.keys(self.status(volumes=vol(used_pct=79.9))))
        self.assertIn(('disk:backups', 'WARNING'), self.keys(self.status(volumes=vol(used_pct=80.0))))
        self.assertIn(('disk:backups', 'CRITICAL'), self.keys(self.status(volumes=vol(used_pct=90.0))))
        self.assertIn(('disk:backups', 'CRITICAL'), self.keys(self.status(volumes=vol(inodes_used_pct=95.0))))
        self.assertIn(('disk:backups', 'CRITICAL'), self.keys(self.status(volumes=vol(free_bytes=3 << 30))))

    def test_database_down_and_a_failing_archiver_are_critical(self):
        self.assertIn(('database', 'CRITICAL'), self.keys(self.status(database_reachable=False)))
        st = self.status(archiver={'mode': 'on', 'failing': True, 'last_failed_file': seg(7), 'waiting_files': 400})
        self.assertIn(('archiver', 'CRITICAL'), self.keys(st))

    def test_recovery_is_not_called_healthy_without_a_verified_backup_an_unbroken_chain_and_a_drill(self):
        self.assertIn(('base', 'CRITICAL'), self.keys(self.status()))
        ok = {'id': 'A', 'status': 'COMPLETE', 'start_segment': seg(5), 'finished_at': datetime.now(timezone.utc).isoformat(), 'verified': {'level': 'FILES'}}
        gap = self.status(backups=[ok], plan={'keep': {'chain_complete': False}, 'blocked': ['2 segment(s) are missing']})
        self.assertIn(('chain', 'CRITICAL'), self.keys(gap))
        fine = self.status(backups=[ok], plan={'keep': {'chain_complete': True}, 'window_covered': True},
                           drill={'last_good': {'at': datetime.now(timezone.utc).isoformat()}})
        self.assertEqual(self.keys(fine), [])
        self.assertIn(('drill', 'WARNING'), self.keys({**fine, 'drill': {}}))
        self.assertIn(('window', 'WARNING'), self.keys({**fine, 'plan': {'keep': {'chain_complete': True}, 'window_covered': False}}))

    def test_archiving_off_asks_for_no_base_backup_or_drill(self):
        self.assertEqual(self.keys(self.status(archiver={'mode': 'off'})), [])

    def test_the_outside_check_is_pinged_on_change_and_carries_no_address_in_the_status(self):
        calls = []

        class Reply:
            def close(self):
                pass

        def fake(req, timeout=0):
            calls.append((req.full_url, req.data))
            return Reply()
        conf = {**self.conf, 'HOST_CHECK_URL': 'https://checks.example/ping/abc'}
        state: dict = {}
        crit = [{'key': 'database', 'level': 'CRITICAL', 'text': 'PostgreSQL does not answer'}]
        with mock.patch.object(cr.urllib.request, 'urlopen', fake):
            first = cr.ping_outside(conf, [], state)
            cr.ping_outside(conf, [], state)                       # nothing changed, pinged moments ago: silent
            failing = cr.ping_outside(conf, crit, state)
            cr.ping_outside(conf, crit, state)                     # the same failure is not repeated at once
            cr.ping_outside(conf, [], state)                       # recovered: told at once
        self.assertEqual([c[0] for c in calls], ['https://checks.example/ping/abc', 'https://checks.example/ping/abc/fail', 'https://checks.example/ping/abc'])
        self.assertIn(b'PostgreSQL does not answer', calls[1][1])
        self.assertNotIn('checks.example', json.dumps([first, failing]))
        self.assertEqual(cr.ping_outside(self.conf, crit, {}), {'configured': False})

    def test_status_file_is_written_for_the_application_when_the_database_is_down(self):
        self.put(1)
        with mock.patch.object(cr, 'psql', return_value=None):
            st = cr.build_status(self.conf, full=True)
        on_disk = json.loads((self.root / 'recovery' / 'status.json').read_text())
        self.assertFalse(on_disk['database_reachable'])
        self.assertEqual(on_disk['archive']['files'], 1)
        self.assertIn('PostgreSQL does not answer', [p['text'] for p in st['problems']])
        self.assertEqual(oct((self.root / 'recovery' / 'status.json').stat().st_mode & 0o777), '0o644')

    def test_one_maintenance_job_at_a_time(self):
        with cr.Lock(self.conf):
            with self.assertRaisesRegex(cr.Refused, 'already running'):
                with cr.Lock(self.conf):
                    pass


    def test_the_daily_job_takes_no_base_backup_until_the_owner_allows_it(self):
        taken = []
        with mock.patch.object(cr, 'psql', lambda conf, q, **kw: 'on' if 'archive_mode' in q else None), \
                mock.patch.object(cr, 'take_base', lambda conf: taken.append(1)), mock.patch.object(cr, 'archiver', lambda conf: None):
            st = cr.maintain(self.conf)
            self.assertEqual(taken, [])
            self.assertIn('base-deferred', [p['key'] for p in st['problems']])
            self.assertIn('recovery-setup.sh base', st['base_backup_note'])
            cr.maintain({**self.conf, 'AUTO_BASE': 'on'})
            self.assertEqual(taken, [1])


class SetupScript(unittest.TestCase):
    """scripts/recovery-setup.sh is run by the owner with sudo; these hold what it may never contain."""
    text = (ROOT / 'scripts' / 'recovery-setup.sh').read_text()
    code = '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('#'))

    def test_it_is_valid_shell(self):
        self.assertEqual(subprocess.run(['bash', '-n', str(ROOT / 'scripts' / 'recovery-setup.sh')], capture_output=True).returncode, 0)

    def test_it_never_restarts_postgresql_or_removes_archive_or_backup_files(self):
        for word in ('restart', 'pg_ctl', 'pg_ctlcluster', 'pg_resetwal', 'pg_archivecleanup', 'find ', ' -delete', 'DROP ', 'TRUNCATE'):
            self.assertNotIn(word, self.code, word)
        removes = [line.strip() for line in self.code.splitlines() if re.search(r'\brm\b', line)]
        self.assertTrue(all('"$T' in line for line in removes), removes)   # only its own temporary reader folder and file

    def test_the_archive_step_is_the_installed_tool_and_the_old_step_is_saved_first(self):
        self.assertIn('NEW="python3 -I $TOOL archive %p %f --dir $WAL --cluster-dir ."', self.code)
        self.assertLess(self.code.index('>"$PREVIOUS"'), self.code.index('ALTER SYSTEM SET archive_command'))
        self.assertIn('pg_reload_conf()', self.code)

    def test_every_step_named_in_the_header_exists(self):
        for step in ('install', 'check-reader', 'switch-archive', 'rollback-archive', 'base', 'base-schedule', 'drill', 'status', 'outside-check'):
            self.assertIn(f'\n{step})', self.code, step)


def _pg_bin() -> Path | None:
    for d in sorted(Path('/usr/lib/postgresql').glob('*/bin'), reverse=True) if Path('/usr/lib/postgresql').is_dir() else []:
        if (d / 'initdb').exists() and (d / 'pg_basebackup').exists():
            return d
    return None


@unittest.skipIf(_pg_bin() is None or os.geteuid() == 0, 'needs PostgreSQL server programs and a non-root user')
class RealCluster(unittest.TestCase):
    """Archive → base backup → more changes → restore to a chosen time, on a throwaway cluster."""
    @classmethod
    def setUpClass(cls):
        cls.bin = _pg_bin()
        cls.tmp = Path(tempfile.mkdtemp(prefix='corei-recovery-pg-'))
        cls.data, cls.root = cls.tmp / 'data', cls.tmp / 'backups'
        (cls.root / 'wal').mkdir(parents=True)
        (cls.root / 'base').mkdir()
        tool = ROOT / 'scripts' / 'corei_recovery.py'
        subprocess.run([str(cls.bin / 'initdb'), '-D', str(cls.data), '-A', 'trust', '--wal-segsize=1'], check=True, capture_output=True)
        cls.port = str(20000 + os.getpid() % 20000)
        with open(cls.data / 'postgresql.conf', 'a') as f:
            f.write(f"\nport = {cls.port}\nlisten_addresses = ''\nunix_socket_directories = '{cls.tmp}'\nwal_level = replica\narchive_mode = on\n"
                    f"archive_command = '{sys.executable} {tool} archive %p %f --dir {cls.root / 'wal'} --cluster-dir .'\nmax_wal_senders = 3\nfsync = off\n")
        (cls.root / 'wal' / cr.MARKER).write_text(json.dumps({'seg_size': SEG}))
        subprocess.run([str(cls.bin / 'pg_ctl'), '-D', str(cls.data), '-l', str(cls.tmp / 'log'), '-w', 'start'], check=True, capture_output=True)
        cls.conf = {**cr.DEFAULTS, 'BACKUP_DIR': str(cls.root), 'PORT': cls.port, 'PG_BIN': str(cls.bin), 'DBNAME': 'corei_os_mini', 'MIN_FREE_GB': '0',
                    'DRILL_WAIT_SECONDS': '60', 'DRILL_START_SECONDS': '60'}
        os.environ['PGHOST'] = str(cls.tmp)
        cls.sql('create database corei_os_mini')
        cls.sql('create table oms_orders(id int, at timestamptz default clock_timestamp())', 'corei_os_mini')

    @classmethod
    def tearDownClass(cls):
        subprocess.run([str(cls.bin / 'pg_ctl'), '-D', str(cls.data), '-m', 'immediate', 'stop'], capture_output=True)
        os.environ.pop('PGHOST', None)
        shutil.rmtree(cls.tmp, True)

    @classmethod
    def sql(cls, text: str, db: str = 'postgres') -> str:
        out = cr.psql(cls.conf, text, db=db)
        assert out is not None, text
        return out

    def wait_archived(self):
        self.sql('select pg_switch_wal()')
        for _ in range(100):
            if self.sql("select coalesce(last_archived_wal,'') >= pg_walfile_name(pg_current_wal_lsn()) or (select count(*) from pg_stat_archiver where failed_count > 0) > 0 "
                        "from pg_stat_archiver") == 't':
                return
            self.sql('select pg_switch_wal()')
            time.sleep(0.2)

    def test_archive_base_backup_and_restore_to_a_chosen_time(self):
        self.sql('insert into oms_orders values (1)', 'corei_os_mini')
        rec = cr.take_base(self.conf)
        self.assertEqual((rec['status'], rec['verified']['level']), ('COMPLETE', 'FILES'), 'a real manifest and its SHA-256 sums are verified')
        self.assertTrue((self.root / 'base' / rec['id'] / 'corei-backup.json').exists())
        self.sql('insert into oms_orders values (2)', 'corei_os_mini')
        self.sql('select pg_switch_wal()')
        before = self.sql('select count(*) from oms_orders', 'corei_os_mini')
        time.sleep(1.2)
        target = datetime.now(timezone.utc)
        time.sleep(1.2)
        self.sql('insert into oms_orders values (3)', 'corei_os_mini')
        self.sql('insert into oms_orders values (4)', 'corei_os_mini')
        self.wait_archived()
        self.assertEqual(self.sql('select failed_count from pg_stat_archiver'), '0')
        names = [p.name for p in (self.root / 'wal').iterdir()]
        self.assertTrue(all(n.endswith('.gz') or n == cr.MARKER for n in names), names)
        self.assertEqual(json.loads((self.root / 'wal' / cr.MARKER).read_text()).get('system_id'), rec['system_id'], 'the archive now knows its cluster')

        good = cr.drill(self.conf, target)
        self.assertTrue(good['ok'], good)
        self.assertEqual(good['checks']['orders'], before, 'rows written before the chosen time are there, rows after it are not')
        self.assertFalse(list((self.root / 'drill').glob('corei-drill-*')), 'the scratch cluster is removed')
        self.assertEqual(self.sql('select count(*) from oms_orders', 'corei_os_mini'), str(int(before) + 2), 'the live cluster is untouched')

        late = cr.drill(self.conf, datetime.now(timezone.utc) + timedelta(hours=1))
        self.assertFalse(late['ok'])
        self.assertIn('before', late.get('error', ''), late)
        self.assertLess(late['seconds'], 40, 'a restore that cannot reach its time fails promptly')

        st = cr.build_status(self.conf, full=True)
        self.assertEqual(st['drill']['last_good']['target'], target.isoformat())
        self.assertFalse(st['drill']['latest']['ok'], 'the latest attempt and the last good one are kept apart')
        self.assertTrue(st['plan']['keep']['chain_complete'])
        self.assertEqual(st['plan']['mode'], 'REPORT_ONLY')

    def test_a_damaged_archive_file_makes_the_drill_fail(self):
        rec = cr.take_base(self.conf)
        self.sql('insert into oms_orders values (9)', 'corei_os_mini')
        self.wait_archived()
        time.sleep(1.1)
        target = datetime.now(timezone.utc)
        time.sleep(1.1)
        self.sql('insert into oms_orders values (10)', 'corei_os_mini')
        self.wait_archived()
        after = sorted(p for p in (self.root / 'wal').glob('0*.gz') if cr.classify(p.name)[0] == 'SEGMENT' and cr.classify(p.name)[1] > rec['stop_segment'])
        self.assertTrue(after)
        saved = after[0].read_bytes()
        after[0].write_bytes(saved[:len(saved) // 2])
        try:
            bad = cr.drill(self.conf, target)
        finally:
            after[0].write_bytes(saved)
        self.assertFalse(bad['ok'], bad)


if __name__ == '__main__':
    unittest.main()
