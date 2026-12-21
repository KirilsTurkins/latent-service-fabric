"""Operator actions on the disposable, authenticated aggregate installation only."""
import re
import secrets
import subprocess

from tools.guest_runtime_profiles import RUNTIME
from tools.dev_workflow import build, helper, paths, service, state, tool_install, tool_inventory, transaction_profile
from tools.dev_workflow.client import successful
from tools.dev_workflow.common import TRANSACTION_HOST_ABI, decode, digest, encode, require
if __package__:
    from .native_vm_counter import state_profile
    from . import dev_packaged_transaction_peer as peer
else:
    from native_vm_counter import state_profile
    import dev_packaged_transaction_peer as peer

TENANT = 'examples'
NAME = 'my-transactional-aggregate'
SERVICE = TENANT + '/' + NAME
CONTRACT = 'examples:transactional-aggregate/api@1.0.0'
NAMESPACE = 'transactional-aggregate'
USER = 'aggregate-user'
DATA = 'aggregate-state'
STAGE = 'aggregate-stage'
DELIVER = 'aggregate-deliver'
DISPATCH = 'aggregate-dispatch'


SUPPORT = transaction_profile.SUPPORT
runtime_policies = transaction_profile.runtime_policies


def configure_runtime(node, language, *, service=SERVICE):
    runtime = runtime_policies(language)
    node.setdefault('engine', {})['javaGuest'] = language == 'java'
    node['cells'] = [{'class': 'standard', 'capacity': 1, 'queueCapacity': 2,
                      'maximumMemoryBytes': 134217728 if language in {'dotnet', 'typescript'} else 67108864}]
    for key, name in runtime.items():
        node['providers'][key] = {'identity': {'id': name, 'tenant': TENANT, 'service': 'runtime-host', 'epoch': 1}}
        node['providers']['bindings'].append({'name': name, 'tenant': TENANT, 'consumerService': service,
            'providerService': 'runtime-host', 'contract': RUNTIME[key][0], 'providerBinding': name})
    return runtime


def runtime_documents(language, providers, publication, *, service=SERVICE):
    expected = runtime_policies(language)
    require(len(providers) == len(expected), 'unexpected-aggregate-runtime-providers')
    result = []
    for key, name in expected.items():
        capability, profile, operation, kind = RUNTIME[key]
        matching = [provider for provider in providers if provider.get('id') == name]
        require(len(matching) == 1, 'exact-aggregate-runtime-provider-required')
        provider = matching[0]
        require(provider['tenant'] == TENANT and provider['service'] == 'runtime-host'
                and provider['capability'] == capability and provider['profile'] == profile
                and str(provider['configurationEpoch']) == '1'
                and re.fullmatch(r'sha256:[a-f0-9]{64}', provider['configurationDigest']),
                'aggregate-runtime-identity-changed')
        result.append(('provider-binding', name, {'formatVersion': 1, 'tenant': TENANT, 'capability': capability,
            'providerProfile': profile, 'configurationDigest': provider['configurationDigest'],
            'configurationEpoch': 1, 'restriction': {'operations': [operation]}}))
        result.append(('policy', name, {'formatVersion': 1, 'tenant': TENANT, 'rules': [{
            'id': name, 'effect': 'allow', 'principals': [{'kind': 'user', 'subject': USER}],
            'services': [service], 'publications': [publication], 'capability': capability,
            'operations': [operation], 'resources': {'kind': kind},
            'ceiling': {'operations': 4096, 'inputBytes': 8 if kind == 'random' else 0,
                        'outputBytes': 32768, 'wallTimeMillis': 12000}}]}))
    return result


def inspect(installation, command, path):
    result = subprocess.run([installation / 'bin/latentd', command, '--config', path],
                            capture_output=True, timeout=90, check=True)
    return decode(result.stdout)


def configure(root, layout, current, directory, language):
    selected = tool_install.selection(state.load(root, 'tool-selection.json'))
    payload = root / 'tools' / selected['bundle'] / 'payload'
    require(selected['hostAbi'] == TRANSACTION_HOST_ABI and language in SUPPORT and selected['language'] == language
            and selected['directory'] == str(payload) and selected['publisherAuthenticated'] is True,
            'authenticated-transaction-compiler-required')
    template = decode(paths.read(payload, f'templates/{language}/transactional-aggregate/template.json'))['project']
    require(template['hostAbi'] == TRANSACTION_HOST_ABI and template['language'] == language and template['service'] == SERVICE
            and paths.digest_file(payload, 'guest-tools.json', tool_inventory.MAX_DOCUMENT)[0] == selected['inventorySha256']
            and tool_inventory.check(payload, template, 'linux-x86_64') is not None,
            'installed-transactional-template-required')
    signer, = (row for row in template['build']['tools'] if row['name'] == 'test-signer')
    require(paths.digest_file(payload, signer['path'], 268435456)[0] == signer['sha256'], 'fixture-signer-pin')
    return initialize(root, layout, current, directory, payload / signer['path'], language)


