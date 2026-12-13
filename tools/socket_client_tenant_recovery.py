"""Publish and exercise an independent resource service alongside a socket client on one cell."""
import select
from pathlib import Path

from tools import resource_tenant_node
from tools.java_http_release_preparation import prepare
from tools.phase2_operator_process import read_json, require, write_json
from tools.phase2_operator_scenario import NODE_ID
from tools.phase3_resource_identity import file_identity
from tools.qualify_resource_tenants import client_for_foreign
from tools.rust_capsule_node import delete_all, deploy


def credential():
    return {'tenant': 'foreign', 'role': 'operator',
            'subject': resource_tenant_node.SUBJECTS['foreign'], 'token': resource_tenant_node.FOREIGN_TOKEN}


def store_cleanup(before, after, *, has_grants):
    """Isolate one sequential foreign call on the sole cell of this test node."""
    counts = {}
    for kind in ('reuse', 'quarantine'):
        key = 'broker_store_' + kind + '_reports'
        counts[kind] = int(after[key]) - int(before[key])
    # A pure resource component can execute without a broker session. Count
    # only actual decisions by the broker after the Store was destroyed.
    require(counts['reuse'] in ((1,) if has_grants else (0, 1)) and counts['quarantine'] == 0
            and int(before['runtime_roots']) == int(after['runtime_roots']) == 0,
            'recovery-foreign-store-cleanup')
    return counts


def guarded_stacks(before, after):
    """Measure guarded mappings across quiescent boundaries on an isolated broker."""
    counts = {}
    for suffix in ('maps', 'mapped_bytes', 'unmaps', 'unmapped_bytes'):
        key = 'broker_stack_' + suffix
        start, end = int(before[key]), int(after[key])
        require(0 <= start <= end < 2**64 - 1, 'guarded-stack-reset-or-saturation')
        counts[suffix] = end - start
    require(all(int(row['broker_stack_maps']) == int(row['broker_stack_unmaps'])
                and int(row['broker_stack_mapped_bytes']) == int(row['broker_stack_unmapped_bytes'])
                for row in (before, after)) and bool(counts['maps']) == bool(counts['mapped_bytes']),
            'guarded-stack-incomplete-retirement')
    return {'mappings': counts['maps'], 'mappedBytes': counts['mapped_bytes'],
            'unmaps': counts['unmaps'], 'unmappedBytes': counts['unmapped_bytes']}


class ResourceService:
    def __init__(self, client, node, work: Path, output: Path, signed: Path, artifact: Path, primary: dict,
                 *, argument_prefix: str, activation_prefix: str, component_limit=None):
        self.client = client_for_foreign(client, node, work / 'foreign-client', output / 'foreign-controls')
        if component_limit is not None:
            limits = read_json(client.config)['profiles'][0]['limits']
            require(limits == {'maximumComponentBytes': component_limit}, 'recovery-component-envelope')
            document = read_json(self.client.config)
            document['profiles'][0]['limits'] = limits
            self.client.config = self.client.directory / 'component-client.json'
            write_json(self.client.config, document)
        self.cases = []
        self.argument_prefix = argument_prefix
        self.activation_prefix = activation_prefix
        self.component = file_identity(artifact / 'component.wasm')['sha256']
        releases = read_json(signed / 'release-set.json')
        require(releases['trust'] == 'isolated-client-and-foreign-recovery-test-only'
                and releases['tenants'] == ['examples', 'foreign'] and len(releases['releases']) == 2
                and releases['releases'][0]['verifiedTenants'] == ['examples']
                and releases['releases'][1]['verifiedTenants'] == ['examples', 'foreign']
                and releases['releases'][0]['componentDigest'] == primary['component']
                and releases['releases'][1]['componentDigest'] == self.component != primary['component'],
                'recovery-exact-independent-signed-releases')
        package = signed / 'foreign' / 'my-greeting'
        published = self.client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'resource-foreign-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and publication != primary['publication']
                and published['data']['release']['digest'] == self.component, 'recovery-distinct-publications')
        preparation = output / 'foreign-preparation'
        preparation.mkdir()
        prepare(self.client, publication, 'foreign', self.component, preparation)
        self.source = self.client.directory / 'resource-deployment.json'
        write_json(self.source, resource_tenant_node.scoped_deployment(read_json(package / 'deployment.json'), 'foreign'))
        self.target = deploy(self.client, self.source, publication)
        require(self.target['grants'] == [], 'recovery-neutral-original-grants')

    def observe(self, peers, phase, argument, expected):
        before = resource_tenant_node.provider_idle(self.client, self.target)['counters']
        row = resource_tenant_node.invoke(self.client, self.target, self.argument_prefix + argument,
                                         self.activation_prefix + phase, self.component)
        response = row['response']
        if expected is None:
            require(argument == 'trap', 'recovery-explicit-trap-argument')
            require(row['exitCode'] == 4 and response['error']['code'] == 'guest-trap'
                    and response['data']['terminalState'] == 'guest_trap', 'recovery-foreign-trap')
        else:
            require(row['exitCode'] == 0 and row['decoded'] == [{'ok': expected}], 'recovery-foreign-value')
        usage = resource_tenant_node.provider_idle(self.client, self.target)
        cleanup = store_cleanup(before, usage['counters'], has_grants=bool(self.target['grants']))
        inventory = self.client.call('node', 'get', NODE_ID)['data']['inventory']
        cells = inventory['cellCapacity']
        require(len(cells) == 1 and int(cells[0]['total']) == 1 and int(cells[0]['active']) == 0
                and int(cells[0]['queueDepth']) == int(inventory['queueDepth']) == 0
                and int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0
                and not select.select(peers, [], [], 0.1)[0], 'recovery-foreign-cell-idle')
        self.cases.append({'case': phase, 'value': row['decoded'], 'exitCode': row['exitCode'],
            'storeCleanupReports': cleanup,
            'guardedStacks': guarded_stacks(before, usage['counters']),
            'category': response['category'],
            **({'terminalState': response['data']['terminalState']} if argument == 'trap' else {}),
            'consumption': response['data']['consumption'],
            'resolvedRevision': response['data']['resolvedRevision'], 'contacts': 0,
            'activeCells': int(cells[0]['active']), 'queuedCalls': int(inventory['queueDepth']),
            'streamOwners': int(usage['counters']['stream_owners']),
            'quarantinedConnections': int(usage['streamQuarantinedConnections'])})

    def finish(self):
        delete_all(self.client, [self.target['name']])
        return {'component': self.component, 'publication': self.target['publication'],
                'grants': self.target['grants'], 'cellCapacity': 1, 'cases': self.cases}
