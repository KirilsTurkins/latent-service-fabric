"""Reuse the signed Go resource workload on the original SMTP execution cell."""
from tools import go_resource_runtime_fixture as fixture
from tools import resource_runtime_node as runtime, resource_tenant_node as resources
from tools.phase2_operator_process import read_json, require
from tools.qualify_sdk_scratch import build_component
from tools.socket_client_tenant_recovery import ResourceService, credential


def build(output, native, go):
    outside = output / 'resource-originals'
    app, _ = fixture.project(output / 'resource-project', outside)
    capture = fixture.capture(app, outside, go)
    binaries = {'examples/' + name: native / name for name in ('capsule_contracts', 'package')}
    artifact = build_component('go', app, output / 'resource-build', binaries)
    capsule = read_json(artifact / 'capsule.json')
    _, scalars, _, _, _, _ = runtime.selection('go')
    require(capture['outsideOriginalsRemoved'] and {item['contract'] for item in capsule['imports']}
            == {*scalars, runtime.ACTIVATION}, 'smtp-recovery-ordinary-go-imports')
    return artifact, capture['acceptedLock']


def configure(settings):
    table = settings['providers']
    require(len(settings['cells']) == 1 and settings['cells'][0]['capacity'] == 1
            and 'log' not in table and 'scalarAliases' not in table
            and table['maximumSessionsPerTenant'] == 1, 'smtp-recovery-original-cell')
    settings['credentials'].append(credential())
    table['scalarAliases'] = []
    _, scalars, _, _, _, _ = runtime.selection('go')
    for capability in (*scalars, runtime.ACTIVATION):
        activation = capability == runtime.ACTIVATION
        name = 'activation' if activation else resources.PROFILES[capability][0]
        service = runtime.RUNTIME_SERVICES['foreign'] if activation else 'foreign-runtime'
        identity = {'id': name + '-foreign', 'tenant': 'foreign', 'service': service, 'epoch': 1}
        if name == 'log':
            table['log'] = {'identity': identity}
        else:
            source = table['activationRuntime' if activation else name]['identity']['id']
            table['scalarAliases'].append({'source': source, 'identity': identity})
        table['bindings'].append({'name': name + '-foreign', 'tenant': 'foreign',
            'consumerService': runtime.SERVICE, 'providerService': service, 'contract': capability,
            'providerBinding': name + '-foreign-installed'})


class Recovery(ResourceService):
    def __init__(self, client, node, work, output, signed, recovery, primary):
        artifact, self.lock = recovery
        super().__init__(client, node, work, output, signed, artifact, primary,
                         argument_prefix='resource-runtime:', activation_prefix='go-recovery-')
        self.target, denied = runtime.grant(self.client, node, self.source, self.target['publication'],
                                            self.target, 'foreign', language='go')
        self.denied = denied['response']['error']['code']

    def check(self, peers, phase, mode='fresh'):
        value = None if mode == 'trap' else 'resource-go|' + mode + '=00ff80410d0a|empty=0|fresh=1'
        # The STARTTLS peer owns an asyncio.Server. Observe its actual
        # listening socket while the event loop is paused, alongside the
        # ordinary selector-based alternate. Neither may accept a dial.
        allowed, alternate = peers
        listener, = allowed.listener.sockets
        self.observe([listener, alternate.listener], phase, mode, value)

    def finish(self):
        return {**super().finish(), 'resourceLock': self.lock, 'withoutActivation': self.denied}
