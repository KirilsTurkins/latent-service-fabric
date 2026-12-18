"""Closed derivation identities: reference 40180463429 plus the pinned Pump delta.

The added Pump identity is a source-normalized five-instruction delta with exact
known-pin and inverse checks; its new signed qualification remains pending.
These are WASI CoreLib identities, not the reference host's
private token/opcode projections or a signed NativeAOT qualification claim.
"""
from __future__ import annotations

EXPECTED = {'cancellation': 'entry-token-before-IsSet;later-IsSet-before-token',
 'context': 'original-RunInternal-default-and-finally-restore',
 'countdown': 'original-SetOnCountdownMres-completion-actions-detach-finally',
 'deadline': 'one-original-monotonic-interval-original-Task.Delay-wake',
 'infiniteClock': 'no-added-clock-read-or-timeout-wake',
 'limitsChanged': False,
 'nesting': 'single-and-aggregate-save-restore-depth32',
 'nonWasi': 'original-MRES-Wait-entry-without-duplicate-validation',
 'originalMethods': [{'ilBytes': 46,
                      'ilSha256': 'sha256:87d5707683590051481de68a5c41d27654e0223f72d9d826950aa6bded0015fa',
                      'method': 'System.Void '
                                'System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[])',
                      'token': 100679295},
                     {'ilBytes': 31,
                      'ilSha256': 'sha256:3230751c809caea2191f78d05b867d24c6d54fc334e66ab2aae202af25d09355',
                      'method': 'System.Void '
                                'System.Threading.Tasks.Task::WaitAll(System.ReadOnlySpan`1<System.Threading.Tasks.Task>)',
                      'token': 100679296},
                     {'ilBytes': 85,
                      'ilSha256': 'sha256:01319d2a08ba4ae07b1e5c364d0b4fd338471aa848c34777c235a4e90c5b571e',
                      'method': 'System.Boolean '
                                'System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.TimeSpan)',
                      'token': 100679297},
                     {'ilBytes': 45,
                      'ilSha256': 'sha256:5968cd2411bfc34c2ecd8ef2211d03618cfbfe40c12ff05d72b6e8f8f45524b0',
                      'method': 'System.Boolean '
                                'System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Int32)',
                      'token': 100679298},
                     {'ilBytes': 38,
                      'ilSha256': 'sha256:dce230be52341bd676be3317c7898112d7795f4570f647eef7a2e4b4a50a4935',
                      'method': 'System.Void '
                                'System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Threading.CancellationToken)',
                      'token': 100679299},
                     {'ilBytes': 37,
                      'ilSha256': 'sha256:6343973682f40d3769ee6c682104d4cb968b473be63720a76cf5bd24511220c0',
                      'method': 'System.Boolean '
                                'System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Int32,System.Threading.CancellationToken)',
                      'token': 100679300},
                     {'ilBytes': 84,
                      'ilSha256': 'sha256:4964812ad96bbf22498f0b6aa72665266aab885ac8281a13244699fdcd49201a',
                      'method': 'System.Void '
                                'System.Threading.Tasks.Task::WaitAll(System.Collections.Generic.IEnumerable`1<System.Threading.Tasks.Task>,System.Threading.CancellationToken)',
                      'token': 100679301},
                     {'ilBytes': 471,
                      'ilSha256': 'sha256:244c14ca727b59a6291824b90984aa76c49bf5e091cf8bc00a8e10a187f4bb6d',
                      'method': 'System.Boolean '
                                'System.Threading.Tasks.Task::WaitAllCore(System.ReadOnlySpan`1<System.Threading.Tasks.Task>,System.Int32,System.Threading.CancellationToken)',
                      'token': 100679302},
                     {'ilBytes': 149,
                      'ilSha256': 'sha256:2b0fb5a58f02b0341e2b94dbcb1460307e1e7b256f994f4b0956bfcfa1bb6d00',
                      'method': 'System.Boolean '
                                'System.Threading.Tasks.Task::WaitAllBlockingCore(System.Collections.Generic.List`1<System.Threading.Tasks.Task>,System.Int32,System.Threading.CancellationToken)',
                      'token': 100679304}],
 'originalRemainders': {'System.Boolean System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Int32)': '5a5592caa53d515863389f0c020a327c3f272e458b770d35338b188fe69b84d8',
                        'System.Boolean System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Int32,System.Threading.CancellationToken)': 'b6136bfe54b26d68a2d338db706d3b11d79e4027f9d2bf77cd6854d2417ce448',
                        'System.Boolean System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.TimeSpan)': 'c368afa04d1fe4b559749153a617dd6553d468c1e4a863aef58415f5003c6799',
                        'System.Boolean System.Threading.Tasks.Task::WaitAllBlockingCore(System.Collections.Generic.List`1<System.Threading.Tasks.Task>,System.Int32,System.Threading.CancellationToken)': '740c927c3ee850feaead6d3499aee054f75841deba816fc874f6e1a3050fd42a',
                        'System.Boolean System.Threading.Tasks.Task::WaitAllCore(System.ReadOnlySpan`1<System.Threading.Tasks.Task>,System.Int32,System.Threading.CancellationToken)': '024df85aad141a7fbeb96033e804074a3cff4c780cd3f1593fc6abe9efd7e74a',
                        'System.Void System.Threading.Tasks.Task::WaitAll(System.Collections.Generic.IEnumerable`1<System.Threading.Tasks.Task>,System.Threading.CancellationToken)': '292f872d0b8ea521e502c14ecc748e012d82fd3a5ef2b88620f398207525ed84',
                        'System.Void System.Threading.Tasks.Task::WaitAll(System.ReadOnlySpan`1<System.Threading.Tasks.Task>)': 'ae7e874f310b9cd0d0eefc9295f55ce76d4b68afb20efed4c39745963669fe28',
                        'System.Void System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[])': 'bf44312a953cac0dbb9a141c868b3b9bafa2b2987b7b2eafaf9e541e64533fa1',
                        'System.Void System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Threading.CancellationToken)': '70390981c18197ae07f882605344258c5c099af34ef34f030283f20f54843c1c'},
 'patch': 'latent.dotnet.wait-all.v2',
 'productionSelected': False,
 'profile': 'dotnet-aggregate-task-wait-candidate-v2',
 'qualificationComplete': False,
 'rewrittenBodies': {'System.Boolean System.Threading.ManualResetEventSlim::LsfAggregateWait(System.Int32,System.Threading.CancellationToken)': '7b0016525b2e1e4d09861ec83a466a501af971f3f66fb693913f8642f3b9846d',
                     'System.Boolean System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Int32)': '5a5592caa53d515863389f0c020a327c3f272e458b770d35338b188fe69b84d8',
                     'System.Boolean System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Int32,System.Threading.CancellationToken)': 'b6136bfe54b26d68a2d338db706d3b11d79e4027f9d2bf77cd6854d2417ce448',
                     'System.Boolean System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.TimeSpan)': 'c368afa04d1fe4b559749153a617dd6553d468c1e4a863aef58415f5003c6799',
                     'System.Boolean System.Threading.Tasks.Task::WaitAllBlockingCore(System.Collections.Generic.List`1<System.Threading.Tasks.Task>,System.Int32,System.Threading.CancellationToken)': '662fadeb080fe41da363edd9655d3f20a01de68225e7742d1b38f931f3d7b1f9',
                     'System.Boolean System.Threading.Tasks.Task::WaitAllCore(System.ReadOnlySpan`1<System.Threading.Tasks.Task>,System.Int32,System.Threading.CancellationToken)': '024df85aad141a7fbeb96033e804074a3cff4c780cd3f1593fc6abe9efd7e74a',
                     'System.Boolean System.Threading.WasiEventLoop::LsfAggregateReady()': 'b54b84931d18366cfa690fb0eebb61d741d7e934f19e18e845ccd91379bf15f7',
                     'System.Boolean System.Threading.WasiEventLoop::LsfAggregateWait(System.Threading.ManualResetEventSlim,System.Int32,System.Threading.CancellationToken)': '03e0dbdce59a4e54030b9d52668b62af5fbadc57620131ba3a1d7c62069994ad',
                     'System.Boolean System.Threading.WasiEventLoop::LsfWaitForActualTaskCompletion(System.Threading.Tasks.Task)': 'e0b5f760a33a70b36058344c1669d8e471b6d53e15c191c90734d5ee7ed3e09d',
                     'System.Int64 System.Threading.TimerQueue::PumpTimerQueue(System.Int64)': 'c0764f8a2d3cbcd5eafb2b1ea85b8ed1d188ea701abdc409974e5b02620eeb55',
                     'System.Void System.Threading.Tasks.Task::WaitAll(System.Collections.Generic.IEnumerable`1<System.Threading.Tasks.Task>,System.Threading.CancellationToken)': '292f872d0b8ea521e502c14ecc748e012d82fd3a5ef2b88620f398207525ed84',
                     'System.Void System.Threading.Tasks.Task::WaitAll(System.ReadOnlySpan`1<System.Threading.Tasks.Task>)': 'ae7e874f310b9cd0d0eefc9295f55ce76d4b68afb20efed4c39745963669fe28',
                     'System.Void System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[])': 'bf44312a953cac0dbb9a141c868b3b9bafa2b2987b7b2eafaf9e541e64533fa1',
                     'System.Void System.Threading.Tasks.Task::WaitAll(System.Threading.Tasks.Task[],System.Threading.CancellationToken)': '70390981c18197ae07f882605344258c5c099af34ef34f030283f20f54843c1c',
                     'System.Void System.Threading.WasiEventLoop::CheckPollables(System.Object)': '818cd94aefe77153f3ee20caf301ae2a7580c3d8659b8f322257f4e137b24449',
                     'System.Void System.Threading.WasiEventLoop::LsfAggregateDispatch(System.Object)': 'df50cd158b730f304f7f3235b486c51eb479ab67419dda612e2080bd748f5b87'},
 'target': 'private-aggregate-original-IsSet',
 'timerPump': {'batch': 'detach-positive-batch-to-original-List(Instances.Length)-before-original-enumerator',
               'callbacks': 'original-foreach-Clear-finally-FailFast-preserved',
               'generatedFields': 0,
               'generatedHelpers': 0,
               'inverseExact': True,
               'method': 'System.Int64 System.Threading.TimerQueue::PumpTimerQueue(System.Int64)',
               'nativeOwners': 0,
               'originalBodyIdentity': 'e2e16791ceb1451206ea80c8e6b6842b9857b467e3b5f97a3238c67e9f1fc095',
               'originalIlBytes': 214,
               'originalIlSha256': 'sha256:e486da68fcceeed848c7b35adbf5956f7345b9e3e63a05553148b83d2d7ba44b',
               'originalToken': 100678800,
               'rewrittenBodyIdentity': 'c0764f8a2d3cbcd5eafb2b1ea85b8ed1d188ea701abdc409974e5b02620eeb55'},
 'waitEdge': 'original-MRES-Wait-only',
 'zeroPoll': 'original-bounded-pollable-detach-dispose'}

