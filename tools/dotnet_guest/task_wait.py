"""Exact private CoreLib derivation for joined, stackful WASI Task waits."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from pathlib import Path
import xml.etree.ElementTree as XML

from tools.build_observation import file_identity
from tools.dotnet_guest import async_exports, http_errors, runtime
from tools.rust_capsule_project import digest, inventory, read_file, snapshot, write_json

PROFILE = 'dotnet-stackful-task-wait-v1'
PATCH = 'latent.dotnet.stackful-task-wait.v1'
SOURCE = 'sha256:29e4bd3f70bfb0e0ea00fb2511e28ee9832b56caf9ddb5cd60906fe3bcaad735'
MAX_ASSEMBLY = 8 * 1024 * 1024
METHOD = 'System.Boolean System.Threading.Tasks.Task::InternalWaitCore(System.Int32,System.Threading.CancellationToken)'
FINITE_OBSERVATION = 'actual-task-and-token-before-caller-context-restore'
BODY_IDENTITIES = {
    'originalWaitBodyDigest': 'sha256:9b5bc35a1a68b80111c7eddc9cbc0903e6062d4e5e3b8f84e8f359445dd6e875',
    'originalLoopBodyDigest': 'sha256:1631857d71d2e5ecca2e22c95a6421aaecf016d9cba018412388b2d1c6646e19',
    'originalDispatchBodyDigest': 'sha256:05e0128b899121d13842a4c76993d2becaaebe2e57ecff53f1ea750ba39ba629',
    'originalContextBodyDigest': 'sha256:865b97bff2c7df2a4ce36e8b802dc2a98f5865dbaf6119def4e85d21288afa29',
    'originalContextRestoreBodyDigest': 'sha256:d55f695b66f4e330e22b6e1d3aae2ce29c4d1ce059cf9c7a7b4afc0da9dc837a',
}


def source_path(packages: Path) -> Path:
    return packages / http_errors.PACKAGE / 'native-hidden/System.Private.CoreLib.dll'


def original(path: Path) -> dict:
    value = file_identity(path, 'task-wait-original-corelib', MAX_ASSEMBLY)
    if value['digest'] != SOURCE or value['size'] != 5694976:
        raise ValueError('task-wait-unsupported-CoreLib-preimage')
    return value


def selected(declared: list[str], bridge: dict | None) -> bool:
    # The activation adapter owns Task/timer progress independently of HTTP.
    # Requiring a network declaration here would turn ordinary Task.Run joins
    # into an unnecessary application effect. The authenticated async root and
    # explicit clock/activation authorities remain mandatory.
    if not {runtime.CLOCK, runtime.ACTIVATION} <= set(declared) or bridge is None:
        return False
    if (bridge.get('profile') != async_exports.PROFILE or type(bridge.get('exports')) is not int
            or not 1 <= bridge['exports'] <= 64):
        raise ValueError('task-wait-authenticated-async-root-required')
    return True


def validate_receipt(value: dict, *, finite: bool = False, managed: bool = False, aggregate: bool = False) -> None:
    if (type(finite) is not bool or type(managed) is not bool or type(aggregate) is not bool
            or (managed and not finite) or (aggregate and not managed)):
        raise ValueError('task-wait-finite-selection')
    fixed = {'patch': PATCH, 'sourceDigest': SOURCE, 'cecilDigest': http_errors.CECIL_DIGEST,
        'method': METHOD, **BODY_IDENTITIES, 'maximumNestedWaits': 32,
        'finiteAndCancellableWaits': 'original-unsupported', 'completion': 'actual-task-only',
        'exceptionPropagation': 'original-TaskAwaiter', 'nestedTaskIdentity': 'save-restore-finally',
        'defaultClientComponentQualified': False, 'completeOriginalWaitRemainderPreserved': True,
        'callerContexts': 'original-RunInternal-Default', 'contextNotifications': 'original-runtime',
        'generatedHelperCount': 9, 'contextCallback': 'same-CoreLib-ContextCallback(object)',
        'timerDriver': 'TimerQueue.SetNextTimer-only', 'timerDriverIdle': 'Timer.ActiveCount==0',
        'timerDriverCancellation': 'original-CancellationTokenSource-CancelAndDispose',
        'timerDriverIdentity': 'original-task-reference-and-epoch',
        'timerDriverCallbacks': 'original-queued-user-callbacks-preserved',
        'timerDriverScheduledToFire': 'untouched', 'timerDriverCacheCleanup': False,
        'timerDriverModifiedOriginalMethods': 3,
        'timerDriverRegistrationContext': 'no-new-capture-original-flow-restored',
        'zeroCacheLifetime': 'CheckPollables-original-Poll-call-only', 'zeroCacheDetach': 'before-original-Poll',
        'zeroCacheDispose': 'original-owned-Pollable-finally', 'zeroCacheForeignHolders': 'untouched',
        'zeroCacheModifiedOriginalMethods': 1}
    if finite:
        fixed.update(finiteAndCancellableWaits='original-Task-WhenAny-Delay', generatedHelperCount=10,
            finiteWaitCleanup='private-linked-source-cancel-dispose-finally',
            zeroTimeout='query-only-before-cancellation', waitCancellation='original-token-only',
            publicWaitValidationAndExceptions='unchanged')
    if managed:
        from tools.dotnet_guest.managed_work import validate_rewrite
        validate_rewrite(value.get('managedAcceptedWork'))
        prefetched = value['managedAcceptedWork']['patch'] in (
            'latent.dotnet.managed-accepted-work.v3', 'latent.dotnet.managed-accepted-work.v4',
            'latent.dotnet.managed-accepted-work.v5', 'latent.dotnet.managed-accepted-work.v6',
            'latent.dotnet.managed-accepted-work.v7', 'latent.dotnet.managed-accepted-work.v8',
            'latent.dotnet.managed-accepted-work.v9', 'latent.dotnet.managed-accepted-work.v10',
            'latent.dotnet.managed-accepted-work.v11', 'latent.dotnet.managed-accepted-work.v12',
            'latent.dotnet.managed-accepted-work.v13', 'latent.dotnet.managed-accepted-work.v14',
            'latent.dotnet.managed-accepted-work.v15', 'latent.dotnet.managed-accepted-work.v16',
            'latent.dotnet.managed-accepted-work.v17', 'latent.dotnet.managed-accepted-work.v18', 'latent.dotnet.managed-accepted-work.v19',
            'latent.dotnet.managed-accepted-work.v20')
        timers = prefetched or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v2'
        acquire_poll = value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v20'
        local_slots = acquire_poll or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v19'
        spin = local_slots or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v18'
        lazy_tables = spin or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v17'
        fault_holder = lazy_tables or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v16'
        inline_primary = fault_holder or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v15'
        inline_pop = inline_primary or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v14'
        reset_dispatch = inline_pop or value['managedAcceptedWork']['patch'] == 'latent.dotnet.managed-accepted-work.v13'
        fixed.update(generatedHelperCount=(91 if timers else 77) + int(prefetched) + 9*int(reset_dispatch) + 2*int(inline_pop) + int(inline_primary) + 3*int(fault_holder) + int(lazy_tables) + int(spin) + 5*int(local_slots) + int(acquire_poll),
            unchangedOriginalMethods=(44719 - int(inline_pop) - 3*int(fault_holder) - int(spin) - 5*int(local_slots) - 5*int(acquire_poll)) if timers else 44723,
            managedAcceptedWork=value['managedAcceptedWork'])
    if aggregate:
        from tools.dotnet_guest import aggregate_task_wait
        from tools.dotnet_guest.managed_work import (
            TIMER_REWRITE_RECEIPT, PREFETCH_REWRITE_RECEIPT, QUEUE_FENCE_REWRITE_RECEIPT,
            QUEUE_WITNESS_REWRITE_RECEIPT, PROVISIONAL_RESERVATION_REWRITE_RECEIPT,
            RESULT_TRANSITION_REWRITE_RECEIPT, TIMER_RESERVATION_REWRITE_RECEIPT, REQUIRED_RESULT_REWRITE_RECEIPT,
            NATIVE_STARTUP_REWRITE_RECEIPT, TASK_IDENTITY_REWRITE_RECEIPT, MULTIPLE_UNWRAP_REWRITE_RECEIPT,
            DISPATCH_RESET_REWRITE_RECEIPT, INLINE_POP_REWRITE_RECEIPT, INLINE_PRIMARY_REWRITE_RECEIPT,
            FAULT_HOLDER_REWRITE_RECEIPT, LAZY_TABLE_REWRITE_RECEIPT, SPIN_REWRITE_RECEIPT, THREAD_LOCAL_REWRITE_RECEIPT, ACQUIRE_REWRITE_RECEIPT)
        aggregate_task_wait.validate(value.get('aggregateTaskWait'))
        expected_managed = (ACQUIRE_REWRITE_RECEIPT if acquire_poll else THREAD_LOCAL_REWRITE_RECEIPT if local_slots else SPIN_REWRITE_RECEIPT if spin else LAZY_TABLE_REWRITE_RECEIPT if lazy_tables else FAULT_HOLDER_REWRITE_RECEIPT if fault_holder
            else INLINE_PRIMARY_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == INLINE_PRIMARY_REWRITE_RECEIPT['patch']
            else INLINE_POP_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == INLINE_POP_REWRITE_RECEIPT['patch']
            else DISPATCH_RESET_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == DISPATCH_RESET_REWRITE_RECEIPT['patch']
            else MULTIPLE_UNWRAP_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == MULTIPLE_UNWRAP_REWRITE_RECEIPT['patch']
            else TASK_IDENTITY_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == TASK_IDENTITY_REWRITE_RECEIPT['patch']
            else NATIVE_STARTUP_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == NATIVE_STARTUP_REWRITE_RECEIPT['patch']
            else REQUIRED_RESULT_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == REQUIRED_RESULT_REWRITE_RECEIPT['patch']
            else TIMER_RESERVATION_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == TIMER_RESERVATION_REWRITE_RECEIPT['patch']
            else RESULT_TRANSITION_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == RESULT_TRANSITION_REWRITE_RECEIPT['patch']
            else PROVISIONAL_RESERVATION_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == PROVISIONAL_RESERVATION_REWRITE_RECEIPT['patch']
            else QUEUE_WITNESS_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == QUEUE_WITNESS_REWRITE_RECEIPT['patch']
            else QUEUE_FENCE_REWRITE_RECEIPT
            if value['managedAcceptedWork']['patch'] == QUEUE_FENCE_REWRITE_RECEIPT['patch']
            else PREFETCH_REWRITE_RECEIPT if prefetched else TIMER_REWRITE_RECEIPT)
        if (not aggregate_task_wait.exact(value['managedAcceptedWork'], expected_managed)
                or type(value.get('outputDigest')) is not str
                or re.fullmatch(r'sha256:[0-9a-f]{64}', value['outputDigest']) is None):
            raise ValueError('task-wait-aggregate-managed-and-output-identities')
        socket_apm = 'managedSocketApm' in value
        if socket_apm:
            fixed['managedSocketApm'] = 'original-TaskToAsyncResult-Begin'
        monitor_wait = value['aggregateTaskWait']['patch'] in (
            aggregate_task_wait.MONITOR_WAIT_EXPECTED['patch'], aggregate_task_wait.TIMED_EVENT_EXPECTED['patch'])
        wait_any = monitor_wait or value['aggregateTaskWait']['patch'] == aggregate_task_wait.WAIT_ANY_CLEANUP_EXPECTED['patch']
        event_context = wait_any or value['aggregateTaskWait']['patch'] == aggregate_task_wait.EVENT_CONTEXT_EXPECTED['patch']
        event_wait = event_context or value['aggregateTaskWait']['patch'] == aggregate_task_wait.EVENT_WAIT_EXPECTED['patch']
        fixed.update(generatedHelperCount=95 + int(prefetched) + 9*int(reset_dispatch) + 2*int(inline_pop) + int(inline_primary) + 3*int(fault_holder) + int(lazy_tables) + int(spin) + 5*int(local_slots) + int(acquire_poll) + 4*int(event_context) + 2*int(monitor_wait),
            unchangedOriginalMethods=44709 - int(socket_apm) - int(inline_pop) - 2*int(event_wait) - 3*int(fault_holder) - int(wait_any) - 4*int(monitor_wait) - int(spin) - 5*int(local_slots) - 5*int(acquire_poll),
            timerDriverScheduledToFire='positive-batch-detachment-before-original-enumerator',
            aggregateTaskWait=value['aggregateTaskWait'])
    if 'finiteWaitObservation' in value:
        if not finite:
            raise ValueError('task-wait-rewrite-receipt')
        fixed['finiteWaitObservation'] = FINITE_OBSERVATION
        fixed['generatedHelperCount'] += 1
    bodies = value.get('timerDriverOriginalBodies')
    cache_bodies = value.get('zeroCacheOriginalBodies')
    if aggregate and (not aggregate_task_wait.exact(bodies, aggregate_task_wait.TIMER_BODIES)
            or not aggregate_task_wait.exact(cache_bodies, aggregate_task_wait.ZERO_CACHE_BODIES)):
        raise ValueError('task-wait-aggregate-original-driver-identities')
    body_names = {'System.Void System.Threading.TimerQueue::SetNextTimer(System.Int64,System.Int64)',
        'System.Void System.Threading.TimerQueue::TimerHandler(System.Object)',
        'System.Void System.Threading.TimerQueue::DeleteTimer(System.Threading.TimerQueueTimer)'}
    if (set(value) != set(fixed) | {'outputDigest', 'unchangedOriginalMethods', 'timerDriverOriginalBodies', 'zeroCacheOriginalBodies'}
            or any(type(value.get(key)) is not type(expected) or value[key] != expected for key, expected in fixed.items())
            or type(bodies) is not dict or set(bodies) != body_names
            or any(type(item) is not str or re.fullmatch('[0-9a-f]{64}', item) is None for item in bodies.values())
            or type(cache_bodies) is not dict or set(cache_bodies) != {
                'System.Void System.Threading.WasiEventLoop::CheckPollables(System.Object)'}
            or any(type(item) is not str or re.fullmatch('[0-9a-f]{64}', item) is None for item in cache_bodies.values())
            or type(value['unchangedOriginalMethods']) is not int
            or not 10000 <= value['unchangedOriginalMethods'] <= 65536):
        raise ValueError('task-wait-rewrite-receipt')


def validate_current_receipt(value: dict, *, finite: bool = False,
                             managed: bool = False, aggregate: bool = False,
                             require_finite_observation: bool = False) -> None:
    """Validate current producers; historical inspection may omit the finite observation requirement."""
    validate_receipt(value, finite=finite, managed=managed, aggregate=aggregate)
    if type(require_finite_observation) is not bool:
        raise ValueError('task-wait-finite-observation-selection')
    if finite and require_finite_observation and value.get('finiteWaitObservation') != FINITE_OBSERVATION:
        raise ValueError('task-wait-current-finite-observation-required')
    if managed and value['managedAcceptedWork']['patch'] not in (
            'latent.dotnet.managed-accepted-work.v16', 'latent.dotnet.managed-accepted-work.v17',
            'latent.dotnet.managed-accepted-work.v18', 'latent.dotnet.managed-accepted-work.v19',
            'latent.dotnet.managed-accepted-work.v20'):
        raise ValueError('task-wait-current-managed-readiness-required')
    if aggregate:
        from tools.dotnet_guest import aggregate_task_wait
        if value['aggregateTaskWait']['patch'] not in (
                aggregate_task_wait.PREFETCH_POLL_EXPECTED['patch'], aggregate_task_wait.WAIT_ANY_CLEANUP_EXPECTED['patch'],
                aggregate_task_wait.MONITOR_WAIT_EXPECTED['patch'], aggregate_task_wait.TIMED_EVENT_EXPECTED['patch']):
            raise ValueError('task-wait-current-prefetched-poll-required')


@dataclass
class Port:
    source: Path
    original: Path
    assembly: Path
    retained: Path
    targets: Path
    references: Path
    identity: dict
    source_identity: bytes
    targets_identity: bytes
    evidence: dict

    def validated_helper_count(self) -> int:
        self.recheck()
        fields = {'profile', 'frameworkInput', 'tool', 'derived', 'sourceCaptureDigest',
            'targetsDigest', 'nativeAotReferenceBinding', 'selection'}
        finite = self.evidence.get('finiteAndCancellableWaits') == 'original-Task-WhenAny-Delay'
        managed = 'managedAcceptedWork' in self.evidence
        validate_current_receipt({key: value for key, value in self.evidence.items() if key not in fields},
            finite=finite, managed=managed, aggregate='aggregateTaskWait' in self.evidence,
            require_finite_observation=True)
        declarations = (runtime.CLOCK, runtime.ACTIVATION, runtime.WALL, runtime.RANDOM) if finite else (runtime.CLOCK, runtime.ACTIVATION)
        if (self.evidence['derived'] != self.identity or self.evidence['outputDigest'] != self.identity['digest']
                or self.evidence['selection']['requiredDeclarations'] != sorted(declarations)):
            raise ValueError('task-wait-authenticated-helper-count')
        return self.evidence['generatedHelperCount']

    def recheck(self) -> None:
        original(self.original)
        if inventory(snapshot(self.source)) != self.source_identity or read_file(self.targets, http_errors.MAX_RECEIPT) != self.targets_identity:
            raise ValueError('task-wait-captured-source-or-target-changed')
        if any(file_identity(path, 'task-wait-derived-corelib', MAX_ASSEMBLY) != self.identity for path in (self.assembly, self.retained)):
            raise ValueError('task-wait-derived-CoreLib-changed')

    def finish(self, project: Path, evidence: Path, *, corelib_port=None) -> dict:
        self.recheck()
        selected = self.assembly
        if corelib_port is not None:
            from tools.dotnet_guest.closed_filesystem import Port as ClosedFilesystemPort
            if type(corelib_port) is not ClosedFilesystemPort:
                raise ValueError('task-wait-authenticated-final-corelib-required')
            selected = corelib_port.final_for(self)
        references = read_file(self.references, http_errors.MAX_RECEIPT).decode('utf-8-sig').splitlines()
        if (not 1 <= len(references) <= 512 or references.count(str(self.assembly)) != 1
                or any(Path(path).name == 'System.Private.CoreLib.dll' and path != str(self.assembly) for path in references)):
            raise ValueError('task-wait-reference-binding')
        responses = list((project / 'obj').rglob('*.rsp'))
        if len(responses) > 64:
            raise ValueError('task-wait-response-file-count')
        matched, total = [], 0
        for path in responses:
            body = read_file(path, http_errors.MAX_RSP)
            total += len(body)
            if total > 4 * http_errors.MAX_RSP:
                raise ValueError('task-wait-response-file-bytes')
            found = [line[3:] for line in body.decode('utf-8-sig').splitlines()
                if line.startswith('-r:') and Path(line[3:].strip('"')).name == 'System.Private.CoreLib.dll']
            if found:
                if found != [str(selected)]:
                    raise ValueError('task-wait-native-aot-reference-drift')
                matched.append({'digest': digest(body), 'size': len(body)})
        if len(matched) != 1:
            raise ValueError('task-wait-native-aot-reference-not-observed')
        result = {**self.evidence, 'nativeAotReferenceBinding': {
            'referenceListDigest': digest(read_file(self.references, http_errors.MAX_RECEIPT)), 'responseFiles': matched}}
        if corelib_port is not None:
            result['nativeAotReferenceBinding']['finalCoreLibDerivation'] = {
                'profile': corelib_port.evidence['profile'], 'intermediateDigest': self.identity['digest'],
                'selectedDigest': corelib_port.identity['digest']}
        write_json(evidence / 'task-wait-port.json', result)
        return result


def prepare(sdk: Path, tools: Path, packages: Path, dotnet: Path, declared: list[str], bridge: dict | None,
            project: Path, output: Path, evidence: Path, run, *, protect_inputs=None, managed: bool = False) -> Port | None:
    if type(managed) is not bool:
        raise ValueError('task-wait-managed-selection')
    if not selected(declared, bridge):
        return None
    finite = {runtime.CLOCK, runtime.ACTIVATION, runtime.WALL, runtime.RANDOM} <= set(declared)
    if managed and not finite:
        raise ValueError('task-wait-managed-authority-selection')
    tool = http_errors.verify_installed(sdk, tools)
    source = source_path(packages)
    source_identity = original(source)
    owned = output / 'task-wait-port'
    owned.mkdir(mode=0o700)
    assembly, targets, receipt = owned / 'System.Private.CoreLib.dll', owned / 'TaskWait.targets', owned / 'rewrite.json'
    captured = inventory(snapshot(sdk / 'tools/http-errors'))
    target = read_file(sdk / 'tools/http-errors/TaskWait.targets', http_errors.MAX_RECEIPT)
    targets.write_bytes(target)
    socket_apm = managed and {runtime.STREAM, runtime.NONBLOCKING} <= set(declared)
    selector = '--aggregate-task-wait' if managed else '--finite-task-wait' if finite else '--task-wait'
    run('task-wait-rewrite', dotnet, tools / 'http-errors/HttpErrors.dll',
        '--managed-socket-task-wait' if socket_apm else selector, source, assembly, receipt)
    result = json.loads(read_file(receipt, http_errors.MAX_RECEIPT))
    if socket_apm != ('managedSocketApm' in result):
        raise ValueError('task-wait-managed-socket-APM-selection')
    if managed:
        from tools.dotnet_guest import aggregate_task_wait
        if result.get('aggregateTaskWait', {}).get('patch') != aggregate_task_wait.TIMED_EVENT_EXPECTED['patch']:
            raise ValueError('task-wait-current-finite-event-required')
    validate_current_receipt(result, finite=finite, managed=managed, aggregate=managed,
                             require_finite_observation=True)
    identity = file_identity(assembly, 'task-wait-derived-corelib', MAX_ASSEMBLY)
    if identity['digest'] != result['outputDigest']:
        raise ValueError('task-wait-rewrite-output-drift')
    retained = evidence / 'derived-task-wait-System.Private.CoreLib.dll'
    with retained.open('xb') as stream:
        stream.write(read_file(assembly, MAX_ASSEMBLY))
    if protect_inputs is not None:
        protect_inputs(assembly, targets)
    references = owned / 'native-aot-references.txt'
    document = XML.fromstring(read_file(project / 'Capsule.csproj', http_errors.MAX_RECEIPT))
    properties = XML.SubElement(document, 'PropertyGroup')
    for name, path in (('LsfTaskWaitOriginal', source), ('LsfTaskWaitAssembly', assembly), ('LsfTaskWaitReferenceReceipt', references)):
        XML.SubElement(properties, name).text = http_errors.msbuild_literal(path)
    XML.SubElement(document, 'Import', Project=http_errors.msbuild_literal(targets))
    (project / 'Capsule.csproj').write_bytes(XML.tostring(document, encoding='utf-8', xml_declaration=True))
    record = {**result, 'profile': PROFILE, 'frameworkInput': source_identity, 'tool': tool, 'derived': identity,
        'sourceCaptureDigest': digest(captured), 'targetsDigest': digest(target), 'nativeAotReferenceBinding': None,
        'selection': {'requiredDeclarations': sorted((runtime.CLOCK, runtime.ACTIVATION, runtime.WALL, runtime.RANDOM)
            if finite else (runtime.CLOCK, runtime.ACTIVATION)), 'asyncExportBridge': bridge}}
    write_json(evidence / 'task-wait-port-preparation.json', record)
    return Port(sdk / 'tools/http-errors', source, assembly, retained, targets, references, identity, captured, target, record)
