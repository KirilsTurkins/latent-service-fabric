"""One signed, separately granted combined Rust HTTP/ThreadPool witness.

The selected diagnostic profile and its 96 MiB accounting reservation are
experimental. A passing call proves only this fixed programme, not the cost
bound, the normal builder, standard sockets, or the whole SDK milestone.
"""
from __future__ import annotations

from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import tempfile
import time

from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import OPS
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import RecordingClient, delete_all, deploy, finish_call, sample, start_call
from tools.rust_capsule_project import ROOT, fresh, read_json
from tools.rust_thread_http_combined_package import IMPORTS, PROFILE, SOURCE, RUN, JOB, ARTIFACT, WRAPPED, ORIGIN
from tools.rust_thread_http_sibling_node import invoke
from tools.rust_thread_runtime_node import cleanup_owner
from tools import rust_wasi_http_runtime_node as http
from tools.static_api.node import policy
from tools.resource_tenant_node import require_denied_before_guest
from tools.standard_http.observations import require_zero_contact
from tools.standard_http.peer import Peer

WORKER_PROFILE = 'rust-context40-worker-http-v1'
NATIVE = 'latent:runtime-native/threads@0.1.0'
# This fixed two-pool programme is not the single-client HTTP fixture. Its
# eight retained PAL/stack owners leave no room for real HTTP completion
# fibers. Provision those two additional owners explicitly, not by refunding
# live stacks or bypassing the original activation memory ledger.
COMBINED_NATIVE_OWNERS = 10
PROVIDERS = (
    ('clockMonotonic', http.CLOCK, ['now-nanos'], 'activation-monotonic-v1', 'clock'),
    ('activation', http.ACTIVATION, list(OPS), 'activation-owned-v1', 'clock'),
    ('activation', NATIVE, ['start'], 'conservative-native-total-starts-v1', 'context'),
    ('http-standard', http.HTTP, list(http.HTTP_OPS), 'bounded-streaming-http-identity-v1', 'http'),
)


def witness_client(executable, directory, cancellation, deadline, evidence):
    """Observe cold preparation and a terminal result without changing guest limits.

    The guest and provider budgets remain 5,000 ms. The independently bounded
    RPC wait includes source proof, cold compilation and result delivery. An
    unknown outcome still fails, and the invocation is never retried.
    """
    return RecordingClient(executable, directory, cancellation, deadline,
                           evidence=evidence, invocation_timeout_millis=120_000)