TIMER_BODIES = {'System.Void System.Threading.TimerQueue::DeleteTimer(System.Threading.TimerQueueTimer)': '97df4a648d3a936be0a512e16dff243bee88b9b77a44c5865e8c6f3f0d4f2f8d',
 'System.Void System.Threading.TimerQueue::SetNextTimer(System.Int64,System.Int64)': 'fbd678f159bf3f73bd97acdf9b59cb5073f46e551503f045a6959a4de99a7d1c',
 'System.Void System.Threading.TimerQueue::TimerHandler(System.Object)': 'f0d96beadf3c85c3a7912ec1d894528c2b1b7fe8a77aca41d2263e574330b9d9'}

ZERO_CACHE_BODIES = {'System.Void System.Threading.WasiEventLoop::CheckPollables(System.Object)': '721d297cf7e66afbb320299c85f6fe8a0b8c174c5f05250081c16230e8396dfe'}

def exact(value, expected):
    """Equality includes every nested type, so bool cannot impersonate an int."""
    if type(value) is not type(expected):
        return False
    if type(expected) is dict:
        return set(value) == set(expected) and all(exact(value[key], item) for key, item in expected.items())
    if type(expected) is list:
        return len(value) == len(expected) and all(exact(left, right) for left, right in zip(value, expected))
    return value == expected


