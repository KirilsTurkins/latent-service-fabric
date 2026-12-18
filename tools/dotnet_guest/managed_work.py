"""Exact compiler-private bridge for the selected managed accepted-work port."""
from __future__ import annotations

import re

IDENTITY = 'latent:dotnet-managed-work/owner@0.1.0'
PACKAGE = 'latent:dotnet-managed-work@0.1.0'
PROFILE = 'dotnet-managed-accepted-work-v1'
PRIVATE = '''
package latent:dotnet-managed-work@0.1.0 {
  interface owner {
    reserve: func(kind: u32, parent-generation: u64, parent-id: u64) -> result<tuple<u64, u64>, u32>;
    settle: func(generation: u64, id: u64) -> result<_, u32>;
    close: func() -> result<_, u32>;
    context: func(generation: u64, id: u64);
  }
}
'''


def selected(declared: list[str]) -> bool:
    from tools.dotnet_guest import runtime
    return {runtime.CLOCK, runtime.ACTIVATION, runtime.WALL, runtime.RANDOM} <= set(declared)


def without_private(text: str) -> str:
    package = re.compile(r'(?m)^package latent:dotnet-managed-work@0\.1\.0 \{\s*'
        r'interface owner \{\s*reserve: func\(kind: u32, parent-generation: u64, parent-id: u64\) -> result<tuple<u64, u64>, u32>;\s*'
        r'settle: func\(generation: u64, id: u64\) -> result<_, u32>;\s*close: func\(\) -> result<_, u32>;\s*'
        r'context: func\(generation: u64, id: u64\);\s*\}\s*\}\s*')
    imports = re.compile(r'(?m)^[ \t]+import latent:dotnet-managed-work/owner@0\.1\.0;\n')
    if len(package.findall(text)) != 1 or len(imports.findall(text)) != 1:
        raise ValueError('dotnet-managed-work-private-source-shape')
    restored = package.sub('', imports.sub('', text))
    if 'latent:dotnet-managed-work' in restored:
        raise ValueError('dotnet-managed-work-private-source-remainder')
    return restored


def private_interface(graph: dict, direction: str) -> bool:
    from tools.dotnet_guest.internal_io import interface_name
    identifiers = {item['interface']['id'] for world in graph['worlds'] for item in world[direction].values()
        if 'interface' in item and interface_name(graph, item['interface']['id']) == IDENTITY}
    if not identifiers:
        return False
    if len(identifiers) != 1:
        raise ValueError('dotnet-managed-work-private-interface-count')
    interface = graph['interfaces'][next(iter(identifiers))]
    if interface['types']:
        raise ValueError('dotnet-managed-work-private-interface-types')

    def shape(value, depth=0):
        if value is None or value in ('u32', 'u64'):
            return value
        if type(value) is not int or not 0 <= value < len(graph['types']) or depth >= 3:
            raise ValueError('dotnet-managed-work-private-type')
        row = {key: item for key, item in graph['types'][value].items() if key != 'docs'}
        if set(row) != {'name', 'owner', 'kind'} or row['name'] is not None or row['owner'] is not None:
            raise ValueError('dotnet-managed-work-private-type-owner')
        kind = row['kind']
        if type(kind) is dict and set(kind) == {'tuple'} and set(kind['tuple']) == {'types'}:
            values = kind['tuple']['types']
            if type(values) is not list or len(values) != 2:
                raise ValueError('dotnet-managed-work-private-tuple')
            return ('tuple', *(shape(item, depth + 1) for item in values))
        if type(kind) is dict and set(kind) == {'result'} and set(kind['result']) == {'ok', 'err'}:
            return ('result', shape(kind['result']['ok'], depth + 1), shape(kind['result']['err'], depth + 1))
        raise ValueError('dotnet-managed-work-private-type-kind')

    expected = {
        'reserve': ([('kind', 'u32'), ('parent-generation', 'u64'), ('parent-id', 'u64')], ('result', ('tuple', 'u64', 'u64'), 'u32')),
        'settle': ([('generation', 'u64'), ('id', 'u64')], ('result', None, 'u32')),
        'close': ([], ('result', None, 'u32')),
        'context': ([('generation', 'u64'), ('id', 'u64')], None),
    }
    if set(interface['functions']) != set(expected):
        raise ValueError('dotnet-managed-work-private-operations')
    for name, (parameters, result) in expected.items():
        row = {key: value for key, value in interface['functions'][name].items() if key != 'docs'}
        keys = {'name', 'kind', 'params'} | ({'result'} if result is not None else set())
        if (set(row) != keys or row['name'] != name or row['kind'] != 'freestanding'
                or row['params'] != [{'name': key, 'type': value} for key, value in parameters]
                or shape(row.get('result')) != result):
            raise ValueError('dotnet-managed-work-private-operation-shape')
    return True


