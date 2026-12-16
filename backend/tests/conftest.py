"""Shared test setup: sensitive routes need a recently re-entered password (require_reauth).
Most tests exercise other rules, so the step-up is treated as done unless a test removes
these overrides (test_controls.ReauthFlow checks the real behaviour)."""
import os

import pytest

os.environ.setdefault('COREI_ALERTS', 'off')
os.environ.setdefault('COREI_INTEL', 'off')
os.environ.setdefault('COREI_EGRESS_IP', '203.0.113.200')


@pytest.fixture(autouse=True)
def _step_up_done():
    from corei_os_mini.api import app
    from corei_os_mini.operator_auth import optional_reauth, require_reauth
    app.dependency_overrides[require_reauth] = lambda: None
    app.dependency_overrides[optional_reauth] = lambda: True
    yield
    app.dependency_overrides.pop(require_reauth, None)
    app.dependency_overrides.pop(optional_reauth, None)


@pytest.fixture(autouse=True)
def _no_signin_floor(request, monkeypatch):
    """1.43.0: the platform's sign-in floor (two-factor for everyone, developer logins always) is on in a new database.
    Tests written before it sign in without an authenticator, so the floor is treated as off unless the test class sets
    REAL_SIGNIN_FLOOR = True (test_notifications checks the real behaviour)."""
    from corei_os_mini import authcodes
    from corei_os_mini.access import security
    security._FLOOR['mode'] = None
    if not getattr(request.cls, 'REAL_SIGNIN_FLOOR', False):
        real = authcodes.policy
        monkeypatch.setattr(authcodes, 'policy', lambda db: {**real(db), 'mfa_floor': 'OFF', 'platform_always': False})
    yield
    security._FLOOR['mode'] = None