# Keep the historical v2 receipt exact. The selected v3 helper adds only the
# original ThreadPool dispatcher's read-only prefetched-slot predicate.
PREFETCH_POLL_V3_EXPECTED = {
    **EXPECTED,
    'patch': 'latent.dotnet.wait-all.v3',
    'profile': 'dotnet-aggregate-task-wait-candidate-v3',
    'prefetchedPollReadiness': 'original-dispatch-slot-before-blocking-poll',
    'rewrittenBodies': {**EXPECTED['rewrittenBodies'],
        'System.Boolean System.Threading.WasiEventLoop::LsfAggregateReady()':
            '4eabc2f11e2f7eac8a6d4a67812a51d356b7654101845c01458b5f85754cb5a7'},
}

# The v4 producer additionally masks the outer aggregate target during a
# finite single-task join. Keep v2/v3 as historical identities; current
# producers must bind the exact changed finite helper as well as the poll guard.
FINITE_NESTING_EXPECTED = {
    **PREFETCH_POLL_V3_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v4',
    'profile': 'dotnet-aggregate-task-wait-candidate-v4',
    'nesting': 'single-finite-and-aggregate-save-restore-depth32',
    'finiteMask': {
        'originalBodyIdentity': '8606fa511dc66800891d7d1d6aa9a39e581e1de59a27e4524356ef292002dd1e',
        'rewrittenBodyIdentity': '28c962130eac6aabab096d74cf2a6ef1775fc2a317fc5bf60e9fbe9706cab002',
        'inverseExact': True, 'generatedFields': 0, 'nativeOwners': 0,
    },
    'rewrittenBodies': {**PREFETCH_POLL_V3_EXPECTED['rewrittenBodies'],
        'System.Boolean System.Threading.WasiEventLoop::LsfWaitForActualTaskOrTimeout(System.Threading.Tasks.Task,System.Int32,System.Threading.CancellationToken)':
            '28c962130eac6aabab096d74cf2a6ef1775fc2a317fc5bf60e9fbe9706cab002'},
}