def initialize(root, layout, current, directory, signer, language, *, counter=None):
    node = state.load(layout.node.parent, layout.node.name)
    require(not (root / 'lifecycle.json').exists() and 'state' not in node and 'providers' not in node
            and node['supplyChain']['mode'] == 'trusted-local', 'pristine-local-disposable-runtime-required')
    node['providers'] = {'formatVersion': 1, 'bindings': []}
    if not counter:
        events = peer.initialize(directory, signer)
        node['providers']['events'] = events
    runtime = configure_runtime(node, language, service=counter or SERVICE)
    if counter and not runtime:
        del node['providers']
    node['capabilityPolicies'] = {'formatVersion': 1, 'maximumControlJobs': 2}
    node['execution'].update(maximumCpuFuel=2000000000, maximumWallTimeMillis=120000)
    node['budgetProfile'] = {'mode': 'phase4', 'maximumEffectCount': 2, 'maximumOutboundRequests': 1,
                             'maximumStateReadBytes': 4194304, 'maximumStateWriteBytes': 2097152}
    node['state'] = state_profile(layout.data, node['nodeId'])
    actor = {'role': 'invoke', 'subject': USER, 'tenant': TENANT, 'token': secrets.token_urlsafe(32)}
    node['credentials'].append(actor)
    client = state.load(layout.client.parent, layout.client.name)
    client['profiles'][0]['token'] = actor['token']
    require(not (root / 'transaction-caller.json').exists(), 'new-aggregate-user-required')
    state.atomic(root, 'transaction-caller.json', client)
    state.atomic(layout.node.parent, layout.node.name, node)
    if counter:
        from tools.dev_workflow.compact_counter import profile
        return profile(language)
    profile = event_profile(current, events)
    profile['policies'].update(runtime)
    return profile


def event_profile(current, events):
    selection = {'formatVersion': 1, 'configuration': events['configuration'],
                 'qualification': events['deferred'][0]['qualification'], 'tenant': TENANT, 'topic': 'updated'}
    result = subprocess.run([current / 'bin/latentd', 'compute-event-profile'], input=encode(selection),
                            capture_output=True, timeout=30, check=True)
    value = decode(result.stdout)
    require(value['schemaVersion'] == 'latent.event-profile-input.v1' and value['authorityInstalled'] is False
            and value['brokerObserved'] is False, 'offline-event-input-required')
    return {'schemaVersion': 'latent.dev.transaction-profile.v1', 'policies': {'state': DATA, 'staging': STAGE},
            'idempotencyProfile': value['idempotencyProfile']}


def incarnation(current, path, events, selected):
    preview = inspect(current, 'inspect-configured-event-effects', path)
    row, = preview['adapters']
    profile = row['profile']
    require(preview['schemaVersion'] == 'latent.configured-event-effect-inspection.v1'
            and profile['provider'] == events['identity']['id'] and profile['destination'] == 'updated',
            'single-original-event-profile')
    require(profile['idempotency_profile'] == selected, 'signed-application-must-match-installed-provider')
    return row['configurationDigest'].removeprefix('sha256:')


