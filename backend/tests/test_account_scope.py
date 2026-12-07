"""CR-23 (1.26.0): the firm's Indian account scope — own, family and (registered) client accounts; monitoring always allowed."""
import importlib
import importlib.util

import pytest
from fastapi import HTTPException

from corei_os_mini import account_scope

test_configuration = importlib.import_module('test_configuration') if importlib.util.find_spec('test_configuration') \
    else importlib.import_module('tests.test_configuration')
Base = test_configuration.ConfigurationPostgresTests


def test_policy_validation_and_india_detection():
    assert account_scope.validate_policy({'mode': 'OWN_ONLY'})['mode'] == 'OWN_ONLY'
    with pytest.raises(HTTPException):
        account_scope.validate_policy({'mode': 'CLIENTS_REGISTERED'})   # needs the firm's registration
    ok = account_scope.validate_policy({'mode': 'CLIENTS_REGISTERED', 'registration_type': 'RA', 'registration_number': 'INH000012345'})
    assert ok['registration_number'] == 'INH000012345'
    with pytest.raises(HTTPException):
        account_scope.validate_policy({'mode': 'ANYONE'})
    assert account_scope.is_indian({'code': 'UPSTOX'}) and account_scope.is_indian({'code': 'X', 'regulator': 'SEBI'})
    assert not account_scope.is_indian({'code': 'VTM', 'jurisdiction': 'Australia', 'regulator': 'ASIC'})


class IndianAccountScope(Base):
    def _setup(self, code, jurisdiction):
        p = self.post('providers', {'code': code, 'name': code, 'kind': 'BROKER', 'jurisdiction': jurisdiction})
        return self.post('connections', {'provider_id': p['id'], 'code': f'{code}_SRV', 'name': code, 'platform': 'MT5', 'environment': 'DEMO', 'purpose': 'BOTH',
                                         'settings': {'server_name': f'{code}-Demo', 'access_points': [{'name': f'{code}-Demo', 'host': '198.51.100.9', 'port': 443}]}})

    def account(self, conn, code, n, rel, status=201, **extra):
        return self.post('accounts', {'connection_id': conn['id'], 'code': code, 'name': code, 'external_account_id': str(n), 'base_currency': 'INR',
                                      'trading_permission': 'TRADING', 'relationship': rel, **extra}, status)

    def test_scope_by_relationship(self):
        india = self._setup('INB', 'India')
        r = self.account(india, 'CLIENT_1', 11, 'CLIENT', 422, mandate_reference='M-1')
        self.assertIn('Indian account scope', r['detail'])
        self.assertIn('holder', self.account(india, 'FAM_0', 12, 'FAMILY', 422)['detail'])
        self.account(india, 'FAM_1', 13, 'FAMILY', holder_name='A. Parent')
        self.account(india, 'OWN_1', 14, 'OWN')
        self.post('accounts', {'connection_id': india['id'], 'code': 'CLIENT_RO', 'name': 'c', 'external_account_id': '15', 'base_currency': 'INR',
                               'trading_permission': 'READ_ONLY', 'relationship': 'CLIENT'})   # monitoring is always allowed
        other = self._setup('AUB', 'Australia')
        self.account(other, 'CLIENT_AU', 16, 'CLIENT', mandate_reference='M-2')   # not an Indian broker: the scope does not apply
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='{\"mode\": \"CLIENTS_REGISTERED\", \"registration_type\": \"RA\", \"registration_number\": \"INH000012345\"}' "
                       "WHERE key='india_account_scope'")
        self.account(india, 'CLIENT_2', 17, 'CLIENT', mandate_reference='M-3')
        with self.connect() as db:
            db.execute("UPDATE cfg_policies SET value='{\"mode\": \"OWN_ONLY\"}' WHERE key='india_account_scope'")
        self.account(india, 'FAM_2', 18, 'FAMILY', 422, holder_name='B')