# The v5 producer checks an already completed single Task before entering a
# wait frame or the default context. Retain the exact v4 receipt for history.
COMPLETED_SINGLE_EXPECTED = {
    **FINITE_NESTING_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v5',
    'profile': 'dotnet-aggregate-task-wait-candidate-v5',
    'rewrittenBodies': {**FINITE_NESTING_EXPECTED['rewrittenBodies'],
        'System.Boolean System.Threading.WasiEventLoop::LsfWaitForActualTaskCompletion(System.Threading.Tasks.Task)':
            '20ff54845e18aec14cc97a8e5f97e7af4650fd09cfde36387500c13e2406d0c0'},
}

# The v6 producer admits ordinary zero-time and noncancellable infinite
# event waits through the existing bounded aggregate frame.
EVENT_WAIT_EXPECTED = {
    **COMPLETED_SINGLE_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v6',
    'profile': 'dotnet-aggregate-task-wait-candidate-v6',
    'eventWait': {
        'selection': 'zero-or-infinite-noncancellable',
        'originalSimpleIlSha256': 'sha256:942d520cbb14e20fb5e41a4a04e60dff34f01bdabbfec41f67d986cd29332860',
        'originalSimpleRemainder': '09f257e048e62349a76a59662386432802af1cc9e1ced172b38cda6afb8483c3',
        'originalTimedIlSha256': 'sha256:352b3e91a4ef4bbca4d85c64f0d534c3f2606f1ac63e6eb0c7a1af73cc6761fb',
        'originalTimedBody': '014a0ff31efca3fb1e661cc2407f97f94ec194bd906464893d2433b929572be7',
        'timedInverseExact': True,
        'nativeOwners': 0,
        'custody': 'original-event-and-existing-bounded-wait-frame',
        'unsupported': 'positive-timeout-or-infinite-cancellable-original-wasi-refusal',
    },
    'rewrittenBodies': {**COMPLETED_SINGLE_EXPECTED['rewrittenBodies'],
        'System.Void System.Threading.ManualResetEventSlim::Wait()':
            '09f257e048e62349a76a59662386432802af1cc9e1ced172b38cda6afb8483c3',
        'System.Boolean System.Threading.ManualResetEventSlim::Wait(System.Int32,System.Threading.CancellationToken)':
            '0a8d0185336e3e00b6e8d59bb47cc87369267e8dd37833ce9d93087baf4d1ac2'},
}

