"""Five finite signed calls of the authentic retained default ThreadPool guest.

This selects Rust40 explicitly. Source/compiler controls do not count as guest
progress; only the ordinary CLI result and physical retirement can pass here.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import json
import re
from pathlib import Path
import tempfile
import time

from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.phase3_resource_profile import ACTIVE_COUNTERS, integer
from tools.qualify_resource_tenants import stop_observation_peer
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import (RecordingClient, configure as configure_base, delete_all,
    deploy, finish_call, sample, selected_revision, start_call)
from tools.rust_capsule_project import ROOT, fresh, read_json, write_json
from tools.rust_thread_runtime_package import IMPORTS, PROFILE, RETAINED
from tools.sdk_provider_scenario import start_provider

SERVICE = 'ordinary-thread-inputs'
HOST = 'rust-thread-runtime-host'
CLOCK_HOST = 'rust-thread-clock-host'
LIMITS = {'tasks': 8, 'executors': 2, 'queuedWork': 8, 'waits': 16,
          'timers': 8, 'results': 8, 'nativeOwners': 8}
PROVIDERS = {
    IMPORTS[0]: ('rust-activation', 'activation-owned-v1',
        ['register', 'park', 'wake', 'settle', 'observe', 'timer-start', 'timer-next', 'timer-stop'], 'clock'),
    IMPORTS[1]: ('rust-native', 'conservative-native-total-starts-v1', ['start'], 'context'),
    IMPORTS[2]: ('clockMonotonic', 'activation-monotonic-v1', ['now-nanos'], 'clock'),
}
CASES = (('pools', 'pools-cold', 0, 'ordinary-default-pools:42'),
         ('pools', 'pools-hot', 0, 'ordinary-default-pools:42'),
         ('  ', 'declared-error', 3, 'Please enter a name.'),
         ('  Ada  ', 'after-error', 0, 'Hello, Ada!'),
         ('pools', 'pools-after-error', 0, 'ordinary-default-pools:42'))


def configure(settings, capsule, *, service='examples/' + SERVICE, runtime_limits=None):
    imports = capsule.get('imports')
    require(type(imports) is list and len(imports) == 3
            and all(type(row) is dict and set(row) == {'contract', 'optional'}
                    and row['optional'] is False for row in imports)
            and {row['contract'] for row in imports} == set(IMPORTS),
            'rust-thread-three-actual-component-imports')
    require(capsule['execution']['threading'] == 'cooperative'
            and capsule['execution']['limits']['memoryBytes'] == 32 * 1024 * 1024
            and capsule['execution']['limits']['wallTimeLimitMillis'] == 5000,
            'rust-thread-explicit-signed-qualification-envelope')
    require(settings['workers'] == {'runtime': 1, 'control': 1}
            and len(settings['cells']) == 1 and settings['cells'][0]['capacity'] == 1
            and settings['cells'][0]['queueCapacity'] == 2
            and settings['cells'][0]['maximumMemoryBytes'] >= 32 * 1024 * 1024,
            'rust-thread-original-one-cell-envelope')
    settings.setdefault('engine', {})['threadingProfile'] = PROFILE
    if runtime_limits is not None:
        # The timer matrix can retain over 1,024 observations before the
        # two deployment deletions. Use the existing developer test journal
        # so a fast writer cannot consume the last mutation slot.
        settings['audit'].update(records=4096, diskBytes=64 * 1024 * 1024)
    providers = settings['providers']
    require(len(providers['bindings']) == 1
            and not any(name in providers for name in ('activationRuntime', 'clockMonotonic', 'clockWall')),
            'rust-thread-unmodified-provider-base')
    providers['activationRuntime'] = {'identity': {'id': 'rust-activation', 'tenant': 'examples',
        'service': HOST, 'epoch': 1}, 'limits': dict(LIMITS if runtime_limits is None else runtime_limits), 'nativeThreads': True}
    for name in ('clockMonotonic',):
        providers[name] = {'identity': {'id': name, 'tenant': 'examples', 'service': CLOCK_HOST, 'epoch': 1}}
    for capability, (identity, _, _, _) in PROVIDERS.items():
        providers['bindings'].append({'name': identity, 'tenant': 'examples',
            'consumerService': service,
            'providerService': HOST if capability in IMPORTS[:2] else CLOCK_HOST,
            'contract': capability, 'providerBinding': identity + '-installed'})
    require(len(providers['bindings']) == 4, 'rust-thread-original-plus-three-bindings')
    return settings


def install(client, node, target, *, tenant='examples', subject='workflow-operator'):
    grants = []
    for capability, (identity, profile, operations, resource) in PROVIDERS.items():
        rows = [row for row in node.startup_record['providers'] if row['capability'] == capability
                and row['tenant'] == tenant]
        expected_service = HOST if capability in IMPORTS[:2] else CLOCK_HOST
        if tenant == 'foreign':
            identity += '-foreign'
            expected_service = 'foreign-runtime'
            require(len(rows) == 1 and rows[0]['id'] == identity, 'rust-thread-exact-independent-alias')
        require(len(rows) == 1 and rows[0]['service'] == expected_service
                and rows[0]['profile'] == profile and rows[0]['configurationEpoch'] == '1',
                'rust-thread-exact-installed-provider-descriptor')
        descriptor = rows[0]
        binding = client.directory / (identity + '-binding.json')
        write_json(binding, {'formatVersion': 1, 'tenant': tenant, 'capability': capability,
            'providerProfile': profile, 'configurationDigest': descriptor['configurationDigest'],
            'configurationEpoch': 1, 'restriction': {'operations': operations}})
        result = client.call('policy', '--kind', 'provider-binding', 'apply', '--id', identity + '-installed',
            '--file', binding, '--operation-id', 'install-' + identity, '--expected-generation', '0')
        require(result['outcomeKnown'] is True, 'rust-thread-known-installed-binding')
        policy = client.directory / (identity + '-policy.json')
        write_json(policy, {'formatVersion': 1, 'tenant': tenant, 'rules': [{
            'id': 'ordinary-rust', 'effect': 'allow',
            'principals': [{'kind': 'administrator', 'subject': subject}],
            'services': [target['service']], 'publications': [target['publication']],
            'capability': capability, 'operations': operations, 'resources': {'kind': resource},
            'ceiling': {'operations': 4096, 'inputBytes': 0, 'outputBytes': 32768, 'wallTimeMillis': 5000}}]})
        result = client.call('policy', 'apply', '--id', identity + '-allow', '--file', policy,
            '--operation-id', 'allow-' + identity, '--expected-generation', '0')
        require(result['outcomeKnown'] is True, 'rust-thread-known-explicit-policy')
        grants.append({'capability': capability, 'policy': identity + '-allow'})
    return grants


def idle(client, target):
    # A worker can still own the last allocation after the Store was recycled.
    # Sample the original deployment again without repeating the invocation.
    deadline = time.monotonic() + 5
    while True:
        usage = _retired_providers(client, target)
        counters = usage['counters']
        registered = integer(counters['broker_memory_registered'])
        released = integer(counters['broker_memory_released'])
        if registered == released:
            return usage
        require(released < registered and time.monotonic() < deadline,
                'rust-thread-pending-memory-release')
        time.sleep(0.025)


def _retired_providers(client, target):
    value = client.call('capability', 'list', '--deployment', target['name'], '--include-node-usage')['data']
    usage = value['nodeUsage']
    require(value['nextPageToken'] is None and type(usage) is dict and usage['scope'] == 'node'
            and usage['unavailable'] == [] and type(usage['counters']) is dict
            and set(ACTIVE_COUNTERS) <= usage['counters'].keys()
            and all(integer(count) == 0 for key, count in usage['counters'].items() if key.startswith('runtime_'))
            and all(integer(usage['counters'][name]) == 0 for name in ACTIVE_COUNTERS),
            'rust-thread-all-eighteen-original-provider-owners-retired')
    return usage


@contextmanager
def cleanup_owner(record):
    stack = ExitStack()
    try:
        yield stack
    except BaseException:
        try:
            stack.close()
        except BaseException:
            record['cleanupRefused'] = True
            record['originalFailurePreserved'] = True
        raise
    else:
        stack.close()


def run(artifact: Path, native: dict, output: Path, *, origin=RETAINED):
    output = fresh(output)
    component = file_identity(artifact / 'component.wasm', 2 * 1024 * 1024)
    require(component == origin.wrapped, 'rust-thread-exact-retained-component-not-caller-selected')
    projection = read_json(artifact / 'qualification-projection.json', 65536)
    require(projection['componentDigest'] == component['sha256']
            and projection['selectedHostProfile'] == PROFILE
            and projection['compilerSource'] == origin.source and projection['compilerRun'] == str(origin.run)
            and projection['applicationRecompiled'] is False,
            'rust-thread-explicit-original-compiler-projection')
    return _execute(artifact, native, output, component, projection, SERVICE, CASES)


FLUSH_CASES = (('flush-ok', 'flush-baseline', 0, 'flush pending'),
               ('flush-error', 'flush-interrupted', 4, 'unreachable-code'),
               ('flush-ok', 'foreign-after-flush', 0, 'flush pending'),
               ('flush-error', 'foreign-flush-interrupted', 4, 'unreachable-code'),
               ('flush-ok', 'original-after-flush', 0, 'flush pending'))
EXIT_CASES = tuple(case for kind in ('worker-panic', 'drop-panic', 'detached-panic') for case in (
    (kind, kind, 4, 'unreachable-code'),
    ('detached-ok', 'foreign-after-' + kind, 0, 'handle dropped'),
    ('detached-ok', 'original-after-' + kind, 0, 'handle dropped')))
HEAP_CASES = (('single-heap', 'worker-heap-baseline', 0, 'touched 4KiB blocks=4096'),
              ('shared-heap', 'worker-heap-exhaustion', 4, 'memory-exhausted'),
              ('single-heap', 'foreign-after-heap-exhaustion', 0, 'touched 4KiB blocks=4096'),
              ('single-heap', 'original-after-heap-exhaustion', 0, 'touched 4KiB blocks=4096'))
STACK_CASES = (('single-stack', 'worker-stack-baseline', 0, 'joined 16MiB stacks=1'),
               ('shared-stack', 'worker-stack-exhaustion', 4, 'memory-exhausted'),
               ('single-stack', 'foreign-after-stack-exhaustion', 0, 'joined 16MiB stacks=1'),
               ('single-stack', 'original-after-stack-exhaustion', 0, 'joined 16MiB stacks=1'))


def run_normal(artifact: Path, native: dict, output: Path, *, pool_result: str,
               scoped_result: str | None = None, guard_progress: str | None = None,
               contended_probes: dict | None = None, parked_capacity: dict | None = None,
               runtime_limits=None, programme=CASES, repeat_probes=(), drain_cases=()):
    """Exercise an assembled SDK package under the same signed retirement controls."""
    output = fresh(output)
    component = file_identity(artifact / 'component.wasm', 2 * 1024 * 1024)
    built = read_json(artifact / 'BUILD-COMPLETE.json', 64 * 1024)
    projection = read_json(artifact / 'rust-thread-component.json', 16 * 1024)
    source = read_json(artifact / 'package-source.json', 64 * 1024)
    name = source['name']
    require(isinstance(name, str) and re.fullmatch(r'[a-z][a-z0-9-]{0,62}', name)
            and read_json(artifact / 'capsule.json')['metadata']['name'] == 'examples/' + name,
            'rust-thread-normal-signed-service')
    require(built['packageAssembled'] is True
            and built['observationDigest'] == file_identity(artifact / 'build-observation.json')['sha256']
            and projection['componentDigest'] == component['sha256'] == built['componentDigest']
            and projection['originalCoreDigest'] == file_identity(artifact / 'raw-core.wasm', 1024 * 1024)['sha256']
            and projection['sourceDigest'] == built['sourceDigest']
            and file_identity(artifact / 'package/layers/component.wasm', 2 * 1024 * 1024) == component
            and {'compile', 'rust-thread-original', 'component', 'rust-thread-routing', 'validate',
                 'compatibility-final-wit', 'package', 'inspect'} <= {
                    step['stage'] for step in built['commands'] if step['exitCode'] == 0},
            'rust-thread-normal-authoring-materials')
    cases = tuple((argument, activation, code, pool_result if argument == 'pools' and code == 0 else result)
                  for argument, activation, code, result in programme)
    if guard_progress is not None:
        cases += (('guard-progress', 'guard-release-sibling-progress', 0, guard_progress),)
    if contended_probes:
        cases += tuple((kind, kind + '-sibling-progress', 0, result) for kind, result in contended_probes.items())
        cases += tuple((kind, owner + '-' + kind, 0, contended_probes[kind])
                       for kind in repeat_probes for owner in ('foreign', 'fresh'))
    cases += drain_cases
    if parked_capacity:
        cases += (('sequential-starts', 'sequential-bounded-starts', 0, 'sequential-starts-refusal'),
                  ('sequential-starts', 'sequential-fresh-starts', 0, 'sequential-starts-refusal'),
                  ('park-empty', 'park-empty', 0, parked_capacity['park-empty']),
                  ('park-held', 'park-held', 0, parked_capacity['park-held']),
                  ('park-fresh', 'park-fresh', 0, parked_capacity['park-empty']))
        cases += HEAP_CASES + STACK_CASES + EXIT_CASES
    if scoped_result is not None:
        cases += (('scoped', 'scoped-borrowed-workers', 0, scoped_result),
                  ('scoped', 'scoped-borrowed-workers-fresh', 0, scoped_result))
        cases += (('handoff', 'handoff-original', 0, 'root=71, worker=93, initial=0'),
                  ('trap-with-worker', 'trap-parent', 4, 'unreachable-code'),
                  ('handoff', 'foreign-after-trap', 0, 'root=71, worker=93, initial=0'),
                  ('pools', 'foreign-default-pools', 0, pool_result),
                  ('trap-with-worker', 'foreign-trap', 4, 'unreachable-code'),
                  ('handoff', 'original-after-trap', 0, 'root=71, worker=93, initial=0'))
    return _execute(artifact, native, output, component, projection, name, cases, runtime_limits=runtime_limits,
                    tenant_recovery=any(key.startswith('foreign-') for _, key, _, _ in cases),
                    compare_workers=scoped_result is not None)


def matches_invocation(row, code, result):
    if row['exitCode'] != code:
        return False
    if code == 0 and result == 'sequential-starts-refusal':
        values = row['decoded']
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], dict):
            return False
        observed = re.fullmatch(r'joined=([1-9][0-9]*), refused=WouldBlock, retry=WouldBlock', values[0].get('ok', ''))
        return observed is not None and 0 < int(observed[1]) < LIMITS['nativeOwners']
    if code == 4:
        response = row['response']
        error = response.get('error') or {}
        if result == 'memory-exhausted':
            return (row['decoded'] is None and response['category'] == 'platform-failure'
                    and error.get('code') == 'resource-exhausted' and error.get('details') == [
                        {'kind': 'activation.memory-exhausted', 'fields': {'dimension': 'memory-bytes'}}])
        return (row['decoded'] is None and response['category'] == 'platform-failure'
                and response['data']['terminalState'] == 'guest_trap' and error.get('code') == 'guest-trap'
                and [item['fields'] for item in error.get('details', [])
                     if item['kind'] == 'activation.guest-trap-kind'] == [{'kind': result}])
    return code in (0, 3) and row['decoded'] == [{'err' if code else 'ok': result}]


def _execute(artifact, native, output, component, projection, service, cases, *, runtime_limits=None,
             tenant_recovery=False, compare_workers=False):
    before = {name: file_identity(path) for name, path in native.items()}
    commands = Commands(ROOT, fresh(output / 'commands'), build_environment(output),
                        deadline_seconds=300, command_seconds=60)
    record = {'schemaVersion': 'latent.rust.thread-runtime.node.v1', 'status': 'incomplete',
              'native': before, 'component': component, 'projection': projection,
              'full743Qualified': False, 'checkpointQualified': False, 'privateGraphRuntimeQualified': False}
    stage, primary = 'normal-single-component-signing', False
    try:
        signed = output / 'signed'
        signing = 'demo-sign-neutral-resources' if tenant_recovery else 'demo-sign'
        commands.run(stage, native['capsule_authoring'], signing, signed, artifact)
        releases = read_json(signed / 'release-set.json')['releases']
        require(len(releases) == 1 and releases[0]['componentDigest'] == component['sha256'],
                'rust-thread-one-retained-component-signature')
        with owned_cancellation() as cancellation, tempfile.TemporaryDirectory(prefix='lsf-rust-thread-runtime-') as temporary, \
                cleanup_owner(record) as cleanup:
            work = Path(temporary)
            for name in ('client', 'node', 'peer'):
                (work / name).mkdir(mode=0o700)
            client = RecordingClient(native['latent'], work / 'client', cancellation,
                min(commands.deadline, time.monotonic() + 240), evidence=output / 'controls')
            peer, port = start_provider(client, work / 'peer', maximum_seconds=240)
            cleanup.callback(peer.close)
            config, settings = configure_base(work / 'node', signed, port, language='rust')
            configure(settings, read_json(artifact / 'capsule.json'), service=service if tenant_recovery else 'examples/' + service,
                      runtime_limits=runtime_limits)
            if tenant_recovery:
                from tools import rust_thread_tenant_recovery as recovery
                recovery.configure(settings, service, PROVIDERS, IMPORTS)
            config.write_bytes((json.dumps(settings, sort_keys=True, separators=(',', ':')) + '\n').encode())
            record['configuration'] = {key: value for key, value in settings.items() if key != 'credentials'}
            stage = 'normal-selected-rust40-node'
            node = connect(client, native['latentd'], work / 'node', config, 'examples', 0)
            cleanup.callback(node.close)
            record['startup'] = node.startup_record
            probe = Probe(node, before['latentd'])
            source = signed / service
            published = client.call('release', 'publish-package', source / 'package',
                '--evidence', source / 'evidence/index.json', '--operation-id', 'rust-thread-publish',
                '--expected-generation', '0')
            require(published['outcomeKnown'] is True and published['data']['release']['digest'] == component['sha256'],
                    'rust-thread-original-signed-component-publication')
            publication = published['data']['operation']['publication']['id']
            deployment = source / 'deployment.json'
            if tenant_recovery:
                deployment = recovery.scoped(client, source, service, 'examples')
            target = deploy(client, deployment, publication)
            grants = install(client, node, target)
            target = deploy(client, deployment, publication,
                            generation=str(target['generation']), grants=grants)
            owners = {'examples': (client, target)}
            if tenant_recovery:
                stage = 'independent-worker-grants'
                other, foreign, record['tenantRecovery'] = recovery.publish(
                    client, node, work, output, source, component, target, install, IMPORTS[1])
                owners['foreign'] = (other, foreign)
            revisions = {tenant: selected_revision(*owner) for tenant, owner in owners.items()}
            if tenant_recovery:
                counters = idle(client, target)['counters']
            record['programme'] = []
            for argument, activation, code, result in cases:
                stage = 'ordinary-default-threadpool-' + activation
                tenant = 'foreign' if tenant_recovery and activation.startswith('foreign-') else 'examples'
                caller, selected = owners[tenant]
                revision = revisions[tenant]
                if tenant_recovery and argument in ('park-empty', 'park-held', 'park-fresh'):
                    row, measurement = recovery.while_parked(
                        client, selected, probe, argument, owners['foreign'], revisions['foreign'])
                    record.setdefault('parkedWorkers', {})[argument] = measurement
                else:
                    row = finish_call(caller, start_call(caller, selected, 'greeting', 'greet', [argument], activation))
                write_json(output / ('invocation-' + activation + '.json'), row)
                require(row['processReaped'] is True and row['response']['outcomeKnown'] is True
                        and row['response']['requestDispatched'] is True
                        and row['response']['data']['resolvedRevision'] == revision
                        and revision['releaseDigest'] == component['sha256'],
                        'rust-thread-reaped-known-current-signed-invocation')
                matched = matches_invocation(row, code, result)
                if not matched:
                    from tools.capsule_invocation_diagnostics import capture
                    if tenant_recovery:
                        settled = idle(caller, selected)['counters']
                        record['unexpectedCallCost'] = recovery.retired_cost(
                            counters, settled, grouped=argument == 'park-held')
                    capture(caller, row)
                require(matched, 'rust-thread-exact-original-default-pool-or-error-result')
                consumption = row['response']['data']['consumption']
                require(0 < integer(consumption['cpuFuel']) <= 100000000
                        and 0 < integer(consumption['peakMemoryBytes']) <= 32 * 1024 * 1024
                        and all(integer(consumption[name]) == 0 for name in ('outboundRequests',
                            'stateReadBytes', 'stateWriteBytes', 'blobReadBytes', 'blobWriteBytes',
                            'logBytes', 'effectCount', 'childCalls')), 'rust-thread-finite-owned-runtime-only')
                retirement = {'physical': sample(client, probe, 'after-' + activation, len(owners)),
                              'providerUsage': idle(caller, selected)}
                write_json(output / ('retirement-' + activation + '.json'), retirement)
                record['programme'].append({'activation': activation, 'argument': argument, 'tenant': tenant,
                    'typedResult': row['decoded'], 'physicalRetirementObserved': True})
                if tenant_recovery:
                    settled = retirement['providerUsage']['counters']
                    cost = recovery.retired_cost(counters, settled, grouped=argument == 'park-held')
                    counters = settled
                    metrics = retirement['physical']['os']['metrics']
                    record['programme'][-1]['cost'] = {
                        **cost, 'guestPeakBytes': integer(consumption['peakMemoryBytes']),
                        'cpuFuel': integer(consumption['cpuFuel']), 'clientNanos': int(row['elapsedNanos']),
                        'retiredNodeRssBytes': metrics['rssBytes'], 'retiredNodeThreads': metrics['threads']}
                if argument in ('park-empty', 'park-held', 'park-fresh'):
                    record['programme'][-1]['peakMemoryBytes'] = integer(consumption['peakMemoryBytes'])
                if argument in ('single-heap', 'shared-heap', 'single-stack', 'shared-stack'):
                    require(integer(consumption['peakMemoryBytes']) >= 16 * 1024 * 1024,
                            'rust-worker-first-allocation-charged')
                if result == 'memory-exhausted':
                    record['programme'][-1]['exhaustedDimension'] = 'memory-bytes'
                elif code == 4:
                    record['programme'][-1]['guestTrapKind'] = result
            parked = {row['argument']: row['peakMemoryBytes'] for row in record['programme'] if 'peakMemoryBytes' in row}
            if parked:
                starts = [row['typedResult'] for row in record['programme'] if row['argument'] == 'sequential-starts']
                require(len(starts) == 2 and starts[0] == starts[1], 'rust-fresh-store-restores-native-starts')
                require(parked['park-held'] > max(parked['park-empty'], parked['park-fresh']),
                        'rust-parked-capture-charged-to-original-memory')
            if tenant_recovery:
                write_json(output / 'worker-costs.json', record['programme'])
                if compare_workers:
                    recovery.compare_workers(record['programme'])
                delete_all(other, [foreign['name']])
                other.node = None
                record['tenantRecovery']['cliCalls'] = other.calls
                require(other.calls <= 64, 'rust-thread-foreign-control-budget')
            delete_all(client, [target['name']])
            record['afterDeletes'] = sample(client, probe, 'rust-thread-after-deletes', 0)
            stop(client, node)
            record['nodeShutdown'] = stopped_record(node)
            record['peerShutdown'] = stop_observation_peer(peer)
            cancellation.check()
        require(before == {name: file_identity(path) for name, path in native.items()}
                and component == file_identity(artifact / 'component.wasm', 2 * 1024 * 1024)
                and client.calls <= 192 and time.monotonic() < commands.deadline,
                'rust-thread-final-native-component-and-deadline')
        pools_completed = any(argument == 'pools' and code == 0 for argument, _, code, _ in cases)
        record.update(status='passed', cliCalls=client.calls, commands=commands.records,
                      actualDefaultThreadPoolProgress=pools_completed, independentQueuesProgress=pools_completed)
        write_json(output / 'qualified.json', record)
        return record
    except BaseException:
        primary = True
        record.update(status='failed', stage=stage, qualification=False)
        raise
    finally:
        if primary:
            try:
                write_json(output / 'FAILED.json', record)
            except BaseException:
                pass