def configure(directory, releases, peers, credentials, *, profile=PROFILE):
    path = http.configuration(directory, releases, peers, credentials)
    value = read_json(path)
    require(value['securityProfile'] == 'local-experimental-v1'
            and value['providers']['activationRuntime']['limits'] == http.RUNTIME_LIMITS,
            'rust-combined-explicit-local-profile')
    require(profile in {PROFILE, WORKER_PROFILE}, 'rust-combined-unknown-host-profile')
    value.setdefault('engine', {})['threadingProfile'] = profile
    value['cache']['sourceBytes'] = 128 * 1024 * 1024
    providers = value['providers']
    if profile == WORKER_PROFILE:
        providers['maximumSessionsPerTenant'] = 1
    activation = providers['activationRuntime']
    activation['nativeThreads'] = True
    activation['limits'] = {**http.RUNTIME_LIMITS, 'nativeOwners': COMBINED_NATIVE_OWNERS}
    providers['bindings'].append({'name': 'native-examples', 'tenant': 'examples',
        'consumerService': http.SERVICE, 'providerService': activation['identity']['service'],
        'contract': NATIVE, 'providerBinding': 'native-examples-installed'})
    require(len(providers['bindings']) == 7 and value['cache']['sourceBytes'] == 128 * 1024 * 1024,
            'rust-combined-original-ledger-and-four-explicit-bindings')
    if profile == WORKER_PROFILE:
        providers['scalarAliases'].append({'source': activation['identity']['id'], 'nativeThreadsOnly': True,
            'identity': {'tenant': 'foreign', 'service': 'worker-foreign', 'id': 'native-foreign', 'epoch': 1}})
        providers['bindings'].append({'name': 'native-foreign', 'tenant': 'foreign',
            'consumerService': http.SERVICE, 'providerService': 'worker-foreign', 'contract': NATIVE,
            'providerBinding': 'native-foreign-installed'})
    path.write_text(json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n', encoding='utf-8')
    return path


def grant(client, node, publication, peer, *, tenant='examples'):
    # Both activation and native registrations have the same provider id;
    # match the capability too, and authenticate all descriptors before writes.
    require(tenant in http.TENANTS, 'rust-combined-tenant')
    selected = []
    for original, capability, operations, profile, kind in PROVIDERS:
        identity = original
        if tenant == 'foreign':
            identity = {NATIVE: 'native-foreign', http.HTTP: 'http-foreign'}.get(capability, identity + '-foreign')
        rows = [row for row in node.startup_record['providers']
                if row['id'] == identity and row['capability'] == capability]
        require(len(rows) == 1 and rows[0]['tenant'] == tenant
                and rows[0]['profile'] == profile and rows[0]['configurationEpoch'] == '1',
                'rust-combined-exact-provider-descriptor')
        name = 'native' if capability == NATIVE else original
        selected.append((rows[0], capability, operations, profile, kind, name + '-' + tenant))
    result = []
    for descriptor, capability, operations, profile, kind, name in selected:
        policy(client, 'provider-binding', name + '-installed', {'formatVersion': 1, 'tenant': tenant,
            'capability': capability, 'providerProfile': profile,
            'configurationDigest': descriptor['configurationDigest'], 'configurationEpoch': 1,
            'restriction': {'operations': [] if kind == 'http' else operations}})
        if kind == 'http':
            resources = {'kind': 'http', 'origins': [peer.origin('primary')],
                'methods': ['GET', 'POST'], 'paths': [], 'pathPrefixes': ['/conformance/']}
            ceiling = {'operations': 64, 'inputBytes': 65536, 'outputBytes': 262144, 'wallTimeMillis': 5000}
        else:
            resources = {'kind': kind}
            ceiling = {'operations': 4096, 'inputBytes': 0, 'outputBytes': 32768, 'wallTimeMillis': 5000}
        policy(client, 'policy', name + '-allow', {'formatVersion': 1, 'tenant': tenant, 'rules': [{
            'id': 'ordinary-combined', 'effect': 'allow',
            'principals': [{'kind': 'administrator', 'subject': http.SUBJECTS[tenant]}],
            'services': [http.SERVICE], 'publications': [publication], 'capability': capability,
            'operations': operations, 'resources': resources, 'ceiling': ceiling}]})
        result.append({'capability': capability, 'policy': name + '-allow'})
    require({row['capability'] for row in result} == set(IMPORTS), 'rust-combined-four-separate-grants')
    return result


def require_current_projection(projection: dict, component: dict) -> None:
    require(projection['componentDigest'] == component['sha256']
            and component == WRAPPED and projection['selectedHostProfile'] == PROFILE
            and projection['compilerSource'] == SOURCE and projection['compilerRun'] == RUN
            and projection['compilerJob'] == JOB and projection['compilerArtifact'] == ARTIFACT
            and projection['compilerRunConclusion'] == ORIGIN['workflowConclusion']
            and projection['compilerJobConclusion'] == ORIGIN['producerJobConclusion']
            and projection['compilerWorkflowSource'] == ORIGIN['workflowSource']
            and projection['compilerObservationStatus'] == ORIGIN['compilerObservationStatus']
            and projection['applicationRecompiled'] is True
            and projection['applicationRecompiledDuringAssembly'] is False
            and projection['originalCompilerObservationRewritten'] is False
            and projection['normalRustBuilderRouteOpened'] is False,
            'rust-combined-current-compiler-projection')


def run(artifact: Path, native: dict, output: Path) -> dict:
    component = file_identity(artifact / 'component.wasm', 2 * 1024 * 1024)
    require(component == WRAPPED, 'rust-combined-exact-retained-component')
    projection = read_json(artifact / 'qualification-projection.json', 64 * 1024)
    require_current_projection(projection, component)
    return signed_programme(artifact, native, output, component, projection, PROFILE)


def run_normal(artifact: Path, native: dict, output: Path) -> dict:
    from tools.rust_owned_thread_component import PUBLIC_WORLD, EXPORT, RECEIPT
    from tools import rust_wasi_http_worker_composer as composer
    component = file_identity(artifact / 'component.wasm', 2 * 1024 * 1024)
    original = file_identity(artifact / 'raw-core.wasm', 1024 * 1024)
    complete = read_json(artifact / 'BUILD-COMPLETE.json')
    observed = read_json(artifact / 'build-observation.json')
    route = read_json(artifact / RECEIPT)
    composed = read_json(artifact / 'rust-http-composition.json')
    capsule = read_json(artifact / 'capsule.json')
    require(complete.get('packageAssembled') is True
            and complete['observationDigest'] == file_identity(artifact / 'build-observation.json')['sha256']
            and route['componentDigest'] == observed['componentDigest'] == complete['componentDigest'] == component['sha256']
            and route['originalCoreDigest'] == original['sha256']
            and route['sourceDigest'] == complete['sourceDigest'] == observed['source']['snapshotDigest']
            and route['normalComponentDigest'] == composed['selectedComponentDigest']
            and composed['workerComposer'] == {**composer.IDENTITY, 'version': composer.VERSION}
            and set(composed['imports']) == set(IMPORTS) and composed['exports'] == [EXPORT]
            and capsule['component']['world'] == PUBLIC_WORLD and capsule['execution']['threading'] == 'cooperative',
            'rust-worker-http-current-package-and-composition')
    materials = {row['name']: row['digest'] for row in observed['materials']}
    for material, filename in [('rust-thread-component', RECEIPT), ('rust-http-composition', 'rust-http-composition.json')]:
        require(materials[material] == file_identity(artifact / filename)['sha256'], 'rust-worker-http-compiler-observation')
    required = ('rust-thread-http-original', 'component', 'rust-http-exact-composition', 'rust-http-final-validation',
                'rust-thread-http-routing', 'rust-thread-final-wit', 'package', 'inspect')
    stages = [row['stage'] for row in complete['commands'] if row['exitCode'] == 0]
    require(all(stages.count(stage) == 1 for stage in required)
            and [stages.index(stage) for stage in required] == sorted(stages.index(stage) for stage in required),
            'rust-worker-http-missing-ordinary-build-stages')
    projection = {'selectedHostProfile': WORKER_PROFILE, 'componentDigest': component['sha256'],
                  'originalCore': original, 'sourceDigest': route['sourceDigest'],
                  'compilerObservationDigest': complete['observationDigest'], 'finalRequiredImports': sorted(IMPORTS),
                  'originalLimits': capsule['execution']['limits'], 'normalRustBuilderRouteOpened': True}
    return signed_programme(artifact, native, output, component, projection, WORKER_PROFILE)


def check_exchanges(vectors, count):
    require(len(vectors) == count * 4, 'rust-combined-exchange-count')
    for start in range(0, len(vectors), 4):
        require(vectors[start:start + 4] in (['pending-headers', 'partial-body', 'domain-json', 'domain-json'],
                                             ['partial-body', 'pending-headers', 'domain-json', 'domain-json']),
                'rust-combined-only-four-expected-peer-vectors')


def install_foreign(client, node, work, output, source, component, publication, peer):
    from tools.java_http_release_preparation import prepare
    other = http.client_for_foreign(client, node, work / 'foreign', output / 'foreign-controls')
    published = other.call('release', 'publish-package', source / 'package',
                           '--evidence', source / 'evidence/index.json', '--operation-id', 'worker-publish-foreign',
                           '--expected-generation', '0')
    second = published['data']['operation']['publication']['id']
    require(published['outcomeKnown'] is True and published['data']['release']['digest'] == component
            and second != publication, 'rust-combined-foreign-publication')
    prepared = prepare(other, second, 'foreign', component, output)
    manifest = other.directory / 'deployment.json'
    write_json(manifest, http.deployment(read_json(source / 'deployment.json'), 'foreign'))
    target = deploy(other, manifest, second)
    grants = grant(other, node, second, peer, tenant='foreign')
    target = deploy(other, manifest, second, generation=str(target['generation']), grants=grants)
    return other, target, prepared


def recorded_call(output, case, *args, **kwargs):
    """Keep the original gated observations in the workflow's per-call files."""
    row = invoke(*args, **kwargs)
    path = output / ('rust-thread-http-' + case + '.json')
    write_json(path, row)
    fields = ('status', 'component', 'selectedRevision', 'invocation', 'independentPools',
              'applicationYieldInserted', 'unjoinedAtReturn', 'runtimeCost', 'interruption')
    return {**{key: row[key] for key in fields if key in row}, 'observation': file_identity(path)}


def signed_programme(artifact, native, output, component, projection, profile):
    output = fresh(output)
    before = {name: file_identity(path, 512 * 1024 * 1024) for name, path in native.items()}
    commands = Commands(ROOT, fresh(output / 'commands'), build_environment(output),
                        deadline_seconds=420, command_seconds=60)
    record = {'schemaVersion': 'latent.rust.combined-http.signed-witness.v1', 'status': 'incomplete',
        'component': component, 'compilerProjection': projection, 'nativeProducts': before,
        'full743Qualified': False, 'full689Qualified': False, 'physicalVerificationWorkBoundQualified': False,
        'normalRustBuilderRouteOpened': profile == WORKER_PROFILE}
    stage = 'new-neutral-packaging-and-signing'
    try:
        signed = output / 'signed'
        commands.run(stage, native['capsule_authoring'], 'demo-sign-neutral-resources', signed, artifact)
        original = {'component.wasm': component, 'build-observation.json': file_identity(artifact / 'build-observation.json')}
        record['signing'] = http.checked_signing(artifact, signed, original)
        with owned_cancellation() as cancellation, tempfile.TemporaryDirectory(prefix='lsf-rust-combined-') as temporary, \
                cleanup_owner(record) as cleanup:
            work = Path(temporary)
            for name in ('node', 'client', 'peer'):
                (work / name).mkdir(mode=0o700)
            peers, credentials, protected = {}, {}, []
            for tenant in http.TENANTS:
                directory = work / 'peer' / tenant
                directory.mkdir(mode=0o700)
                secret = ('Bearer ' + secrets.token_hex(32)).encode()
                protected.append(secret)
                credentials[tenant] = directory / 'authorization'
                credentials[tenant].write_bytes(secret)
                credentials[tenant].chmod(0o600)
                peers[tenant] = Peer(secret, maximum_seconds=300)
                cleanup.callback(peers[tenant].close)
            client = witness_client(native['latent'], work / 'client', cancellation,
                min(commands.deadline, time.monotonic() + 300), output / 'controls')
            record['observationLimits'] = {'invocationRpcTimeoutMillis': client.invocation_timeout_millis,
                                           'guestWallTimeLimitMillis': 5000, 'invocationRetries': 0}
            config = configure(work / 'node', signed, peers, credentials, profile=profile)
            record['configurationIdentity'] = file_identity(config)
            record['runtimeLimits'] = read_json(config)['providers']['activationRuntime']['limits']
            stage = 'start-local-experimental-diagnostic-node'
            node = connect(client, native['latentd'], work / 'node', config, 'examples', 1)
            cleanup.callback(node.close)
            record['startup'] = node.startup_record
            probe = Probe(node, before['latentd'])
            source = signed / http.SERVICE
            stage = 'publish-original-signed-component'
            published = client.call('release', 'publish-package', source / 'package',
                '--evidence', source / 'evidence/index.json', '--operation-id', 'rust-combined-publish',
                '--expected-generation', '0')
            require(published['outcomeKnown'] is True
                    and published['data']['release']['digest'] == component['sha256'],
                    'rust-combined-original-signed-publication')
            publication = published['data']['operation']['publication']['id']
            if profile == WORKER_PROFILE:
                from tools.java_http_release_preparation import prepare
                stage = 'prepare-admitted-worker-component'
                record['preparation'] = prepare(client, publication, 'examples', component['sha256'], output)
            manifest = client.directory / 'deployment.json'
            write_json(manifest, http.deployment(read_json(source / 'deployment.json'), 'examples'))
            target = deploy(client, manifest, publication)
            grants = grant(client, node, publication, peers['examples'])
            missing = [row for row in grants if row['capability'] != NATIVE]
            target = deploy(client, manifest, publication, generation=str(target['generation']), grants=missing)
            stage = 'deny-missing-native-grant-before-entry'
            snapshots = {tenant: peer.observation() for tenant, peer in peers.items()}
            origin = peers['examples'].origin('primary')
            endpoint = f"{origin['scheme']}://{origin['host']}:{origin['port']}"
            denied = finish_call(client, start_call(client, target, 'greeting', 'greet',
                ['thread-http|' + endpoint], 'rust-combined-native-denied'))
            record['nativeGrantCheck'] = {'exitCode': denied['exitCode'],
                'errorCode': (denied['response'].get('error') or {}).get('code'),
                'terminalState': denied['response']['data'].get('terminalState'),
                'consumption': denied['response']['data'].get('consumption')}
            require_denied_before_guest(denied)
            for tenant, peer in peers.items():
                peer.poll(0)
                require_zero_contact(snapshots[tenant], peer.observation())
            record['nativeGrantRefusal'] = {'invocation': denied,
                'retirement': http.retire(client, probe, target, output, 'native-denied', population=1)}
            target = deploy(client, manifest, publication, generation=str(target['generation']), grants=grants)
            stage = 'actual-signed-held-http-sibling-programme'
            record['witness'] = invoke(client, node, target, peers['examples'], probe, output, component['sha256'],
                                       measure=profile == WORKER_PROFILE)
            if profile == WORKER_PROFILE:
                stage = 'node-stop-with-both-worker-pools-pending'
                stopped = invoke(client, node, target, peers['examples'], probe, fresh(output / 'live-stop'),
                                 component['sha256'], drain=True, interruption='stop')
                details = output / 'rust-thread-http-live-stop.json'
                write_json(details, stopped)
                require(stopped['selectedRevision'] == record['witness']['selectedRevision'],
                        'rust-combined-live-stop-original-publication')
                record['liveStop'] = {'observation': file_identity(details), 'terminal': stopped['terminal'],
                                      'shutdown': stopped['shutdown'], 'selectedRevision': stopped['selectedRevision']}
                stage = 'restart-same-worker-publication'
                from tools.installed_smtp_rotation import pin_restart_endpoint
                pin_restart_endpoint(config, node.startup_record['endpoint'])
                record['restartConfigurationIdentity'] = file_identity(config)
                # The protected store keeps its clock lease across process exit.
                # Keep the original listeners draining throughout that interval.
                resume = time.monotonic() + 5
                while time.monotonic() < resume:
                    cancellation.check()
                    for peer in peers.values():
                        peer.poll(.01)
                previous = node
                node = connect(client, native['latentd'], work / 'node', config, 'examples', 2)
                cleanup.callback(node.close)
                require(node.reported_identity == previous.reported_identity
                        and node.startup_record['endpoint'] == previous.startup_record['endpoint']
                        and node.owner.process.pid != stopped['nodeShutdown']['processId'],
                        'rust-worker-http-restart-node-identity')
                probe = Probe(node, before['latentd'])
                record['restart'] = node.startup_record
                record['repreparation'] = prepare(client, publication, 'examples', component['sha256'],
                                                  fresh(output / 'reprepare'))
                stage = 'independent-worker-publication'
                other, second, record['foreignPreparation'] = install_foreign(
                    client, node, work, output, source, component['sha256'], publication, peers['foreign'])
                record['foreignRecovery'] = {}
                for case in ('cancel', 'drain', 'deadline', 'fresh'):
                    stage = 'signed-accepted-worker-' + case
                    directory = fresh(output / case)
                    record[case] = recorded_call(output, case, client, node, target, peers['examples'], probe, directory,
                                          component['sha256'], drain=case != 'fresh', fresh=case == 'fresh',
                                          interruption=case if case in ('cancel', 'deadline') else None, measure=True,
                                          population=2)
                    if case in ('cancel', 'deadline'):
                        stage = 'foreign-recovery-after-' + case
                        quiet = peers['examples'].observation()
                        record['foreignRecovery'][case] = recorded_call(output, stage,
                            other, node, second, peers['foreign'], probe, fresh(output / stage), component['sha256'],
                            measure=True, population=2, recovery=case)
                        peers['examples'].poll(0)
                        require_zero_contact(quiet, peers['examples'].observation())
                delete_all(other, [second['name']])
            stage = 'physical-retirement-and-node-shutdown'
            delete_all(client, [target['name']])
            record['afterDelete'] = sample(client, probe, 'rust-combined-after-delete', 0)
            stop(client, node)
            record['nodeShutdown'] = stopped_record(node)
            require(record['nodeShutdown']['reaped'] is True
                    and record['nodeShutdown']['record']['clean'] is True, 'rust-combined-clean-node-stop')
            record['peers'] = {}
            for tenant, peer in peers.items():
                observed = peer.close()
                public = json.dumps(observed, ensure_ascii=True).encode()
                require(all(secret not in public and secret.removeprefix(b'Bearer ') not in public
                            for secret in protected), 'rust-combined-no-peer-secret-retained')
                vectors = [row.get('vector') for row in observed['requests']]
                if tenant == 'examples':
                    if profile == WORKER_PROFILE:
                        require(len(vectors) == 20 and all(sorted(vectors[index:index+2]) ==
                                ['partial-body', 'pending-headers'] for index in (4, 6)),
                                'rust-combined-both-pools-stopped-or-cancelled-before-release')
                        check_exchanges(vectors[:4] + vectors[8:], 4)
                    else:
                        check_exchanges(vectors, 1)
                    record['acceptedPeerRequests'] = len(vectors)
                elif profile == WORKER_PROFILE:
                    check_exchanges(vectors, 2)
                    record['foreignPeerRequests'] = len(vectors)
                else:
                    require(vectors == [], 'rust-combined-foreign-peer-not-contacted')
                record['peers'][tenant] = http.check_peer_final(observed, vectors)
                write_json(output / (tenant + '-peer-final.json'), observed)
            cancellation.check()
        require(component == file_identity(artifact / 'component.wasm', 2 * 1024 * 1024)
                and before == {name: file_identity(path, 512 * 1024 * 1024) for name, path in native.items()}
                and time.monotonic() < commands.deadline, 'rust-combined-final-source-and-owner-identity')
        record.update(status='passed', actualSignedSiblingProgress=True, commands=commands.records)
        write_json(output / 'witness.json', record)
        return record
    except BaseException as error:
        if hasattr(error, 'startup_failure'):
            record['startupFailure'] = error.startup_failure
        record.update(status='failed', stage=stage, qualification=False, commands=commands.records)
        try:
            write_json(output / 'FAILED.json', record)
        except BaseException:
            pass
        raise