# The v7 producer isolates ordinary event waits without suppressing captured
# sibling notifications or changing aggregate waits. Identities were emitted
# from the pinned WASI CoreLib in run 44528271999 (head ce515bfb), whose CLR
# projection passed before the old v6 receipt consumer refused this delta.
# This is host-projection evidence, not NativeAOT or signed-WASI qualification.
EVENT_CONTEXT_EXPECTED = {
    **EVENT_WAIT_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v7',
    'profile': 'dotnet-aggregate-task-wait-candidate-v7',
    'eventWait': {**EVENT_WAIT_EXPECTED['eventWait'],
        'callerContext': 'immutable-values-owner-only-notifications-original-RunInternal',
        'capturedSiblingContext': 'original-notifications-preserved',
        'flowSuppression': 'original-CaptureForRestore-and-finally-restore',
        'contextHelpers': 4,
        'newPersistentFields': 0,
    },
    'rewrittenBodies': {**EVENT_WAIT_EXPECTED['rewrittenBodies'],
        'System.Boolean System.Threading.ManualResetEventSlim::Wait(System.Int32,System.Threading.CancellationToken)':
            'e3487699f5f350c6a7ae5080c7f8ead983848ada509ef3c7874a268464d487ae',
        'System.Threading.ExecutionContext System.Threading.ExecutionContext::LsfAggregateEventContext(System.Threading.ExecutionContext,System.Threading.IAsyncLocal)':
            'f05ad6dfc2d789070936b39826ec861cc1e195daea0ee0e8b0f2a99c71eacb1a',
        'System.Void Lsf.CompilerOwned.ManagedWorkRuntime::LsfAggregateEventDispatch(System.Object)':
            'ff6dadd8963c5072492cfb4106e2b88aa1b3c9fd747d3e6f36a5a177699c353e',
        'System.Boolean Lsf.CompilerOwned.ManagedWorkRuntime::LsfAggregateEventWait(System.Threading.ManualResetEventSlim,System.Int32,System.Threading.CancellationToken)':
            'd8a37e873055d5be001e6547cb65f1fac2802371357189cbd5599c0eccd78e76',
        'System.Boolean System.Threading.ManualResetEventSlim::LsfAggregateEventWait(System.Int32,System.Threading.CancellationToken)':
            '19d37fa1bb5ae4da46cf61195c6c2fc40cec5e0fa1690804415c1474a8f7b575'},
}

# Existing consumers of this name select the current prefetched-poll receipt.
PREFETCH_POLL_EXPECTED = EVENT_CONTEXT_EXPECTED