# Recomputed by the actual pinned CoreLib metadata control, before edits.
REWRITE_RECEIPT = {'patch': 'latent.dotnet.managed-accepted-work.v1',
 'modifiedOriginalMethods': {'System.Void System.Threading.QueueUserWorkItemCallback::Execute()': '24d788dd686009bd9c37633d78bbe221e0405ebac6e4639a25900ea43a40ffda',
                             'System.Void System.Threading.QueueUserWorkItemCallback`1::Execute()': '83b3d36f9275ca06a5035475ddf254407c5f2466bb85ba67489d0d4c2ec7c2ae',
                             'System.Void System.Threading.QueueUserWorkItemCallbackDefaultContext::Execute()': '7fa5fdbfc8cfb1b4eea8eef334152c9827e02ebcc7af19488af4533a31af3445',
                             'System.Void System.Threading.QueueUserWorkItemCallbackDefaultContext`1::Execute()': 'c1e6ffae01dbfc05922b307ef4ecef2d51106d81de81831cf10ca510028f53d5',
                             'System.Void System.Threading.Tasks.Task::ScheduleAndStart(System.Boolean)': 'e8dc768f03b492707419b8a0b42c737d09511477283706c247d7c2ea23b69f6f',
                             'System.Void System.Threading.Tasks.Task::ContinueWithCore(System.Threading.Tasks.Task,System.Threading.Tasks.TaskScheduler,System.Threading.CancellationToken,System.Threading.Tasks.TaskContinuationOptions)': '3b191683964cabe022ef170ac505707bbc8f86d9859c60e5804c4a3be512a588',
                             'System.Void System.Threading.Tasks.Task::FinishStageThree()': 'c9a030644a719cee1334e3f1c7d20cc3cfbc54e009d98c3a9653c506fc38118a',
                             'System.Void System.Threading.Tasks.UnwrapPromise`1::.ctor(System.Threading.Tasks.Task,System.Boolean)': '983681313253b07ab4db7856e41e50a713ce6a8a3a27e00a9097721ffb9f9fd4',
                             'System.Void System.Threading.Tasks.UnwrapPromise`1::ProcessInnerTask(System.Threading.Tasks.Task)': '4a3f34930eb1861aabe76311974eb6fa9acfcc2139e5f0b3fb0df6aa16f8f8c5',
                             'System.Void System.Threading.Tasks.TaskExceptionHolder::MarkAsHandled(System.Boolean)': 'fed64c98d93669065af30688e9644356f0073492179248c2c2b7db5312bb83b6',
                             'System.Void System.Threading.Tasks.Task::ExecuteWithThreadLocal(System.Threading.Tasks.Task&,System.Threading.Thread)': 'a32966dad0b1ca31ea2dea3b9043f8b45b6d47fad8efdcdfd856d34cca8c7f1b',
                             'System.Void System.Threading.Tasks.Task/<>c::<.cctor>b__289_0(System.Object)': '3933c87a0c328cf8deb495fa633edb6b149164c1c01e54878872fad89f86e648',
                             'System.Runtime.CompilerServices.IAsyncStateMachineBox System.Runtime.CompilerServices.AsyncTaskMethodBuilder`1::GetStateMachineBox(TStateMachine&,System.Threading.Tasks.Task`1<TResult>&)': '10f360a3fb90041302a4a06fc3b8b6347f7b0d27ba07cd6fba5af0d068b5a7a4',
                             'System.Void System.Threading.ThreadPoolWorkQueueThreadLocals::TransferLocalWork()': '20de413ab84da45069699cc7081077ec8b05a780c7f3a35a99c833cdfb0e6a38',
                             'System.Void System.Threading.ThreadPoolWorkQueue::Enqueue(System.Object,System.Boolean)': '4c5c012afe0e5aa5c2a4cdc51aba12426e0d871f41d0a1db82a8ff5a920fa085',
                             'System.Void System.Threading.ThreadPoolWorkQueue::EnqueueAtHighPriority(System.Object)': 'b6e96c60ed73aaae51ae1e20479b4c8a7a3b1a4b3c204472a0abefc10cd5d7df',
                             'System.Boolean System.Threading.ThreadPoolWorkQueue::LocalFindAndPop(System.Object)': '68f914a3793366fa56a9531a97333b666d0778025ad0bfa2dd133fe74e728eaa',
                             'System.Void System.Threading.ThreadPoolWorkQueue::DispatchWorkItem(System.Object,System.Threading.Thread)': '95d2738f3cf3a7ad5bafb7e9b400b22fe0ef162fe08f17b8b036fbf2890e855c'},
 'copiedRegistryMethods': 46,
 'taskIdentity': 'actual-task-unwrap-promise-and-inner',
 'requiredContinuationIdentity': 'actual-state-machine-box-before-await-registration',
 'queueAdmission': 'before-original-enqueue-with-fault-rollback',
 'completion': 'after-original-finish-continuations',
 'context': 'private-key-original-immutable-map-original-notifications',
 'contextSourceTypes': ['System.Threading.Tasks.Task',
                        'System.Threading.QueueUserWorkItemCallback',
                        'System.Threading.QueueUserWorkItemCallback`1',
                        'System.Threading.QueueUserWorkItemCallbackDefaultContext',
                        'System.Threading.QueueUserWorkItemCallbackDefaultContext`1'],
 'closing': 'original-native-close-and-live-parent-only',
 'join': 'original-task-wait-dispatch-with-readiness-each-iteration',
 'unobservedFaults': 'original-task-exception-retained-result-owner',
 'privateRootBridge': 'exact-Task-UnsafeAccessor-static-forwarders',
 'structuralRecordLimit': 32,
 'structuralQueueLimit': 64,
 'authoritativeLimits': 'original-activation-owner-ledger',
 'newAssemblyReferences': 0,
 'qualified': False}


