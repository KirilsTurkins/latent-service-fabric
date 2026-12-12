"""Exercise two separately published .NET applications on one activation cell."""
from tools import dotnet_resource_runtime_fixture as fixture, dotnet_resource_runtime_node as runtime
from tools import resource_tenant_node
from tools.dotnet_guest.build import build
from tools.dotnet_guest.runtime import ACTIVATION, LOG
from tools.phase2_operator_process import read_json, require, write_json
from tools.socket_client_tenant_recovery import ResourceService, credential


def build_resource(directory, tools, native):
    directory.mkdir()
    app, _ = fixture.project(directory / 'project', directory / 'outside')
    captured = fixture.capture(app, directory / 'outside', tools)
    require(captured['originalLibraryAndFeedRemoved'], 'managed-recovery-original-inputs-removed')
    write_json(directory / 'capture.json', captured)
    artifact = build(app, directory / 'authoring', native / 'capsule_contracts', native / 'package',
                     'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools, offline=True)
    imports = read_json(artifact / 'capsule.json')['imports']
    require(len(imports) == 5 and all(not row['optional'] for row in imports)
            and {row['contract'] for row in imports} == {ACTIVATION, *runtime.SCALARS},
            'managed-recovery-exact-resource-imports')
    return artifact


def configure(settings):
    settings['audit'].update(records=4096, diskBytes=67108864)
    require(len(settings['cells']) == 1 and settings['cells'][0]['capacity'] == 1
            and settings['cells'][0]['queueCapacity'] == 2, 'managed-recovery-one-cell')
    providers = settings['providers']
    require('scalarAliases' not in providers and 'log' not in providers, 'managed-recovery-original-providers')
    settings['credentials'].append(credential())
    providers['scalarAliases'] = []
    for capability in (*runtime.SCALARS, ACTIVATION):
        activation = capability == ACTIVATION
        name = 'activation' if activation else resource_tenant_node.PROFILES[capability][0]
        service = runtime.SERVICES['foreign'] if activation else 'foreign-runtime'
        identity = {'id': name + '-foreign', 'tenant': 'foreign', 'service': service, 'epoch': 1}
        if capability == LOG:
            providers['log'] = {'identity': identity}
        else:
            source = providers['activationRuntime' if activation else name]['identity']['id']
            providers['scalarAliases'].append({'source': source, 'identity': identity})
        providers['bindings'].append({'name': name + '-foreign', 'tenant': 'foreign',
            'consumerService': 'my-greeting', 'providerService': service, 'contract': capability,
            'providerBinding': name + '-foreign-installed'})


class ManagedResource(ResourceService):
    def __init__(self, client, node, work, output, signed, artifact, primary, peers):
        super().__init__(client, node, work, output, signed, artifact, primary,
                         argument_prefix='resource-runtime:', activation_prefix='managed-socket-foreign-')
        self.target, denied = runtime.grant(self.client, node, self.source, self.target['publication'],
                                            self.target, 'foreign')
        self.denied = {'code': denied['response']['error']['code'],
                       'consumption': denied['response']['data']['consumption']}
        self.run(peers, 'secure-random-before-grant', 'secure-denied')
        self.target = runtime.grant_secure(self.client, node, self.source, self.target['publication'],
                                           self.target, 'foreign')

    def run(self, peers, phase, mode):
        self.observe(peers, phase, mode, fixture.EXPECTED.get(mode))

    def finish(self):
        return {**super().finish(), 'withoutActivationGrant': self.denied}
