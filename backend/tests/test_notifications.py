"""Notifications to people, codes for recovery and step-up, and the platform sign-in floor (1.43.0, DEC-204).

Proves: an alert raised with no organisation (a background job) goes only to the account's organisation — its channels
and its people — never to another organisation's (the leak found on 16 Dec 2026); a person connects Telegram with a
one-time link matched by the bot; their choices decide Telegram and e-mail, Security cannot be turned off, the inbox has
everything; a step-up without an authenticator needs a code sent to Telegram or e-mail; a lost authenticator is proved
with codes and reset at once by the developer (not by the person themselves); with the real floor, an organisation cannot
switch two-factor off and a developer login must set it up."""
from __future__ import annotations

import importlib
import importlib.util
import re
from unittest.mock import patch

tl = importlib.import_module('test_platform_lockdown') if importlib.util.find_spec('test_platform_lockdown') else importlib.import_module('tests.test_platform_lockdown')
from corei_os_mini import alerts, authcodes, config_store as store, notify  # noqa: E402

REAL_POLICY = authcodes.policy   # saved before the shared test fixture makes the floor neutral
from corei_os_mini.api import app  # noqa: E402
from corei_os_mini.operator_auth import require_reauth  # noqa: E402

A = tl.A
N = '/api/notifications'
HOME = '00000000-0000-0000-0000-000000000001'