# v1 remains an immutable historical receipt. The selected v2 additionally
# binds each original TimerQueueTimer producer and its native Timer owner.
TIMER_REWRITE_RECEIPT = {'patch': 'latent.dotnet.managed-accepted-work.v2',
 'modifiedOriginalMethods': {'System.Void System.Threading.QueueUserWorkItemCallback::Execute()': '24d788dd686009bd9c37633d78bbe221e0405ebac6e4639a25900ea43a40ffda',
                             'System.Void System.Threading.QueueUserWorkItemCallback`1::Execute()': '83b3d36f9275ca06a5035475ddf254407c5f2466bb85ba67489d0d4c2ec7c2ae',
                             'System.Void System.Threading.QueueUserWorkItemCallbackDefaultContext::Execute()': '7fa5fdbfc8cfb1b4eea8eef334152c9827e02ebcc7af19488af4533a31af3445',
                             'System.Void System.Threading.QueueUserWorkItemCallbackDefaultContext`1::Execute()': 'c1e6ffae01dbfc05922b307ef4ecef2d51106d81de81831cf10ca510028f53d5',
                             'System.Void System.Threading.Tasks.Task::ScheduleAndStart(System.Boolean)': 'e8dc768f03b492707419b8a0b42c737d09511477283706c247d7c2ea23b69f6f',
                             'System.Void System.Threading.Tasks.Task::ContinueWithCore(System.Threading.Tasks.Task,System.Threading.Tasks.TaskScheduler,System.Threading.CancellationToken,System.Threading.Tasks.TaskContinuationOptions)': '3b191683964cabe022ef170ac505707bbc8f86d9859c60e5804c4a3be512a588',
                             'System.Void System.Threading.Tasks.Task::FinishStageThree()': 'c9a030644a719cee1334e3f1c7d20cc3cfbc54e009d98c3a9653c506fc38118a',
                             'System.Void System.Threading.Tasks.UnwrapPromise`1::.ctor(System.Threading.Tasks.Task,System.Boolean)': '983681313253b07ab4db7856e41e50a713ce6a8a3a27e00a9097721ffb9f9fd4',
                             'System.Void System.Threading.Tasks.UnwrapPromise`1::ProcessInnerTask(System.Threading.Tasks.Task)': '4a3f34930eb1861aabe76311974eb6fa9acfcc2139e5f0b3fb0df6aa16f8f8c5',
                             'System.Void System.Threading.Tasks.TaskExceptionHolder::MarkAsHandled(System.Boolean)': 'fed64c98d93669065af30688e9644356f0073492179248c2c2b7db5312bb83b6',
                             'System.Void System.Threading.Tasks.Task::ExecuteWithThreadLocal(System.Threading.Tasks.Task&,System.Threading.Thread)': 'a32966dad0b1ca31ea2dea3b9043f8b45b6d47fad8efdcdfd856d34cca8c7f1b',
                             'System.Void System.Threading.Tasks.Task/<>c::<.cctor>b__289_0(System.Object)': '3933c87a0c328cf8deb495fa633edb6b149164c1c01e54878872fad89f86e648',
                             'System.Runtime.CompilerServices.IAsyncStateMachineBox System.Runtime.CompilerServices.AsyncTaskMethodBuilder`1::GetStateMachineBox(TStateMachine&,System.Threading.Tasks.Task`1<TResult>&)': '10f360a3fb90041302a4a06fc3b8b6347f7b0d27ba07cd6fba5af0d068b5a7a4',
                             'System.Void System.Threading.ThreadPoolWorkQueueThreadLocals::TransferLocalWork()': '20de413ab84da45069699cc7081077ec8b05a780c7f3a35a99c833cdfb0e6a38',
                             'System.Void System.Threading.ThreadPoolWorkQueue::Enqueue(System.Object,System.Boolean)': '4c5c012afe0e5aa5c2a4cdc51aba12426e0d871f41d0a1db82a8ff5a920fa085',
                             'System.Void System.Threading.ThreadPoolWorkQueue::EnqueueAtHighPriority(System.Object)': 'b6e96c60ed73aaae51ae1e20479b4c8a7a3b1a4b3c204472a0abefc10cd5d7df',
                             'System.Boolean System.Threading.ThreadPoolWorkQueue::LocalFindAndPop(System.Object)': '68f914a3793366fa56a9531a97333b666d0778025ad0bfa2dd133fe74e728eaa',
                             'System.Void System.Threading.ThreadPoolWorkQueue::DispatchWorkItem(System.Object,System.Threading.Thread)': '95d2738f3cf3a7ad5bafb7e9b400b22fe0ef162fe08f17b8b036fbf2890e855c',
                             'System.Boolean System.Threading.TimerQueue::UpdateTimer(System.Threading.TimerQueueTimer,System.UInt32,System.UInt32)': 'a6718748ddf98afce1b550bd346cf0140de8944544f600816362c15b61fd4b6b',
                             'System.Void System.Threading.TimerQueue::DeleteTimer(System.Threading.TimerQueueTimer)': '97df4a648d3a936be0a512e16dff243bee88b9b77a44c5865e8c6f3f0d4f2f8d',
                             'System.Void System.Threading.TimerQueue::FireNextTimers()': '5e78e327e830b1b1543c560634848e2244663e3ec32686f5d6f8bd7904a11f09',
                             'System.Void System.Threading.TimerQueueTimer::Fire(System.Boolean)': '7aac3cfdb1d33f5f32c3ef6760cc61596a805b5e33a26cee5d07ced09ec8962b',
                             'System.Void System.Threading.TimerQueueTimer::CallCallback(System.Boolean)': '078f485b1d05ad88167bae8b04cb7c683ccb6987620d2b433507ec9c52e3097d'},
 'copiedRegistryMethods': 58,
 'taskIdentity': 'actual-task-unwrap-promise-and-inner',
 'requiredContinuationIdentity': 'actual-state-machine-box-before-await-registration',
 'queueAdmission': 'before-original-enqueue-with-fault-rollback',
 'completion': 'after-original-finish-continuations',
 'context': 'private-key-original-immutable-map-original-notifications',
 'contextSourceTypes': ['System.Threading.Tasks.Task',
                        'System.Threading.QueueUserWorkItemCallback',
                        'System.Threading.QueueUserWorkItemCallback`1',
                        'System.Threading.QueueUserWorkItemCallbackDefaultContext',
                        'System.Threading.QueueUserWorkItemCallbackDefaultContext`1'],
 'closing': 'original-native-close-and-live-parent-only',
 'join': 'original-task-wait-dispatch-with-readiness-each-iteration',
 'unobservedFaults': 'original-task-exception-retained-result-owner',
 'privateRootBridge': 'exact-Task-UnsafeAccessor-static-forwarders',
 'structuralRecordLimit': 32,
 'structuralQueueLimit': 64,
 'structuralTimerLimit': 32,
 'timerAdmission': 'original-TimerQueueTimer-before-active-list-mutation',
 'timerRetirement': 'original-disarmed-no-accepted-queued-running-or-required-callback',
 'timerCallbackContext': 'original-ExecutionContext-values-with-private-live-timer-owner',
 'authoritativeLimits': 'original-activation-owner-ledger',
 'newAssemblyReferences': 0,
 'qualified': False}


