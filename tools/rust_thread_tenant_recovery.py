"""Two independently authorized tenants on one Rust worker cell."""
from tools import resource_tenant_node
from tools.phase2_operator_process import read_json, require, write_json
from tools.qualify_resource_tenants import client_for_foreign
from tools.rust_capsule_node import call, deploy
from tools.socket_client_tenant_recovery import credential


def configure(settings, service, providers, imports):
    table = settings['providers']
    require(len(settings['cells']) == 1 and settings['cells'][0]['capacity'] == 1
            and table['activationRuntime']['nativeThreads'] and 'scalarAliases' not in table
            and len(settings['credentials']) == 1, 'rust-thread-original-tenant-cell')
    settings['credentials'].append(credential())
    table['maximumSessionsPerTenant'] = 1
    table['scalarAliases'] = []
    for capability, (name, _, _, _) in providers.items():
        alias = name + '-foreign'
        source = 'activationRuntime' if capability in imports[:2] else 'clockMonotonic'
        table['scalarAliases'].append({'source': table[source]['identity']['id'],
            **({'nativeThreadsOnly': True} if capability == imports[1] else {}),
            'identity': {'tenant': 'foreign', 'service': 'foreign-runtime', 'id': alias, 'epoch': 1}})
        table['bindings'].append({'name': alias, 'tenant': 'foreign', 'consumerService': service,
            'providerService': 'foreign-runtime', 'contract': capability, 'providerBinding': alias + '-installed'})


def scoped(client, source, service, tenant):
    manifest = read_json(source / 'deployment.json')
    require(tenant in resource_tenant_node.TENANTS and manifest['metadata'].get('tenant') is None
            and manifest['spec']['service'] == service and manifest['spec']['grants'] == [],
            'rust-thread-original-neutral-deployment')
    manifest['metadata'].update(tenant=tenant, name='workers-' + tenant)
    path = client.directory / 'worker-deployment.json'
    write_json(path, manifest)
    return path


def publish(client, node, work, output, source, component, primary, install, native):
    release = read_json(source.parent / 'release-set.json')
    require(release['trust'] == 'isolated-neutral-resource-two-tenant-test-only'
            and release['tenants'] == ['examples', 'foreign'] and release['packagingOnly'] is True
            and release['componentCompilationPerformed'] is False, 'rust-thread-neutral-package')
    other = client_for_foreign(client, node, work / 'foreign', output / 'foreign-controls')
    response = other.call('release', 'publish-package', source / 'package', '--evidence',
                          source / 'evidence/index.json', '--operation-id', 'workers-foreign-publish',
                          '--expected-generation', '0')
    publication = response['data']['operation']['publication']['id']
    require(response['outcomeKnown'] and publication != primary['publication']
            and response['data']['release']['digest'] == component['sha256'], 'rust-thread-distinct-publications')
    path = scoped(other, source, primary['service'], 'foreign')
    target = deploy(other, path, publication)
    grants = install(other, node, target, tenant='foreign', subject=resource_tenant_node.SUBJECTS['foreign'])
    narrowed = [row for row in grants if row['capability'] != native]
    require(len(narrowed) == 2, 'rust-thread-foreign-native-grant')
    target = deploy(other, path, publication, generation=str(target['generation']), grants=narrowed)
    denied = call(other, target, 'greeting', 'greet', ['handoff'], 'worker-no-native-start')
    resource_tenant_node.require_denied_before_guest(denied)
    target = deploy(other, path, publication, generation=str(target['generation']), grants=grants)
    return other, target, {'examples': primary['publication'], 'foreign': publication,
        'withoutNativeStart': {'code': denied['response']['error']['code'],
                               'consumption': denied['response']['data']['consumption']}}