def operations(root, node, current, path):
    saved = state.load(root, 'project.json')
    source, receipt = build.accepted(root, saved)
    descriptor = saved['descriptor']
    transaction_profile.deployment_grants(descriptor, source)
    app = source / 'app'
    companion = paths.read(app, 'transaction-binding.json')
    counter = descriptor['transactionProfile']['schemaVersion'] == transaction_profile.COUNTER_PROFILE
    name = descriptor['name'] if counter else NAME
    service = TENANT + '/' + name
    extra = {} if counter else {'staging': STAGE}
    selected = state.load(root, 'last-publication.json')
    require(selected['componentDigest'] == receipt['artifacts']['component']
            and selected['attempt'] == receipt['attempt'] and descriptor['service'] == service
            and descriptor['transactionProfile']['policies'] == {
                'state': DATA, **extra, **runtime_policies(descriptor['language'])},
            'single-reviewed-publication-required')
    rows = [dict(tenant=TENANT, componentDigest=selected['componentDigest'], publication=selected['publication'],
        contract=CONTRACT, function=function, deployment=name, route=name, binding=name,
        companionDigest=digest(companion), incarnation=1, resultPolicy=DATA, statePolicies=[DATA])
        for function in ('update', 'query', 'scan')]
    if counter:
        require('events' not in node.get('providers', {}) and 'http' not in node.get('providers', {}),
                'no-counter-dispatch-provider')
        return rows, decode(companion)['stateSchema']
    event = paths.read(app, 'deferred-event-requirements.json')
    events = node['providers']['events']
    rows[0]['deferredEvent'] = {'providerId': events['identity']['id'],
        'providerIncarnation': incarnation(current, path, events, descriptor['transactionProfile']['idempotencyProfile']),
        'requirementsDigest': digest(event), 'credentialReference': events['credentialReference'],
        'stagingBinding': STAGE, 'stagingPolicies': [STAGE], 'dispatchBinding': DELIVER,
        'dispatchPolicies': [DISPATCH], 'dispatchAuthority': {'formatVersion': 1, 'mode': 'signed-service-integration'}}
    return rows, decode(companion)['stateSchema']


def select(root, layout, current, directory, *, activate):
    node = state.load(layout.node.parent, layout.node.name)
    require(node['state']['operations'] == [] and node['supplyChain']['mode'] == 'enforced'
            and state.load(root, 'lifecycle.json')['state'] == 'stopped', 'confirmed-stopped-review-required')
    node['state']['createIfMissing'] = False
    service.wait_for_restart_lease(root, node)
    rows, schema = operations(root, node, current, layout.node)
    if activate:
        deployed = state.load(root, 'last-deployment.json')
        require(deployed['publication'] == rows[0]['publication'] and deployed['deployment'] == rows[0]['deployment']
                and state.load(directory, 'scope.json') == {'operations': rows, 'stateSchema': schema},
                'unchanged-reviewed-operation-bindings-required')
        node['state']['operations'] = rows
    else:
        state.atomic(directory, 'scope.json', {'operations': rows, 'stateSchema': schema})
        staged = dict(node, state=dict(node['state'], operations=rows))
        service.wait_for_restart_lease(root, node)
        review = directory / 'review.json'
        try:
            state.atomic(directory, review.name, staged)
            hosts = inspect(current, 'inspect-transaction-hosts', review)
            require(hosts['schemaVersion'] == 'latent.transaction-host-inspection.v1', 'inspected-transaction-hosts')
            state.atomic(directory, 'hosts.json', hosts)
        finally:
            review.unlink(missing_ok=True)
    state.atomic(layout.node.parent, layout.node.name, node)
    return {'activated': activate, 'publication': rows[0]['publication'], 'operationCount': len(rows)}