# The v1/v2 dated receipts stay exact; the current producer names its extra
# read-only accessor and compiler-metadata control explicitly.
PREFETCH_REWRITE_RECEIPT = {**TIMER_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v3',
    'readiness': 'original-prefetched-slot-or-counted-queues-and-polls',
    'readinessControls': 'four-actual-generated-slot-models'}


# The previous profiles remain historical identities. The current producer
# retains every matching queue owner when original enqueue insertion is unknown.
QUEUE_FENCE_REWRITE_RECEIPT = {**PREFETCH_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v4',
    'queueAdmission': 'before-original-enqueue-fault-retains-matching-owners'}


# The v5 producer ties the definite pre-insertion queue rollback to one record;
# task owners remain charged, and an attempted insertion fences matching records.
QUEUE_WITNESS_REWRITE_RECEIPT = {**QUEUE_FENCE_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v5',
    'queueAdmission': 'per-call-pre-insertion-queue-rollback-otherwise-retain-matching-owners',
    'queueInsertionWitness': 'before-original-local-push-or-global-enqueue-call'}


# Task and queued-work reservation now retain provisional custody unless the
# selected bridge has reported the original typed WIT refusal explicitly.
PROVISIONAL_RESERVATION_REWRITE_RECEIPT = {**QUEUE_WITNESS_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v6',
    'reservationAdmission': 'provisional-task-and-queue-explicit-wit-refusal',
    'admissionFinalization': 'in-flight-count-before-allocation-and-join-drain-fence'}


