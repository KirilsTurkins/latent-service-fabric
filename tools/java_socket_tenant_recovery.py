"""Observe real Java socket waits and separate resource activations on one installed node."""
from tools import java_resource_fixture, resource_tenant_node
from tools.java_capsule_build import build
from tools.java_checkpoint_gc_fixture import CLOCKS
from tools.java_resource_runtime_node import _grant
from tools.phase2_operator_process import read_json, require, write_json
from tools.rust_capsule_node import call
from tools.socket_client_tenant_recovery import ResourceService
from tools.stream_reachability_memory import COUNTERS


def build_resource(directory, commands, native, wasi_sdk, cache):
    directory.mkdir()
    project, captured = java_resource_fixture.capture(directory, commands)
    artifact = build(project, directory / 'authoring', native / 'capsule_contracts', native / 'package',
                     'https://github.com/KirilsTurkins/latent-service-fabric', wasi_sdk, read_only_cache=cache)
    public = resource_tenant_node.required_imports(read_json(artifact / 'capsule.json'))
    require(captured['originalInputsRemoved'] and set(public) == set(CLOCKS), 'java-socket-foreign-resource-inputs')
    write_json(directory / 'capture.json', captured)
    return artifact


def scope_primary_bindings(settings, service):
    require(service == 'examples/my-greeting', 'java-socket-original-primary-identity')
    selected = [row for row in settings['providers']['bindings']
                if row['tenant'] == 'examples' and row['consumerService'] == 'my-greeting']
    from tools.java_checkpoint_gc_fixture import ACTIVATION
    require(len(selected) == 3 and {row['contract'] for row in selected} == {*CLOCKS, ACTIVATION},
            'java-socket-exact-original-primary-bindings')
    for row in selected:
        row['consumerService'] = service


def primary_clocks(client, node, source, publication, target):
    require(target['service'] == 'examples/my-greeting' and target['grants'] == [], 'java-socket-primary-clock-target')
    for capability in CLOCKS:
        name, profile, kind, operations = resource_tenant_node.PROFILES[capability]
        target = _grant(client, node, source, publication, target, 'examples', capability=capability,
                        name=name, profile=profile, kind=kind, operations=operations, service='runtime-host')
    return target


def process_metrics(probe):
    observed = probe.sample(root_residency=True)
    values = observed['metrics']
    names = ('rssBytes', 'highWaterRssBytes', 'threads', 'handles', 'tcpConnections', 'processes')
    require(observed['treeComplete'] and all(type(values[key]) is int for key in names)
            and values['rssBytes'] > 0 and values['threads'] > 0, 'java-socket-observed-node-process-tree')
    root = next(row for row in observed['processTree'] if row['processId'] == probe.pid)
    return {**{key: values[key] for key in names}, 'node': observed['identity'],
            'beganMonotonicNanos': observed['beganMonotonicNanos'],
            'finishedMonotonicNanos': observed['finishedMonotonicNanos'], 'rootRollup': root['residency']}


def provider_cost(usage):
    require(not usage['unavailable'], 'java-socket-available-stream-cost')
    return {key: int(usage['counters'][key]) for key in COUNTERS}


def memory_refusal(client, target, peers, argument, limit):
    before = [list(peer.events) for peer in peers]
    row = call(client, target, 'greeting', 'greet', [argument], 'java-angus-original-memory-refusal', memory=limit)
    response = row['response']
    spent = response['data']['consumption']
    require(row['processReaped'] and row['exitCode'] == 4 and response['outcomeKnown']
            and response['error']['code'] == 'resource-exhausted' and int(spent['peakMemoryBytes']) <= limit
            and int(spent['outboundRequests']) == 0, 'java-socket-original-memory-refusal')
    retired = resource_tenant_node.provider_idle(client, target)
    require(int(retired['streamQuarantinedConnections']) == 0 and
            all(peer.events == old and peer.failure is None for peer, old in zip(peers, before, strict=True)),
            'java-socket-memory-refusal-without-peer-contact')
    return {'activation': row['activation'], 'requestedBytes': limit, 'deploymentBytes': target['budget']['memoryBytes'],
            'publication': target['publication'], 'error': response['error']['code'], 'consumption': spent,
            'peerContacts': 0, 'retiredProvider': provider_cost(retired)}


class JavaResourceService(ResourceService):
    def __init__(self, client, node, work, output, signed, artifact, primary):
        super().__init__(client, node, work, output, signed, artifact, primary,
                         argument_prefix='resources:', activation_prefix='java-angus-foreign-')
        capabilities = resource_tenant_node.required_imports(read_json(artifact / 'capsule.json'))
        require(set(capabilities) == set(CLOCKS), 'java-socket-foreign-needs-only-its-clocks')
        denied = call(self.client, self.target, 'greeting', 'greet', ['resources:text'], 'java-angus-foreign-no-clocks')
        resource_tenant_node.require_denied_before_guest(denied)
        self.denied = {'code': denied['response']['error']['code'], 'consumption': denied['response']['data']['consumption']}
        self.target = resource_tenant_node.install_grants(self.client, node, self.source, self.target['publication'],
                                                         self.target, capabilities, 'java', 'foreign')

    def resource_case(self, peers, phase, mode):
        before = [list(peer.events) for peer in peers]
        self.observe([peer.listener for peer in peers], phase, mode, java_resource_fixture.EXPECTED.get(mode))
        require(all(peer.events == old and peer.failure is None for peer, old in zip(peers, before, strict=True)),
                'java-socket-foreign-no-concurrent-peer-contacts')

    def finish(self):
        return {**super().finish(), 'withoutClockGrants': self.denied}
