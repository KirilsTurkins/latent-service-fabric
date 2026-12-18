"""Qualify libfetch response bodies on two separately authorised tenants in one execution cell."""
from __future__ import annotations

import copy
from pathlib import Path
import secrets
import tempfile

from tools import c_libcurl_tenant_recovery, c_thread_runtime_node as owner
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_resource_tenants import client_for_foreign
from tools.resource_tenant_node import FOREIGN_TOKEN, SUBJECTS
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import RecordingClient, configure, delete_all, deploy, sample
from tools.rust_capsule_project import ROOT, canonical, fresh, read_json, write_json
from tools.standard_http.observations import require_zero_contact


def configure_peers(settings, capsule, peers, credentials):
    owner.configure_http(settings, capsule, peers['examples'], credentials['examples'])
    providers = settings['providers']
    for binding in providers['bindings']:
        require(binding['tenant'] == 'examples' and binding['consumerService'] == 'examples/' + owner.SERVICE,
                'libfetch-original-scoped-binding')
        binding['consumerService'] = owner.SERVICE
    c_libcurl_tenant_recovery.configure(settings, consumer_service=owner.SERVICE)
    primary = providers['httpStreaming']
    second = copy.deepcopy(primary)
    second['identity'] = {'id': 'http-standard-foreign', 'tenant': 'foreign', 'service': 'foreign-http', 'epoch': 1}
    second['credentialDirectory'] = str(credentials['foreign'].parent)
    second['credentials'][0]['file'] = credentials['foreign'].name
    second['configuration']['destinations'] = peers['foreign'].provider_destinations()
    providers['additionalHttpStreaming'] = [second]
    original, = [binding for binding in providers['bindings'] if binding['contract'] == owner.HTTP]
    providers['bindings'].append({**original, 'name': 'http-foreign', 'tenant': 'foreign',
                                  'providerService': 'foreign-http'})
    settings['credentials'].append({'tenant': 'foreign', 'role': 'operator',
                                    'subject': SUBJECTS['foreign'], 'token': FOREIGN_TOKEN})


def publication(client, tenant, package, component):
    published = client.call('release', 'publish-package', package / 'package', '--evidence',
                            package / 'evidence/index.json', '--operation-id', 'libfetch-publish-' + tenant,
                            '--expected-generation', '0')
    require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
            'libfetch-tenant-original-signed-component')
    manifest = read_json(package / 'deployment.json')
    require(manifest['metadata'].get('tenant') is None and manifest['spec']['service'] == owner.SERVICE
            and manifest['spec']['grants'] == [], 'libfetch-neutral-deployment')
    manifest['metadata'].update(tenant=tenant, name='libfetch-' + tenant)
    path = client.directory / 'scoped-deployment.json'
    write_json(path, manifest)
    target = deploy(client, path, published['data']['operation']['publication']['id'])
    return path, target


def retire_both(client, probe, target, output, activation):
    # The single-cell inventory covers both deployments. Provider counters are
    # queried through the credentials of the tenant whose request just ended.
    physical = sample(client, probe, 'after-' + activation, 2)
    require(len(physical['inventory']['cellCapacity']) == 1, 'libfetch-original-execution-cell')
    providers = owner.usage(client, target, idle=True)
    write_json(output / ('retirement-' + activation + '.json'), {'physical': physical, 'providerUsage': providers})
    return {'activation': activation, 'dormantDeployments': 2, 'physicalOwnersAfter': 0,
            'activeProviderCountersAfter': 0}