WAIT_ANY_CLEANUP_EXPECTED = {
    **EVENT_CONTEXT_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v8',
    'profile': 'dotnet-aggregate-task-wait-candidate-v8',
    'waitAny': {
        'originalMethods': [
            {
                'method': 'System.Int32 System.Threading.Tasks.Task::WaitAny(System.Threading.Tasks.Task[])',
                'token': 100679306, 'ilBytes': 17,
                'ilSha256': 'sha256:c107f9918397293e3cd45472b188dcf2fac104f16b070c17191d7d161eaf01d6',
            },
            {
                'method': 'System.Int32 System.Threading.Tasks.Task::WaitAny(System.Threading.Tasks.Task[],System.TimeSpan)',
                'token': 100679307, 'ilBytes': 48,
                'ilSha256': 'sha256:1899981986209022f92ac835f62c474bd9ab5587d40f5df1af3e715961d978b4',
            },
            {
                'method': 'System.Int32 System.Threading.Tasks.Task::WaitAny(System.Threading.Tasks.Task[],System.Threading.CancellationToken)',
                'token': 100679308, 'ilBytes': 9,
                'ilSha256': 'sha256:5691a37d11cc339f3aae45c40231ded7710b27dfcdf86223fa9f03f39bba2fb8',
            },
            {
                'method': 'System.Int32 System.Threading.Tasks.Task::WaitAny(System.Threading.Tasks.Task[],System.Int32)',
                'token': 100679309, 'ilBytes': 17,
                'ilSha256': 'sha256:984eb27c68e30b1bd0964ac882841d8a902ef3820332122140afedf6fc28e1f0',
            },
            {
                'method': 'System.Int32 System.Threading.Tasks.Task::WaitAny(System.Threading.Tasks.Task[],System.Int32,System.Threading.CancellationToken)',
                'token': 100679310, 'ilBytes': 9,
                'ilSha256': 'sha256:b36b4b7ea945af2625ed55cbb29d3a965f906fc4cdaec5365394ce6e51a2b2a6',
            },
            {
                'method': 'System.Int32 System.Threading.Tasks.Task::WaitAnyCore(System.Threading.Tasks.Task[],System.Int32,System.Threading.CancellationToken)',
                'token': 100679311, 'ilBytes': 129,
                'ilSha256': 'sha256:62f61eee89eba0811a4c6d9bc46c1db2b9f061bcc11f27c74f48594caeb0d7b6',
            },
        ],
        'cleanup': 'System.Void System.Threading.Tasks.TaskFactory::CommonCWAnyLogicCleanup(System.Threading.Tasks.Task`1<System.Threading.Tasks.Task>)',
        'pendingWait': 'original-choice-task-wait',
        'exceptionalExit': 'detach-original-choice-and-propagate',
        'newPersistentFields': 0,
        'rewrittenBody': '2c697f48a54869fd4a87af5da35b6a69ac0698c5880432d0c11ed3987695d205',
    },
}

MONITOR_WAIT_EXPECTED = {
    **WAIT_ANY_CLEANUP_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v9',
    'profile': 'dotnet-aggregate-task-wait-candidate-v9',
    'monitorWait': {'originalMethods': [{'method': 'System.Threading.Condition/Waiter '
                                    'System.Threading.Condition::GetWaiterForCurrentThread()',
                          'ilBytes': 28,
                          'ilSha256': 'sha256:ceea793be05815d685d768a551baaeae72f8b7b297b0bfb8459718f46b353ba6'},
                         {'method': 'System.Void System.Threading.Condition/Waiter::.ctor()',
                          'ilBytes': 19,
                          'ilSha256': 'sha256:0e0f0c75839e25267fa2a4c24a45bfd5158bd301bbc5eeeb43a74fe6f0fba631'},
                         {'method': 'System.Boolean System.Threading.Condition::Wait(System.Int32,System.Object)',
                          'ilBytes': 158,
                          'ilSha256': 'sha256:df50a90102cc8dc7607d7ca40489b6882373061e0d39495f45d6ab215aa760b4'},
                         {'method': 'System.Void System.Threading.Condition::SignalOne()',
                          'ilBytes': 56,
                          'ilSha256': 'sha256:d30fd3016e67686684930010dc18e09d519ca36f517043abcf71f4244c2e02fd'}],
     'rewrittenBodies': {'System.Threading.Condition/Waiter System.Threading.Condition::GetWaiterForCurrentThread()': '504b73c854f8b86e217bc584c6dfda3cd20a41706c35bea36407e56852b4a60a',
                         'System.Void System.Threading.Condition/Waiter::.ctor()': '504cd9c7bc68b8b61dad04de56e1315ac8f12d0a94761a4e9f9c5226795462d8',
                         'System.Boolean System.Threading.Condition::Wait(System.Int32,System.Object)': 'cf452cbc39d57247a05a9bc84157d2e8b689983f981110090d918f8235a70d64',
                         'System.Void System.Threading.Condition::SignalOne()': 'ace2a50173eb18b5dc25205c1d9d2b1f162cd6b04b101240bf76966d867dcb2d'},
     'signalField': 'System.Threading.ManualResetEventSlim System.Threading.Condition/Waiter::LsfMonitorSignal',
     'wait': 'System.Boolean '
             'Lsf.CompilerOwned.ManagedWorkRuntime::LsfWaitForMonitor(System.Threading.Condition/Waiter,System.Int32)',
     'waitBody': 'f0140d071993293d962a9376c5ba8ff6409f748f517bc02248648214658a58b9',
     'dispatchBody': '15c023ecbf213a78f37737b0f2ccb7c61be4918a1d8ce02414be1c56354b58a6'},
}