# The ordinary fault-result transition preserves observation and custody across
# every host acknowledgement; required-continuation conversion is separate.
RESULT_TRANSITION_REWRITE_RECEIPT = {**PROVISIONAL_RESERVATION_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v7',
    'resultTransition': 'fenced-observation-and-one-attempt-fault-result-settlement'}


# Timer reservation publishes bounded inactive custody before calling the host.
TIMER_RESERVATION_REWRITE_RECEIPT = {**RESULT_TRANSITION_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v8',
    'timerReservation': 'provisional-timer-explicit-wit-refusal-and-unknown-custody'}


# Required continuations retain their parent and provisional Result through
# reservation, observation and a single settlement attempt.
REQUIRED_RESULT_REWRITE_RECEIPT = {**TIMER_RESERVATION_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v9',
    'requiredResultReservation': 'in-flight-required-and-provisional-result-with-observation',
    'resultLookup': 'exact-result-primary-before-parent-alias'}


# Startup holds dormant root/Native custody and fences untracked reentry.
NATIVE_STARTUP_REWRITE_RECEIPT = {**REQUIRED_RESULT_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v10',
    'startupReservation': 'dormant-root-native-refusal-ordered-cleanup-and-context-custody',
    'startupReadiness': 'pre-probe-sentinel-and-untracked-dispatch-poison'}


# An independently scheduled inner Task owns its own admission and identity.
TASK_IDENTITY_REWRITE_RECEIPT = {**NATIVE_STARTUP_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v11',
    'taskLookup': 'inactive-alias-fence-then-task-primary-otherwise-original-order',
    'innerTaskAdmission': 'independent-schedule-admits-inner-only-alias'}


# Distinct additional proxies over one outer remain required work.
MULTIPLE_UNWRAP_REWRITE_RECEIPT = {**TASK_IDENTITY_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v12',
    'unwrapMultiplicity': 'same-outer-additional-proxies-retained-as-required'}