def run(artifact, native, output):
    from tools import c_libfetch_redirect_qualification as redirects
    output = fresh(output)
    cases = {scenario[0]: scenario for scenario in redirects.CASES}
    component = file_identity(artifact / 'component.wasm', 8 * 1024**2)
    commands = Commands(ROOT, fresh(output / 'commands'), build_environment(output),
                        deadline_seconds=180, command_seconds=60)
    signed = output / 'signed'
    commands.run('sign-scoped-libfetch', native['capsule_authoring'], 'demo-sign-neutral-resources', signed, artifact)
    release_set = read_json(signed / 'release-set.json')
    release, = release_set['releases']
    require(release_set['packagingOnly'] and release_set['componentCompilationPerformed'] is False
            and release_set['tenants'] == ['examples', 'foreign'] and release_set.get('tenant') is None
            and release['service'] == owner.SERVICE and release['componentDigest'] == component['sha256'],
            'libfetch-source-preserving-neutral-signature')
    package = signed / owner.SERVICE
    original = file_identity(artifact / 'build-observation.json')
    derived = read_json(package / 'build-observation.json')
    require(derived['componentDigest'] == component['sha256'] and
            any(row['name'] == 'resource-original-build-observation' and row['digest'] == original['sha256']
                and row['size'] == original['bytes'] for row in derived['materials']),
            'libfetch-original-compiler-material')
    record = {'component': component, 'buildObservation': original, 'signedObservation': file_identity(
        package / 'build-observation.json'), 'native': {k: file_identity(native[k]) for k in ('latentd','latent')},
        'publications': {}, 'cases': [], 'status': 'incomplete'}
    try:
        with owned_cancellation() as cancellation, tempfile.TemporaryDirectory(prefix='lsf-libfetch-tenants-') as name, \
                owner.owned_cleanup(record) as cleanup:
            work = Path(name)
            peers, credentials = {}, {}
            for tenant in ('examples', 'foreign'):
                private = work / (tenant + '-credentials')
                private.mkdir(mode=0o700)
                secret = b'Bearer ' + secrets.token_hex(32).encode('ascii')
                credentials[tenant] = private / 'peer'
                credentials[tenant].write_bytes(secret)
                credentials[tenant].chmod(0o600)
                peers[tenant] = redirects.RedirectPeer(secret, maximum_seconds=180)
                peers[tenant].response_body = bytes.fromhex('a100' if tenant == 'examples' else '00e2')
                cleanup.callback(peers[tenant].close)
            directory = work / 'node'
            directory.mkdir(mode=0o700)
            primary_dir = work / 'primary'
            primary_dir.mkdir(mode=0o700)
            client = RecordingClient(native['latent'], primary_dir, cancellation, commands.deadline,
                                     evidence=output / 'primary-controls')
            config, settings = configure(directory, signed, peers['examples'].origin()['port'], language='c')
            configure_peers(settings, read_json(artifact / 'capsule.json'), peers, credentials)
            config.write_bytes(canonical(settings))
            node = connect(client, native['latentd'], directory, config, 'examples', 0)
            cleanup.callback(node.close)
            foreign = client_for_foreign(client, node, work / 'foreign', output / 'foreign-controls')
            operators = {'examples': client, 'foreign': foreign}
            targets, manifests, grants = {}, {}, {}
            for tenant, operator in operators.items():
                manifests[tenant], target = publication(operator, tenant, package, component)
                record['publications'][tenant] = target['publication']
                runtime, grants[tenant] = redirects.install(operator, node, target, peers[tenant], tenant=tenant)
                targets[tenant] = deploy(operator, manifests[tenant], target['publication'],
                                         generation=str(target['generation']), grants=runtime)
            require(len(set(record['publications'].values())) == 2, 'libfetch-independent-publications')
            probe = Probe(node, record['native']['latentd'])

            def observe(tenant, case):
                other = 'foreign' if tenant == 'examples' else 'examples'
                before = peers[other].observation()
                ordinal = len(record['cases']) + 1
                scenario = (case, 'body-hex', 200, 'body:' + peers[tenant].response_body.hex(), 1) \
                    if case == 'fresh-body' else cases[case]
                row = redirects.cell(operators[tenant], probe, targets[tenant], peers[tenant], output, scenario,
                                     activation_prefix=f'c-body-{ordinal}-{tenant}-', observe_retirement=retire_both)
                peers[other].poll(0.01)
                require_zero_contact(before, peers[other].observation())
                record['cases'].append({'tenant': tenant, 'otherPeerContacts': 0, **row})

            for tenant in operators:
                observe(tenant, 'missing-grant')
                target = targets[tenant]
                targets[tenant] = deploy(operators[tenant], manifests[tenant], target['publication'],
                                         generation=str(target['generation']), grants=grants[tenant])
            for tenant, case in (
                ('examples', 'paired-abandon'), ('foreign', 'fresh-body'),
                ('foreign', 'limited-memory'), ('examples', 'fresh-body'),
                ('examples', 'paired-one-request'), ('foreign', 'paired-complete'),
                ('foreign', 'paired-abandon'), ('examples', 'paired-complete'),
            ):
                observe(tenant, case)
            for tenant, operator in operators.items():
                delete_all(operator, [targets[tenant]['name']])
            sample(client, probe, 'after-both-deletions', 0)
            stop(client, node)
            record['shutdown'] = stopped_record(node)
            record['peers'] = {}
            for tenant, peer in peers.items():
                end = peer.close()
                require(end['openConnections'] == end['listeningOrigins'] == end['committedMutations'] == 0,
                        'libfetch-both-peers-retired')
                record['peers'][tenant] = {'requests': end['startedRequests'], 'mutations': end['committedMutations']}
            cancellation.check()
        record['status'] = 'passed'
        write_json(output / 'signed.json', record)
        return record
    except BaseException:
        record['status'] = 'failed'
        write_json(output / 'FAILED.json', record)
        raise