class Notifications(tl.PlatformLockdown):
    test_customer_owner_is_refused_every_installation_wide_action = None
    test_customer_data_is_their_own_and_the_order_switch_is_theirs = None
    test_login_rename_by_platform_and_owner = None

    def soma(self):
        tid = self.individual()
        owner, _ = self.login('somashekarns')
        with self.raw() as db:
            uid = db.execute("SELECT id FROM cfg_users WHERE username='somashekarns'").fetchone()['id']
        return tid, owner, str(uid)

    def bot(self):
        self.ok(self.alice.put(f'{N}/platform/providers/TELEGRAM', json={'settings': {'username': 'CoreiTestBot'}, 'secret': '123:abc'}))

    def test_alerts_stay_in_their_organisation_and_reach_its_people(self):
        tid, owner, uid = self.soma()
        prov = self.ok(self.alice.post('/api/config/providers', json={'code': 'VTM', 'name': 'VT Markets', 'kind': 'BROKER'}), 201)
        acc = self.account_in(owner, 'SOMA_1', prov['id'])
        with self.raw() as db:   # an organisation channel in each organisation
            for t, name in ((HOME, 'home desk'), (tid, 'soma desk')):
                db.execute("INSERT INTO cfg_alert_channels(id, kind, name, target, events, tenant_id) VALUES (gen_random_uuid(),'EMAIL',%s,'x@example.com',"
                           "ARRAY['MARKET_DATA'],%s)", (name, t))
            db.execute("INSERT INTO ntf_contacts(user_id, kind, address, label) VALUES (%s,'TELEGRAM','555','@soma')", (uid,))
        with store.transaction() as db:   # a background job: no organisation in the session
            alerts.enqueue(db, 'MARKET_DATA', 'WARNING', 'Feed stopped', 'SOMA_1 has no prices', {'account_id': acc['id']})
        with self.raw() as db:
            outbox = db.execute('SELECT c.name, o.tenant_id FROM cfg_alert_outbox o JOIN cfg_alert_channels c ON c.id=o.channel_id').fetchall()
            self.assertEqual([r['name'] for r in outbox], ['soma desk'], 'only the account\'s organisation\'s channel')
            rows = db.execute('SELECT u.username, d.channel FROM ntf_deliveries d JOIN cfg_users u ON u.id=d.user_id ORDER BY 1, 2').fetchall()
        got = {(r['username'], r['channel']) for r in rows}
        self.assertIn(('somashekarns', 'TELEGRAM'), got)
        self.assertIn(('somashekarns', 'IN_APP'), got)
        self.assertFalse([r for r in rows if r['username'] != 'somashekarns'], "no other organisation's people")
        inbox = self.ok(owner.get(f'{N}/inbox'))
        self.assertEqual(inbox['unread'], 1)
        self.ok(owner.post(f'{N}/inbox/read', json={}))
        self.assertEqual(self.ok(owner.get(f'{N}/inbox'))['unread'], 0)
        # choices: Market data off on Telegram → only the inbox; Security cannot be turned off
        p = self.ok(owner.put(f'{N}/me/prefs', json={'categories': {'MARKET_DATA': {'TELEGRAM': False}, 'SECURITY': {'TELEGRAM': False}}}))
        self.assertFalse(p['categories']['MARKET_DATA']['TELEGRAM'])
        self.assertTrue(p['categories']['SECURITY']['TELEGRAM'], 'Security is mandatory')
        with store.transaction() as db:
            alerts.enqueue(db, 'MARKET_DATA', 'WARNING', 'Feed stopped again', '…', {'account_id': acc['id']})
        with self.raw() as db:
            n = db.execute("SELECT count(*) AS n FROM ntf_deliveries WHERE title='Feed stopped again' AND channel='TELEGRAM'").fetchone()['n']
        self.assertEqual(n, 0)

    def test_telegram_connect_by_link_and_delivery(self):
        tid, owner, uid = self.soma()
        self.ok(owner.post(f'{N}/me/telegram/link'), 409)   # no platform bot yet
        self.bot()
        link = self.ok(owner.post(f'{N}/me/telegram/link'))
        self.assertTrue(link['url'].startswith('https://t.me/CoreiTestBot?start='))
        code = link['url'].split('start=')[1]
        sent, committed = [], []

        def fake(token, method, payload, timeout=15):
            if method == 'getUpdates':
                return {'result': [{'update_id': 7, 'message': {'text': f'/start {code}', 'chat': {'id': 4242, 'type': 'private'},
                                                                  'from': {'username': 'soma'}}}]}
            sent.append((method, payload))
            with store.transaction('read') as db:   # 1.43.3: each message commits before the next is sent
                committed.append(db.execute("SELECT count(*) AS n FROM ntf_deliveries WHERE channel='TELEGRAM' AND status='SENT'").fetchone()['n'])
            return {'ok': True}
        with patch.object(notify, '_telegram', fake):
            self.assertEqual(notify.poll_telegram(), 1)
            me = self.ok(owner.get(f'{N}/me'))
            self.assertIn('@soma', [c['label'] for c in me['contacts'] if c['kind'] == 'TELEGRAM'])
            self.ok(owner.post(f'{N}/me/test'))
            self.ok(owner.post(f'{N}/me/test'))
            notify.send_pending()
        self.assertEqual(committed[-2:], [committed[-2], committed[-2] + 1], 'the first message was committed before the second was sent')
        texts = [p['text'] for m, p in sent if m == 'sendMessage']
        self.assertTrue(any('Test notification' in t for t in texts), texts)
        self.assertTrue(all(p['chat_id'] == '4242' for m, p in sent if m == 'sendMessage'))
        self.assertEqual(notify.poll_telegram.__name__, 'poll_telegram')
        # the developer sees the delivery log; a customer cannot
        self.assertTrue(self.ok(self.alice.get(f'{N}/platform/log'))['items'])
        self.ok(owner.get(f'{N}/platform/log'), 403)
        self.ok(owner.put(f'{N}/platform/providers/TELEGRAM', json={'settings': {'username': 'evil'}}), 403)

    def test_platform_test_send_shows_its_reason(self):
        """1.43.2: a failed test answers 422 with the reason (a 502 is replaced by Cloudflare's own page)."""
        self.ok(self.alice.post(f'{N}/platform/test', json={'kind': 'EMAIL', 'to': 'not-an-address'}), 422)
        def refuse(*_a, **_k):
            raise RuntimeError('(535, Authentication Failed)')
        with patch.object(notify, 'send_email', refuse):
            r = self.alice.post(f'{N}/platform/test', json={'kind': 'EMAIL', 'to': 'ops@example.com'})
        self.assertEqual(r.status_code, 422)
        self.assertIn('535', r.json()['detail'])
        sent = []
        with patch.object(notify, 'send_email', lambda to, *_: sent.append(to)):
            self.assertTrue(self.ok(self.alice.post(f'{N}/platform/test', json={'kind': 'EMAIL', 'to': 'ops@example.com'}))['sent'])
        self.assertEqual(sent, ['ops@example.com'])
        with patch.object(notify, 'send_telegram', lambda *_a, **_k: None):
            self.assertTrue(self.ok(self.alice.post(f'{N}/platform/test', json={'kind': 'TELEGRAM', 'to': '12345'}))['sent'])
        _tid, owner, _uid = self.soma()   # a customer's owner never reaches the platform test
        self.ok(owner.post(f'{N}/platform/test', json={'kind': 'EMAIL', 'to': 'ops@example.com'}), 403)

    def test_step_up_code_and_recovery(self):
        tid, owner, uid = self.soma()
        self.bot()
        with self.raw() as db:
            db.execute("INSERT INTO ntf_contacts(user_id, kind, address, label) VALUES (%s,'TELEGRAM','777','@soma')", (uid,))
        codes = []

        def capture(chat_id, text, token=None):
            m = re.search(r'\b(\d{6})\b', text)
            if m:
                codes.append(m.group(1))
        app.dependency_overrides.pop(require_reauth, None)   # the real step-up endpoint is tested here
        with patch.object(notify, 'send_telegram', capture):
            r = owner.post('/api/operator/reauth', json={'password': tl.tmd.PASSWORD})
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.json()['detail']['code'], 'STEP_UP_CODE_REQUIRED')
            self.ok(owner.post('/api/operator/reauth/code'))
            self.assertEqual(owner.post('/api/operator/reauth', json={'password': tl.tmd.PASSWORD, 'code': '000000'}).status_code, 401)
            self.ok(owner.post('/api/operator/reauth', json={'password': tl.tmd.PASSWORD, 'code': codes[-1]}))
            # recovery: pretend the authenticator was set up, then lost
            with self.raw() as db:
                db.execute("UPDATE cfg_users SET mfa_enabled_at=now(), mfa_secret='\\x00'::bytea WHERE id=%s", (uid,))
            anon = self.client()
            self.ok(anon.post('/api/operator/recovery/start', json={'username': 'somashekarns', 'password': 'wrong-password'}))
            n_before = len(codes)
            out = self.ok(anon.post('/api/operator/recovery/start', json={'username': 'somashekarns', 'password': tl.tmd.PASSWORD}))
            self.assertEqual(len(codes), n_before + 1, out)
            self.assertEqual(anon.post('/api/operator/recovery/submit', json={'username': 'somashekarns', 'password': tl.tmd.PASSWORD,
                                                                              'codes': {'TELEGRAM': '111111'}}).status_code, 401)
            self.ok(anon.post('/api/operator/recovery/submit', json={'username': 'somashekarns', 'password': tl.tmd.PASSWORD, 'codes': {'TELEGRAM': codes[-1]}}))
        reqs = self.ok(owner.get(f'{N}/recovery'))['items']
        self.assertEqual(reqs[0]['status'], 'PENDING')
        self.ok(owner.post(f'{N}/recovery/{reqs[0]["id"]}', json={'approve': True, 'reason': 'my own'}), 409)   # never one's own
        self.ok(self.alice.post(f'{N}/recovery/{reqs[0]["id"]}', json={'approve': True, 'reason': 'proved by codes on Telegram'}))
        with self.raw() as db:
            self.assertIsNone(db.execute('SELECT mfa_enabled_at FROM cfg_users WHERE id=%s', (uid,)).fetchone()['mfa_enabled_at'])