def policies(hosts, provider, publication, *, counter=None):
    state_api, intent_api = transaction_profile.STATE, transaction_profile.INTENT
    if counter:
        require(provider is None and not hosts.get('deferredEvent') and not hosts.get('deferredHttp'),
                'no-counter-effects')
    else:
        tx, = hosts['deferredEvent']
        events = provider['capability']
        require(events == 'latent:events/publisher@0.2.0' and provider['id'] == 'aggregate-events'
                and tx['publication'] == publication and tx['dispatchBinding'] == DELIVER
                and tx['stagingBinding'] == STAGE and tx['service'] == SERVICE, 'approved-event-scope')

    def binding(capability, profile, configuration, epoch, actions):
        return {'formatVersion': 1, 'tenant': TENANT, 'capability': capability, 'providerProfile': profile,
                'configurationDigest': configuration, 'configurationEpoch': int(epoch),
                'restriction': {'operations': actions}}

    def rule(label, principal, capability, actions, resources, maximum):
        return {'id': label, 'effect': 'allow', 'principals': [principal], 'services': [TENANT + '/' + counter if counter else SERVICE],
                'publications': [publication], 'capability': capability, 'operations': actions,
                'resources': resources, 'ceiling': {'operations': 256, 'inputBytes': maximum,
                'outputBytes': maximum, 'wallTimeMillis': 120000}}

    def access(user, capability, actions, maximum):
        actor, = (a for a in hosts['configuredTransportCallers'] if a['subject'] == user)
        require(actor['tenant'] == TENANT and actor['recoveryKind'] == 'original-caller'
                and actor['ownerKind'] == ('user' if user == USER else 'administrator'), 'reviewed-actor-required')
        scope = {'namespace': 'counter-' + counter if counter else NAMESPACE, 'incarnation': 1, 'entity': None, 'resultPolicy': DATA,
                 'recoveryKind': actor['recoveryKind'], 'recoveryScope': actor['recoveryScope']}
        return rule(user, {'kind': actor['ownerKind'], 'subject': user}, capability, actions,
                    {'kind': 'state', 'scopes': [scope]}, maximum)

    def policy(rules):
        return {'formatVersion': 1, 'tenant': TENANT, 'rules': rules}

    data = list(transaction_profile.OPERATIONS['state'])
    if counter:
        return [('provider-binding', counter, binding(state_api, hosts['stateProviderProfile'],
                 hosts['stateConfigurationDigest'], hosts['stateConfigurationEpoch'], [])),
                ('policy', DATA, policy([access(USER, state_api, data, 4194304),
                 access('installation-operator', state_api, ['namespace-create', 'namespace-inspect'], 16777216)]))]
    principal = {'kind': 'service', 'subject': tx['dispatchSubject']}
    return [('provider-binding', NAME, binding(state_api, hosts['stateProviderProfile'],
             hosts['stateConfigurationDigest'], hosts['stateConfigurationEpoch'], [])),
        ('provider-binding', STAGE, binding(intent_api, tx['providerProfile'],
             tx['configurationDigest'], tx['configurationEpoch'], ['stage'])),
        ('provider-binding', DELIVER, binding(events, provider['profile'],
             provider['configurationDigest'], provider['configurationEpoch'], ['publish'])),
        ('policy', DATA, policy([access(USER, state_api, data + ['inspect-effect'], 4194304),
             access('installation-operator', state_api, ['namespace-create', 'namespace-inspect'], 16777216)])),
        ('policy', STAGE, policy([access(USER, intent_api, ['stage'], 65536)])),
        ('policy', DISPATCH, policy([rule('delivery', principal, events, ['publish'],
             {'kind': 'events', 'subjects': ['updated']}, 65536)]))]


def grant_documents(root, directory):
    hosts = state.load(directory, 'hosts.json')
    providers = service.request(root, 'status')['providers']
    descriptor = state.load(root, 'project.json')['descriptor']
    language = descriptor['language']
    publication = state.load(root, 'last-publication.json')['publication']
    if descriptor.get('transactionProfile', {}).get('schemaVersion') == transaction_profile.COUNTER_PROFILE:
        return policies(hosts, None, publication, counter=descriptor['name']) + runtime_documents(
            language, providers, publication, service=descriptor['service'])
    provider, = [item for item in providers if item['id'] == 'aggregate-events']
    return policies(hosts, provider, publication) + runtime_documents(
        language, [item for item in providers if item is not provider], publication)


def apply(root, directory):
    publication = state.load(root, 'last-publication.json')['publication']
    control, journal = helper.client(root)
    require(journal.read()['pending'] is None, 'reconcile-before-policy-install')
    applied = []
    for kind, name, value in grant_documents(root, directory):
        operation = kind + '-' + name
        state.atomic(directory, operation + '.json', value)
        result = successful(control.call('policy', '--kind', kind, 'apply', '--id', name,
            '--file', directory / (operation + '.json'), '--operation-id', operation, '--expected-generation', '0'))
        require(result['receipt']['operationId'] == operation, 'confirmed-original-policy-required')
        applied.append(operation)
    return {'operations': applied, 'publication': publication}


def authority(root):
    return ('--namespace', NAMESPACE, '--incarnation', '1',
            '--authorization-publication', state.load(root, 'last-deployment.json')['publication'])


def namespace_document(directory):
    quota = {'stateKeys': '64', 'stateBytes': '4194304', 'resultRows': '64', 'resultBytes': '8388608',
             'effectRows': '96', 'effectBytes': '4194304', 'payloadBytes': '4194304', 'recoveryBytes': '1048576'}
    schema = state.load(directory, 'scope.json')['stateSchema']
    return {'stateSchema': schema, 'quota': quota}


def create(root, directory):
    control, journal = helper.client(root)
    require(journal.read()['pending'] is None, 'recover-before-namespace-create')
    document = namespace_document(directory)
    schema = document['stateSchema']
    state.atomic(directory, 'namespace.json', document)
    result = successful(control.call('state', 'create', *authority(root), '--operation-id', 'aggregate-create',
        '--expected-generation', '0', '--configuration', directory / 'namespace.json'))
    require(result['auditAcknowledgement'] is not None, 'audited-transaction-namespace-required')
    return {'stateSchema': schema, 'audited': True}
