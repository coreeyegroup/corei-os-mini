"""CR-34 (1.26.0): the intelligence engine may run in the API or as its own service — one lease keeps one engine."""
import importlib
import importlib.util

test_configuration = importlib.import_module('test_configuration') if importlib.util.find_spec('test_configuration') \
    else importlib.import_module('tests.test_configuration')


class OneEngine(test_configuration.ConfigurationPostgresTests):
    def test_one_engine_holds_the_lease(self):
        from corei_os_mini.intel import engine, service
        self.assertTrue(callable(service.main))
        self.assertTrue(engine._lease('api:1', 60), 'the first engine runs')
        self.assertFalse(engine._lease('svc:2', 60), 'a second engine waits (standby)')
        self.assertTrue(engine._lease('api:1', 60), 'the holder renews')
        with self.connect() as db:
            db.execute("UPDATE md_leases SET expires_at = now() - interval '1 second' WHERE name=%s", (engine.LEASE,))
        self.assertTrue(engine._lease('svc:2', 60), 'the standby takes over when the holder stops renewing')
        self.assertFalse(engine._lease('api:1', 60))