# The original queued record stays in its bounded slot through thread reset.
DISPATCH_RESET_REWRITE_RECEIPT = {**MULTIPLE_UNWRAP_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v13',
    'modifiedOriginalMethods': {
        **{name: value for name, value in MULTIPLE_UNWRAP_REWRITE_RECEIPT['modifiedOriginalMethods'].items()
           if name != 'System.Void System.Threading.ThreadPoolWorkQueue::DispatchWorkItem(System.Object,System.Threading.Thread)'},
        'System.Boolean System.Threading.ThreadPoolWorkQueue::Dispatch()': '2ac54c867cf82a96f8103aedb108834d8618346215480ec9e6409befb6a0f6a5'},
    'copiedRegistryMethods': 67,
    'dispatchCustody': 'original-queue-record-through-execute-and-thread-reset',
    'dispatchCapacity': '64-shared-queued-and-running-records',
    'resetContext': 'null-context-refused-explicit-live-context-preserved',
    'resetNative': 'private-fenced-state-refuses-new-owner-registration'}


# Inline scheduler execution retains the original queue record through its finally.
INLINE_POP_REWRITE_RECEIPT = {**DISPATCH_RESET_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v14',
    'modifiedOriginalMethods': {
        **DISPATCH_RESET_REWRITE_RECEIPT['modifiedOriginalMethods'],
        'System.Boolean System.Threading.Tasks.ThreadPoolTaskScheduler::TryExecuteTaskInline(System.Threading.Tasks.Task,System.Boolean)': '00d7e6a49e214c1f213418410e20fa0e04cd20cadb9a638ac56007ea715d1a46'},
    'copiedRegistryMethods': 69,
    'inlinePopCustody': 'original-queue-record-through-inline-scheduler-finally'}


# The selected sealed root-context continuation retains its existing Task owner.
INLINE_PRIMARY_REWRITE_RECEIPT = {**INLINE_POP_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v15',
    'copiedRegistryMethods': 70,
    'inlinePrimaryCustody': 'sealed-continuation-root-context-and-original-task-owner-only'}


# The previous producer remains usable to inspect its dated receipts.
FAULT_HOLDER_REWRITE_RECEIPT = {**INLINE_PRIMARY_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v16',
    'modifiedOriginalMethods': {**INLINE_PRIMARY_REWRITE_RECEIPT['modifiedOriginalMethods'],
        'System.Void System.Threading.Tasks.Task::InternalRunSynchronously(System.Threading.Tasks.TaskScheduler,System.Boolean)':
            'c547546ca33a97207717b5575496374536215d96f4b3a6b3fa987d831bf78f34',
        'System.Void System.Threading.Tasks.TaskContinuation::InlineIfPossibleOrElseQueue(System.Threading.Tasks.Task,System.Boolean)':
            'af8ad148f7900431cdf9142f7447f03e844729693273ee63ad58b68b286c1d6d',
        'System.Void System.Threading.Tasks.TaskExceptionHolder::MarkAsUnhandled()':
            'f18fab05a93189d509f202e3cdfa1dc07a1d42772af4f9dfc6dd94485a11df1d',
    },
    'copiedRegistryMethods': 72,
    'unobservedFaults': 'installed-fault-holder-state-after-original-transition',
    'faultProducerCustody': 'per-task-through-original-schedule-sync-and-inline-finally'}


LAZY_TABLE_REWRITE_RECEIPT = {**FAULT_HOLDER_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v17',
    'copiedRegistryMethods': 73,
    'tableAllocation': 'first-admitted-producer-under-original-native-reservation'}


SPIN_REWRITE_RECEIPT = {**LAZY_TABLE_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v18',
    'copiedRegistryMethods': 74,
    'spinUntil': 'completed-predicate-published-user-work-original-timeout-and-context',
    'modifiedOriginalMethods': {**LAZY_TABLE_REWRITE_RECEIPT['modifiedOriginalMethods'],
        'System.Boolean System.Threading.SpinWait::SpinUntil(System.Func`1<System.Boolean>,System.Int32)':
            '1f5acea711d2e7480b736f6e0bcdb3e2157f244a21158f7fc6111c7cdc0b4213'}}