# Keep the original v9 receipt readable. The ordinary event now returns its
# own bounded wait result after its caller's execution context is restored.
TIMED_EVENT_EXPECTED = {
    **MONITOR_WAIT_EXPECTED,
    'patch': 'latent.dotnet.wait-all.v10',
    'profile': 'dotnet-aggregate-task-wait-candidate-v10',
    'eventWait': {**{key: value for key, value in MONITOR_WAIT_EXPECTED['eventWait'].items()
                     if key != 'unsupported'},
        'selection': 'zero-finite-or-infinite-with-original-cancellation-token',
        'pendingState': 'per-wait-boxed-value-tuple-original-event-timeout-token-and-observed-result'},
    'rewrittenBodies': {**MONITOR_WAIT_EXPECTED['rewrittenBodies'],
        'System.Boolean System.Threading.ManualResetEventSlim::Wait(System.Int32,System.Threading.CancellationToken)':
            '3abe059cc5f0f2d0c1a9f45276aed9183b1df56635ee780d13feddc6225f814b',
        'System.Void Lsf.CompilerOwned.ManagedWorkRuntime::LsfAggregateEventDispatch(System.Object)':
            '2c3558aadf5519262810d60189fce0623ba84efb88ee1d6966390b50df7390f6',
        'System.Boolean Lsf.CompilerOwned.ManagedWorkRuntime::LsfAggregateEventWait(System.Threading.ManualResetEventSlim,System.Int32,System.Threading.CancellationToken)':
            '500a3a67017134e16829778ee9fd177fd54f74ed910e0f6a5e06e8dbff6a58ab',
    },
}


def validate(value):
    expected = (TIMED_EVENT_EXPECTED if type(value) is dict
                and value.get('patch') == TIMED_EVENT_EXPECTED['patch'] else
                MONITOR_WAIT_EXPECTED if type(value) is dict
                and value.get('patch') == MONITOR_WAIT_EXPECTED['patch'] else
                WAIT_ANY_CLEANUP_EXPECTED if type(value) is dict
                and value.get('patch') == WAIT_ANY_CLEANUP_EXPECTED['patch'] else
                PREFETCH_POLL_EXPECTED if type(value) is dict
                and value.get('patch') == PREFETCH_POLL_EXPECTED['patch'] else
                EVENT_WAIT_EXPECTED if type(value) is dict
                and value.get('patch') == EVENT_WAIT_EXPECTED['patch'] else
                COMPLETED_SINGLE_EXPECTED if type(value) is dict
                and value.get('patch') == COMPLETED_SINGLE_EXPECTED['patch'] else
                FINITE_NESTING_EXPECTED if type(value) is dict
                and value.get('patch') == FINITE_NESTING_EXPECTED['patch'] else
                PREFETCH_POLL_V3_EXPECTED if type(value) is dict
                and value.get('patch') == PREFETCH_POLL_V3_EXPECTED['patch'] else EXPECTED)
    if not exact(value, expected):
        raise ValueError('task-wait-aggregate-rewrite-receipt')
