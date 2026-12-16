"""Option-chain ownership and sources (1.42.0, DEC-203).

The audit of 16 Dec 2026 found an individual customer seeing the developer's option chain: stored chain reads had no
organisation, so "stored reads only" returned anyone's newest read, with its history, term structure and levels. A customer
could also upload the NSE participant file and import chain history that every organisation used, and could not see the
shared exchange rules (lot size), so the F&O order check had no lot. This test proves each of those is fixed, that the
source list shows only the organisation's own chain-capable accounts, and that freshness says LIVE / CLOSED / STALE."""
from __future__ import annotations

import importlib
import importlib.util
from datetime import date, datetime, timedelta, timezone

tl = importlib.import_module('test_platform_lockdown') if importlib.util.find_spec('test_platform_lockdown') else importlib.import_module('tests.test_platform_lockdown')
from corei_os_mini import config_store as store  # noqa: E402
from corei_os_mini.fno import chain  # noqa: E402

A = tl.A
IST = timezone(timedelta(hours=5, minutes=30))
def _rows():
    side = lambda ltp, oi: {'ltp': ltp, 'bid': str(float(ltp) - 0.5), 'ask': str(float(ltp) + 0.5), 'oi': oi, 'volume': 100, 'broker': {'iv': None}}  # noqa: E731
    return [{'strike': 24800, 'ce': side('120', 150000), 'pe': side('70', 180000)}, {'strike': 24900, 'ce': side('72', 210000), 'pe': side('118', 120000)}]


class OcOwnership(tl.PlatformLockdown):
    test_customer_owner_is_refused_every_installation_wide_action = None
    test_customer_data_is_their_own_and_the_order_switch_is_theirs = None
    test_login_rename_by_platform_and_owner = None

    def developer_read(self, expiry: date) -> None:
        """A chain read made by the platform (home organisation), as the scheduler stores it."""
        with store.transaction() as db:
            db.execute("SELECT set_config('corei.tenant_id', '00000000-0000-0000-0000-000000000001', true)")
            rows = _rows()
            chain.store_snapshot(db, 'alice', 'NIFTY', expiry, datetime.now(timezone.utc), 'UPSTOX', None, 24850.0, rows,
                                 chain.enrich(rows, 24850.0, expiry, datetime.now(timezone.utc)))

    def test_a_customer_never_sees_another_organisations_chain(self):
        self.individual()
        self.rls = True   # as in production: the application role is not a superuser, so row security applies
        expiry = date.today() + timedelta(days=9)
        self.developer_read(expiry)
        q = {'underlying': 'NIFTY', 'expiry': expiry.isoformat(), 'max_age': 3600}
        dev = self.ok(self.alice.get('/api/oc/chain', params=q))
        self.assertEqual(dev['spot'], 24850.0)
        self.assertIn(dev['freshness']['state'], ('LIVE', 'CLOSED', 'STALE'), 'every answer says how current it is')
        owner, _ = self.login('somashekarns')
        r = owner.get('/api/oc/chain', params=q)
        self.assertEqual(r.status_code, 409, f'the developer\'s read must not come back to a customer: {r.text[:200]}')
        self.assertIn('of yours', r.json()['detail'])
        for path, params in (('/api/oc/history', {'underlying': 'NIFTY'}), ('/api/oc/term', {'underlying': 'NIFTY'})):
            self.assertEqual(self.ok(owner.get(path, params=params))['items'], [], f'{path} is the organisation\'s own')
        lv = self.ok(owner.get('/api/oc/levels', params={'symbol': 'NIFTY'}))
        self.assertIsNone(lv.get('taken_at'), 'no levels from another organisation\'s read')
        self.assertIsNone(lv.get('levels'))
        # Auto with no source of theirs says so (it never falls back to someone else's data)
        r = owner.get('/api/oc/chain', params=q | {'auto': 'true'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('no broker account of this organisation', r.json()['detail'])
        self.assertEqual(self.ok(owner.get('/api/oc/sources'))['items'], [])
        # a customer's own imported history is theirs, and the developer does not see it
        csv = 'taken_at,underlying,expiry,strike,kind,ltp,oi,spot\n' + '\n'.join(
            f'2026-12-01T10:00:00+05:30,NIFTY,{expiry},{k},{t},{p},1000,24700' for k, t, p in ((24800, 'CE', 100), (24800, 'PE', 90), (24900, 'CE', 60), (24900, 'PE', 140)))
        self.ok(owner.post('/api/oc/history/import', json={'csv': csv, 'source': 'my vendor', 'shadow': False}))
        mine = self.ok(owner.get('/api/oc/history', params={'underlying': 'NIFTY'}))['items']
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]['source'], 'IMPORT:my vendor')
        dev_hist = self.ok(self.alice.get('/api/oc/history', params={'underlying': 'NIFTY'}))['items']
        self.assertTrue(all(h['source'] != 'IMPORT:my vendor' for h in dev_hist), "a customer's import never reaches another organisation")

    def test_shared_rules_participants_and_setup_path(self):
        self.individual()
        self.rls = True
        owner, _ = self.login('somashekarns')
        rules = self.ok(owner.get('/api/oc/rules'))['items']
        self.assertTrue(rules, 'the shared exchange rules are visible to every organisation')
        self.assertTrue(all(r['shared'] for r in rules))
        chk = self.ok(owner.post('/api/oc/order-check', json={'underlying': 'NIFTY', 'expiry': (date.today() + timedelta(days=9)).isoformat(),
                                                              'option_type': 'CE', 'strike': '24900', 'side': 'BUY', 'lots': 1}))
        self.assertIsNotNone(chk['lot_size'], 'the F&O order check has a lot size for a customer')
        r = owner.post('/api/oc/participants', json={'text': 'x' * 40})
        self.assertEqual(r.status_code, 403, 'the NSE participant file sets every organisation\'s gamma sign: platform only')
        ov = self.ok(owner.get('/api/config/overview'))
        sections = [s['section'] for s in ov['setup']['steps']]
        self.assertNotIn('providers', sections, 'the provider catalogue is not a customer step')
        self.assertNotIn('users', sections)

    def test_freshness(self):
        with store.transaction('read') as db:
            # a weekday 11:00 IST that is not a holiday: find the next one from a fixed Monday
            day = date(2026, 12, 14)
            now = datetime(day.year, day.month, day.day, 11, 0, tzinfo=IST)
            self.assertEqual(chain.freshness(db, 'NIFTY', now - timedelta(seconds=30), now)['state'], 'LIVE')
            self.assertEqual(chain.freshness(db, 'NIFTY', now - timedelta(minutes=20), now)['state'], 'STALE')
            evening = datetime(day.year, day.month, day.day, 20, 0, tzinfo=IST)
            close = datetime(day.year, day.month, day.day, 15, 29, tzinfo=IST)
            self.assertEqual(chain.freshness(db, 'NIFTY', close, evening)['state'], 'CLOSED')
            self.assertEqual(chain.freshness(db, 'NIFTY', close - timedelta(days=2), evening)['state'], 'STALE')
            self.assertEqual(chain.freshness(db, 'NIFTY', None, evening)['state'], 'NONE')
