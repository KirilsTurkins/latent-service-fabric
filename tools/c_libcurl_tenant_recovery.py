"""Run a separately admitted resource service after real libcurl work in the same execution cell."""
from __future__ import annotations

import select
from pathlib import Path

from tools import c_capsule_build, c_capsule_project, c_compiled_resource_fixture
from tools import c_thread_runtime_node, resource_tenant_node
from tools.c_guest import threading
from tools.java_http_release_preparation import prepare
from tools.phase2_operator_process import read_json, require, write_json
from tools.phase2_operator_scenario import NODE_ID
from tools.phase3_resource_identity import file_identity
from tools.qualify_resource_tenants import client_for_foreign
from tools.rust_capsule_node import call, delete_all, deploy
from tools.rust_capsule_project import canonical


def build_resource(output, native, repository, installed):
    project = c_capsule_project.create(output / 'recovery-project', 'greeting', threading_profile=threading.PROFILE)
    world = project / 'wit/world.wit'
    declaration = world.read_text(encoding='utf-8')
    require(declaration.count('greet: func(') == 1, 'curl-recovery-original-greeting-world')
    world.write_text(declaration.replace('greet: func(', 'greet: async func('), encoding='utf-8')
    project_file = project / 'capsule-project.json'
    config = read_json(project_file)
    config['limits'].update(cpuFuel=1_000_000_000, memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000)
    project_file.write_bytes(canonical(config))
    capture = c_compiled_resource_fixture.prepare(project)
    require(capture['originalsRemoved'], 'curl-recovery-external-resource-captured')
    source = project / 'src/main.c'
    text = source.read_text(encoding='utf-8')
    call = 'if (!compiled_resource(mode, resource_output))'
    require(text.count(call) == 1, 'curl-recovery-original-resource-call')
    worker = (Path(__file__).parent / 'fixtures/c-libcurl/tenant-recovery.h').read_text(encoding='utf-8')
    source.write_text(worker + text.replace(call, 'if (!read_on_worker(mode, resource_output))'), encoding='utf-8')
    return c_capsule_build.build(project, output / 'recovery-authoring', native / 'capsule_contracts',
                                 native / 'package', repository, installed=installed)


def credential():
    return {'tenant': 'foreign', 'role': 'operator',
            'subject': resource_tenant_node.SUBJECTS['foreign'], 'token': resource_tenant_node.FOREIGN_TOKEN}


def configure(settings):
    require(len(settings['cells']) == 1 and settings['cells'][0]['capacity'] == 1
            and settings['cells'][0]['queueCapacity'] == 2, 'curl-recovery-original-cell')
    providers = settings['providers']
    activation = providers['activationRuntime']
    require(activation['nativeThreads'] and 'scalarAliases' not in providers, 'curl-recovery-original-runtime')
    providers['scalarAliases'] = []
    for capability, (name, _profile, _operations, _resource) in c_thread_runtime_node.PROVIDERS.items():
        native = capability == threading.IMPORTS[1]
        providers['scalarAliases'].append({'source': activation['identity']['id'],
            **({'nativeThreadsOnly': True} if native else {}),
            'identity': {'tenant': 'foreign', 'service': 'foreign-runtime', 'id': name + '-foreign', 'epoch': 1}})
        providers['bindings'].append({'name': name + '-foreign', 'tenant': 'foreign', 'consumerService': 'my-greeting',
            'providerService': 'foreign-runtime', 'contract': capability, 'providerBinding': name + '-foreign-installed'})


class RecoveryService:
    def __init__(self, client, node, work: Path, output: Path, signed: Path, artifact: Path, primary: dict):
        self.client = client_for_foreign(client, node, work / 'foreign-client', output / 'foreign-controls')
        self.cases = []
        self.component = file_identity(artifact / 'component.wasm')['sha256']
        releases = read_json(signed / 'release-set.json')
        require(releases['trust'] == 'isolated-client-and-foreign-recovery-test-only'
                and releases['tenants'] == ['examples', 'foreign'] and len(releases['releases']) == 2
                and releases['releases'][0]['verifiedTenants'] == ['examples']
                and releases['releases'][1]['verifiedTenants'] == ['examples', 'foreign']
                and releases['releases'][0]['componentDigest'] == primary['component']
                and releases['releases'][1]['componentDigest'] == self.component != primary['component'],
                'curl-recovery-exact-independent-signed-releases')
        package = signed / 'foreign' / 'my-greeting'
        published = self.client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'resource-foreign-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and publication != primary['publication']
                and published['data']['release']['digest'] == self.component, 'curl-recovery-distinct-publications')
        preparation = output / 'foreign-preparation'
        preparation.mkdir()
        prepare(self.client, publication, 'foreign', self.component, preparation)
        source = self.client.directory / 'resource-deployment.json'
        write_json(source, resource_tenant_node.scoped_deployment(read_json(package / 'deployment.json'), 'foreign'))
        target = deploy(self.client, source, publication)
        required = read_json(artifact / 'capsule.json')['imports']
        require(len(required) == len(threading.IMPORTS) and all(row['optional'] is False for row in required)
                and {row['contract'] for row in required} == set(threading.IMPORTS) and target['grants'] == [],
                'curl-recovery-exact-cooperative-component')
        configured = c_thread_runtime_node.install(self.client, node, target, tenant='foreign',
            provider_service='foreign-runtime', subject=resource_tenant_node.SUBJECTS['foreign'])
        activation_only = [row for row in configured if row['capability'] == threading.IMPORTS[0]]
        target = deploy(self.client, source, publication, generation=str(target['generation']), grants=activation_only)
        denied = call(self.client, target, 'greeting', 'greet', ['resource:fresh'], 'curl-recovery-no-thread-start')
        resource_tenant_node.require_denied_before_guest(denied)
        self.denied = {'code': denied['response']['error']['code'], 'consumption': denied['response']['data']['consumption']}
        self.target = deploy(self.client, source, publication, generation=str(target['generation']), grants=configured)

    def observe(self, peers, phase, argument, expected):
        row = resource_tenant_node.invoke(self.client, self.target, 'resource:' + argument,
                                         'curl-recovery-' + phase, self.component)
        response = row['response']
        if argument == 'trap':
            require(row['exitCode'] == 4 and response['error']['code'] == 'guest-trap'
                    and response['data']['terminalState'] == 'guest_trap', 'curl-recovery-foreign-trap')
        else:
            require(row['exitCode'] == 0 and row['decoded'] == [{'ok': expected}], 'curl-recovery-foreign-value')
        usage = resource_tenant_node.provider_idle(self.client, self.target)
        inventory = self.client.call('node', 'get', NODE_ID)['data']['inventory']
        cells = inventory['cellCapacity']
        require(len(cells) == 1 and int(cells[0]['total']) == 1 and int(cells[0]['active']) == 0
                and int(cells[0]['queueDepth']) == int(inventory['queueDepth']) == 0
                and int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0
                and not select.select(peers, [], [], 0.1)[0], 'curl-recovery-foreign-cell-idle')
        self.cases.append({'case': phase, 'value': row['decoded'], 'exitCode': row['exitCode'],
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
                'grants': self.target['grants'], 'withoutNativeStart': self.denied, 'cellCapacity': 1, 'cases': self.cases}