THREAD_LOCAL_REWRITE_RECEIPT = {**SPIN_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v19',
    'copiedRegistryMethods': 79,
    'threadLocal': 'per-dispatched-worker-original-generic-slot-array-and-finalizer',
    'modifiedOriginalMethods': {**SPIN_REWRITE_RECEIPT['modifiedOriginalMethods'],
        'System.Boolean System.Threading.ThreadLocal`1::get_IsValueCreated()':
            '367e362019cfbdf74d41dd1e6944b44cfe2c447f0bb859159f1f1746724f8950',
        'System.Void System.Threading.ThreadLocal`1::SetValueSlow(T,System.Threading.ThreadLocal`1/LinkedSlotVolatile<T>[])':
            'eb3d4d8ef7b5db7c73627d99a99a5953b0b7fa475ae813f7e629d11da10faeb9',
        'System.Void System.Threading.ThreadLocal`1::set_Value(T)':
            'ae669b2f3ba08cc82b470403bf4e3bba994dea6403ea8ed9d3b2bdfbc072511e',
        'T System.Threading.ThreadLocal`1::get_Value()':
            '406f24bffa610fd1e2c9cb560b2a465bd103d63e4a5ef9fe26a0f71832d3ebab',
        'T System.Threading.ThreadLocal`1::get_ValueForDebugDisplay()':
            'd9a06b8c812b842f7a6de8316c46af39c7b31ef178df1026e955009a6b2f9d29'}}


ACQUIRE_REWRITE_RECEIPT = {**THREAD_LOCAL_REWRITE_RECEIPT,
    'patch': 'latent.dotnet.managed-accepted-work.v20',
    'copiedRegistryMethods': 80,
    'acquirePolling': '64-completed-empty-semaphore-reads-original-volatile-result',
    'zeroSemaphoreWait': 'original-WaitCore-zero-integer-or-TimeSpan-and-caller-token',
    'modifiedOriginalMethods': {**THREAD_LOCAL_REWRITE_RECEIPT['modifiedOriginalMethods'],
        'System.Boolean System.Threading.SemaphoreSlim::Wait(System.Int32)':
            '65b73fb92d8d835d225026dcf80a2036122565a10cc8b2c47370cbb0b779329a',
        'System.Boolean System.Threading.SemaphoreSlim::Wait(System.Int32,System.Threading.CancellationToken)':
            '2b9e785e7db52411358e98985f18286eeb255b988ff7b6689b9a7ddb02d1af8c',
        'System.Boolean System.Threading.SemaphoreSlim::Wait(System.TimeSpan)':
            '37a9945f458f30eb875d3b60272839c560cbfe2a5dda45e3e29ee5012edc966f',
        'System.Boolean System.Threading.SemaphoreSlim::Wait(System.TimeSpan,System.Threading.CancellationToken)':
            '68e88ea3b76c49a0d6b29c251b3c96dd4fc507b7c98867a99dded28c62fc1e2f',
        'System.Int32 System.Threading.SemaphoreSlim::get_CurrentCount()':
            'b8646c055b25f799bfc205d9959be1ce0608f0c60bfdcaf7110a9964c21d3966'}}


