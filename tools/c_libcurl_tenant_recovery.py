"""Run a separately admitted resource service after real libcurl work in the same execution cell."""
from __future__ import annotations

from pathlib import Path

from tools import c_capsule_build, c_capsule_project, c_compiled_resource_fixture
from tools import c_thread_runtime_node, resource_tenant_node
from tools.c_guest import threading
from tools.phase2_operator_process import read_json, require
from tools.rust_capsule_node import call, deploy
from tools.rust_capsule_project import canonical
from tools.socket_client_tenant_recovery import ResourceService


def build_resource(output, native, repository, installed, *, profile=threading.PROFILE):
    project = c_capsule_project.create(output / 'recovery-project', 'greeting', threading_profile=profile)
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


def configure(settings, *, consumer_service='my-greeting'):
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
        providers['bindings'].append({'name': name + '-foreign', 'tenant': 'foreign', 'consumerService': consumer_service,
            'providerService': 'foreign-runtime', 'contract': capability, 'providerBinding': name + '-foreign-installed'})


class RecoveryService(ResourceService):
    def __init__(self, client, node, work: Path, output: Path, signed: Path, artifact: Path, primary: dict):
        super().__init__(client, node, work, output, signed, artifact, primary,
                         argument_prefix='resource:', activation_prefix='curl-recovery-')
        required = read_json(artifact / 'capsule.json')['imports']
        require(len(required) == len(threading.IMPORTS) and all(row['optional'] is False for row in required)
                and {row['contract'] for row in required} == set(threading.IMPORTS),
                'curl-recovery-exact-cooperative-component')
        configured = c_thread_runtime_node.install(self.client, node, self.target, tenant='foreign',
            provider_service='foreign-runtime', subject=resource_tenant_node.SUBJECTS['foreign'])
        activation_only = [row for row in configured if row['capability'] == threading.IMPORTS[0]]
        target = deploy(self.client, self.source, self.target['publication'],
                        generation=str(self.target['generation']), grants=activation_only)
        denied = call(self.client, target, 'greeting', 'greet', ['resource:fresh'], 'curl-recovery-no-thread-start')
        resource_tenant_node.require_denied_before_guest(denied)
        self.denied = {'code': denied['response']['error']['code'], 'consumption': denied['response']['data']['consumption']}
        self.target = deploy(self.client, self.source, target['publication'],
                             generation=str(target['generation']), grants=configured)

    def finish(self):
        return {**super().finish(), 'withoutNativeStart': self.denied}