class SignInFloor(tl.PlatformLockdown):
    test_customer_owner_is_refused_every_installation_wide_action = None
    test_customer_data_is_their_own_and_the_order_switch_is_theirs = None
    test_login_rename_by_platform_and_owner = None
    test_individual_isolation_and_platform_access = None

    def test_floor_and_developer_logins(self):
        tid = self.individual()
        from corei_os_mini.access import security
        with patch.object(authcodes, 'policy', REAL_POLICY):   # the real floor as a new database has it: ALL, developer logins always
            security._FLOOR['mode'] = None
            with self.raw() as db:
                db.execute("UPDATE cfg_users SET platform_roles=ARRAY['PLATFORM_OWNER'] WHERE username='alice'")
            alice, r = self.login('alice')
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()['mfa_setup_required'], 'a developer login must set up the authenticator')
            self.assertEqual(alice.get('/api/config/overview').status_code, 403)
            owner, r = self.login('somashekarns')
            self.assertTrue(r.json()['mfa_setup_required'], 'the floor ALL: everyone sets up the authenticator')
            # an organisation cannot set a weaker rule than the floor (checked before the set-up wall: validate directly)
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as e:
                security.validate({'mfa_mode': 'OFF'})
            self.assertIn('at least ALL', e.exception.detail)
            self.assertEqual(security.policy({'settings': {'mfa_mode': 'OFF'}})['mfa_mode'], 'ALL')
        security._FLOOR['mode'] = None
        self.assertIsNotNone(tid)