def validate_rewrite(value: dict) -> None:
    if type(value) is not dict:
        raise ValueError('dotnet-managed-work-rewrite-receipt')
    expected_receipt = (ACQUIRE_REWRITE_RECEIPT
        if value.get('patch') == ACQUIRE_REWRITE_RECEIPT['patch']
        else THREAD_LOCAL_REWRITE_RECEIPT
        if value.get('patch') == THREAD_LOCAL_REWRITE_RECEIPT['patch']
        else SPIN_REWRITE_RECEIPT
        if value.get('patch') == SPIN_REWRITE_RECEIPT['patch']
        else LAZY_TABLE_REWRITE_RECEIPT
        if value.get('patch') == LAZY_TABLE_REWRITE_RECEIPT['patch']
        else FAULT_HOLDER_REWRITE_RECEIPT
        if value.get('patch') == FAULT_HOLDER_REWRITE_RECEIPT['patch']
        else INLINE_PRIMARY_REWRITE_RECEIPT
        if value.get('patch') == INLINE_PRIMARY_REWRITE_RECEIPT['patch']
        else INLINE_POP_REWRITE_RECEIPT
        if value.get('patch') == INLINE_POP_REWRITE_RECEIPT['patch']
        else DISPATCH_RESET_REWRITE_RECEIPT
        if value.get('patch') == DISPATCH_RESET_REWRITE_RECEIPT['patch']
        else MULTIPLE_UNWRAP_REWRITE_RECEIPT
        if value.get('patch') == MULTIPLE_UNWRAP_REWRITE_RECEIPT['patch']
        else TASK_IDENTITY_REWRITE_RECEIPT
        if value.get('patch') == TASK_IDENTITY_REWRITE_RECEIPT['patch']
        else NATIVE_STARTUP_REWRITE_RECEIPT
        if value.get('patch') == NATIVE_STARTUP_REWRITE_RECEIPT['patch']
        else REQUIRED_RESULT_REWRITE_RECEIPT
        if value.get('patch') == REQUIRED_RESULT_REWRITE_RECEIPT['patch']
        else TIMER_RESERVATION_REWRITE_RECEIPT
        if value.get('patch') == TIMER_RESERVATION_REWRITE_RECEIPT['patch']
        else RESULT_TRANSITION_REWRITE_RECEIPT
        if value.get('patch') == RESULT_TRANSITION_REWRITE_RECEIPT['patch']
        else PROVISIONAL_RESERVATION_REWRITE_RECEIPT
        if value.get('patch') == PROVISIONAL_RESERVATION_REWRITE_RECEIPT['patch']
        else QUEUE_WITNESS_REWRITE_RECEIPT if value.get('patch') == QUEUE_WITNESS_REWRITE_RECEIPT['patch']
        else QUEUE_FENCE_REWRITE_RECEIPT if value.get('patch') == QUEUE_FENCE_REWRITE_RECEIPT['patch']
        else PREFETCH_REWRITE_RECEIPT if value.get('patch') == PREFETCH_REWRITE_RECEIPT['patch']
        else TIMER_REWRITE_RECEIPT if value.get('patch') == TIMER_REWRITE_RECEIPT['patch'] else REWRITE_RECEIPT)
    if (set(value) != set(expected_receipt)
            or any(type(value.get(key)) is not type(expected) or value[key] != expected
                for key, expected in expected_receipt.items())):
        raise ValueError('dotnet-managed-work-rewrite-receipt')


HTTP_REWRITE = {
    'profile':'dotnet-required-http-content-work-v1',
    'method':'System.Void System.Net.Http.WasiRequestWrapper/<SendRequestAsync>d__4::MoveNext()',
    'originalBodyDigest':'sha256:aecd9e09ae0451697c5cb6281cbe81c2ccca078fd7c78e9c5a3acc0d1736b4b8',
    'modifiedOriginalMethods':1, 'task':'actual-original-SendContent-return',
    'error':'unchanged-request-future', 'transport':'unchanged-original-WASI-handler',
    'completion':'actual-content-task-before-physical-drain', 'qualified':False,
}


def validate_http_rewrite(value: dict) -> None:
    if (type(value) is not dict or set(value) != set(HTTP_REWRITE)
            or any(type(value.get(key)) is not type(expected) or value[key] != expected
                for key, expected in HTTP_REWRITE.items())):
        raise ValueError('dotnet-required-content-work-rewrite-receipt')


ABORT_REWRITE = {
    'profile': 'dotnet-request-abort-cleanup-v1',
    'method': 'System.Void System.Net.Http.WasiRequestWrapper::Dispose()',
    'originalBodyDigest': 'sha256:63c5a116d410596de909966cc8c43e574d39491496edeeaa8db44ed31e65be8f',
    'successfulCloseBodyDigest': 'sha256:f7bdf561babff64617ae550ac89eeeba27dd08d9cd5d09f15e2475951f49cd5a',
    'protectedDisposeBodyDigest': 'sha256:242ab25d6c4af1de65c1b1c83742a554a892e2873282048e51cbfb6e1694ff33',
    'cleanup': 'original-protected-Dispose(true)-then-GC-suppression',
    'body': 'abort-not-successful-finish', 'originalFailure': 'original-handler-rethrow',
    'inputAndFutureCleanup': 'unchanged', 'modifiedOriginalMethods': 1,
    'generatedHelpers': 1, 'newHostImports': 0, 'qualified': False,
}


def validate_abort_rewrite(value: dict) -> None:
    if (type(value) is not dict or set(value) != set(ABORT_REWRITE)
            or any(type(value.get(key)) is not type(expected) or value[key] != expected
                for key, expected in ABORT_REWRITE.items())):
        raise ValueError('dotnet-request-abort-cleanup-rewrite-receipt')
