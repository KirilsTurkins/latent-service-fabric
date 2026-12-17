"""Compose each real signed TLS client profile with the independent managed worker."""
import unittest

from tools import dotnet_socket_tenant_recovery as recovery, resource_tenant_node as tenants
from tools.java_checkpoint_gc_node import configuration
from tools.phase2_operator_process import WorkflowError


def installation(activation):
    settings = {'workers': {'runtime': 1, 'control': 1}, 'cells': [{'capacity': 1, 'queueCapacity': 2}],
                'providers': {'formatVersion': 1, 'http': {'identity': {'tenant': 'examples'}},
                              'bindings': [{'tenant': 'examples', 'contract': 'latent:http/client@0.2.0'}]},
                'execution': {}, 'cache': {}, 'audit': {},
                'credentials': [{'token': tenants.TOKEN, 'subject': tenants.SUBJECTS['examples'],
                                 'tenant': 'examples', 'role': 'operator'}]}
    contracts = set(recovery.runtime.SCALARS) - {recovery.LOG}
    if activation:
        contracts.add(recovery.ACTIVATION)
    capsule = {'execution': {'limits': {'memoryBytes': 134217728}},
               'imports': [{'contract': name, 'optional': False} for name in sorted(contracts)]}
    if activation:
        return configuration(settings, capsule, language='dotnet', entropy=True)
    return tenants.configure(settings, capsule, 'dotnet')


class DotnetTlsRecovery(unittest.TestCase):
    def test_existing_primary_and_unique_foreign_providers(self):
        for activation in (False, True):
            with self.subTest(activation=activation):
                settings = installation(activation)
                providers = settings['providers']
                primary = [dict(row) for row in providers['bindings'] if row['tenant'] == 'examples']
                original = providers.get('activationRuntime')
                recovery.configure_tls(settings, activation=activation)
                self.assertEqual(primary, [row for row in providers['bindings'] if row['tenant'] == 'examples'])
                if activation:
                    self.assertIs(original, providers['activationRuntime'])
                else:
                    self.assertEqual(providers['activationRuntime']['identity']['tenant'], 'foreign')
                self.assertCountEqual([row['contract'] for row in providers['bindings'] if row['tenant'] == 'foreign'],
                                      [*recovery.runtime.SCALARS, recovery.ACTIVATION])
                self.assertEqual(providers['log']['identity']['tenant'], 'foreign')

    def test_no_repair_of_missing_foreign_alias(self):
        settings = installation(True)
        settings['providers']['scalarAliases'].pop()
        with self.assertRaisesRegex(WorkflowError, 'mailkit-recovery-runtime-alias'):
            recovery.configure_tls(settings, activation=True)
