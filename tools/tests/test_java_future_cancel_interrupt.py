"""Qualification wiring and failure propagation, not Java guest execution proof."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import qualify_java_fibers as subject


class FutureCancellationControl(unittest.TestCase):
    def test_every_selected_mode_runs_in_a_fresh_owned_process(self):
        calls = []
        classes = Path('compiled-private-source')

        def run(stage, *argv):
            calls.append((stage, argv))
            implementation, mode = argv[-2:]
            return f'future-cancel-interrupt {implementation} {mode} passed\n'

        compiler = SimpleNamespace(run=run)
        receipt = subject.future_cancel_interrupt_control(compiler, classes)
        expected = {
            'jdk': list(subject.FUTURE_CANCEL_INTERRUPT_CASES),
            'source': [*subject.FUTURE_CANCEL_INTERRUPT_CASES, *subject.FUTURE_CANCEL_SETTLEMENT_CASES],
        }
        self.assertEqual(receipt, {'status': 'JDK-and-SDK-source-controls-passed', 'cases': expected,
            'componentExecutionPerformed': False, 'actualGuestBindingsUsed': False})
        self.assertEqual(len(calls), sum(map(len, expected.values())))
        self.assertEqual(len({stage for stage, _ in calls}), len(calls))
        index = 0
        for implementation, modes in expected.items():
            for mode in modes:
                self.assertEqual(calls[index], ('future-cancel-interrupt-' + implementation + '-' + mode,
                    ('java', '-Xmx256m', '-cp', classes,
                     'dev.latent.guest.runtime.concurrent.FutureTaskInterruptFailureControl', implementation, mode)))
                index += 1
        self.assertFalse(set(expected['jdk']) & set(subject.FUTURE_CANCEL_SETTLEMENT_CASES))

    def test_missing_wrong_duplicate_or_skipped_success_is_refused(self):
        first = subject.FUTURE_CANCEL_INTERRUPT_CASES[0]
        marker = f'future-cancel-interrupt jdk {first} passed'
        for text in ('', 'SKIPPED', marker.replace('jdk', 'source'), marker.replace(first, 'normal'),
                     marker + '\n' + marker, marker + '\nFAIL'):
            with self.subTest(text=text):
                calls = []

                def run(stage, *argv):
                    calls.append(stage)
                    return text

                with self.assertRaisesRegex(ValueError, 'Java future cancellation control did not complete'):
                    subject.future_cancel_interrupt_control(SimpleNamespace(run=run), Path('classes'))
                self.assertEqual(len(calls), 1)

    def test_process_error_is_not_relabelled_or_retried(self):
        for implementation, mode in (('jdk', 'before-runtime'), ('source', 'after-error'),
                                     ('source', 'refused'), ('source', 'lost-ack')):
            with self.subTest(implementation=implementation, mode=mode):
                failure = RuntimeError('owned-process-failed')
                calls = []

                def run(stage, *argv):
                    calls.append((argv[-2], argv[-1]))
                    if calls[-1] == (implementation, mode):
                        raise failure
                    return f'future-cancel-interrupt {argv[-2]} {argv[-1]} passed'

                with self.assertRaises(RuntimeError) as caught:
                    subject.future_cancel_interrupt_control(SimpleNamespace(run=run), Path('classes'))
                self.assertIs(caught.exception, failure)
                self.assertEqual(calls[-1], (implementation, mode))
                self.assertEqual(calls.count((implementation, mode)), 1)

    def test_scheduled_owner_compiles_control_and_propagates_matrix_failure(self):
        """The production owner, not an alternate test entry point, selects the matrix."""
        calls = []
        sdk = subject.ROOT / 'sdk/java-guest'
        control = sdk / 'fibers/conformance/compiler/scheduled-source-control/FutureTaskInterruptFailureControl.java'
        managed_factory_modes = ('capacity', 'nested-throw', 'nested-null', 'shutdown-thread', 'shutdown-null',
                                 'shutdown-throw', 'graceful-null', 'graceful-thread', 'graceful-queue-denied',
                                 'graceful-queue-lost', 'graceful-result-denied', 'graceful-result-lost',
                                 'graceful-executor-denied', 'graceful-executor-lost', 'graceful-nested',
                                 'graceful-nested-thread', 'graceful-shared-result', 'graceful-completable', 'graceful-running-null',
                                 'graceful-running-thread', 'uncertain-denied', 'uncertain-lost')
        managed_null_modes = ('unavailable', 'immediate-recovery', 'later-recovery', 'fallback-throw',
                              'nested-fallback-throw', 'fallback-completable', 'fallback-start-failure',
                              'fallback-start-uncertain', 'fallback-live-thread', 'cached-null', 'existing-worker',
                              'preferred-running-shutdown', 'preferred-withdrawn', 'preference-exhaustion',
                              'nested-initial-withdrawal', 'nested-initial-fallback-throw', 'nested-initial-shutdown',
                              'nested-initial-rotation-failure', 'nested-outer-already-running',
                              'fallback-shutdown', 'fallback-denied', 'fallback-lost')
        obtrude_modes = ('queued', 'queued-queue-denied', 'queued-queue-lost', 'queued-result-denied',
                         'queued-result-lost', 'running-value', 'running-error', 'waiting-value', 'waiting-error')
        default_async_modes = ('accept', 'run', 'accept-both', 'run-both', 'accept-either', 'early', 'run-throw', 'both-throw',
                               'null-default', 'invalid-null', 'invalid-default-throw')
        minimal_modes = ('copies', 'queue', 'result', 'rollback-denied', 'rollback-lost', 'copy-denied', 'running')
        interrupt_monitor_modes = ('run', 'reset', 'denied', 'lost')
        managed_status_modes = ('denied', 'lost', 'inflight', 'running')
        scheduled_status_modes = ('denied', 'lost', 'inflight', 'running')
        factory_concurrency_modes = ('shutdown', 'denied', 'claim', 'replacement', 'uncertain-start', 'graceful-failure', 'graceful-denied', 'graceful-lost', 'manual')
        managed_first_modes = ('immediate', 'graceful', 'denied', 'lost', 'committed', 'null', 'throw',
            'definite-start', 'uncertain-start', 'transfer-before', 'transfer-after', 'transfer-withdraw',
            'transfer-withdraw-denied', 'transfer-withdraw-lost', 'transfer-withdraw-swallow', 'transfer-claim',
            'duplicate-unstarted')
        managed_first_modes += tuple(pool + '-' + mode for pool in ('fixed', 'cached') for mode in (
            'queue-admission', 'result-admission', 'admission-denied', 'admission-lost', 'result-denied', 'result-lost',
            'admission-capacity', 'queue-refused', 'result-refused', 'queue-unknown', 'result-unknown', 'queue-now', 'result-now', 'prepoisoned'))
        managed_first_modes += tuple('cached-transfer-' + mode for mode in
            ('before', 'after', 'withdraw', 'withdraw-denied', 'withdraw-lost', 'withdraw-swallow'))
        cached_factory_modes = ('graceful', 'immediate', 'denied', 'lost', 'null', 'throw', 'definite-start',
                                'uncertain-start', 'duplicate', 'live-thread', 'replacement', 'replacement-null', 'replacement-throw')
        cached_handoff_modes = ('graceful', 'immediate', 'cancel', 'queue-denied', 'queue-lost',
                                'interrupt-throws', 'idle-registry-lost', 'two', 'not-idle', 'default-async')
        new_reference_stages = ('scheduled-periodic-validation-reference-jdk', 'scheduled-null-factory-reference-jdk',
            'scheduled-throw-factory-reference-jdk', 'manual-periodic-throw-reference-jdk',
            'managed-reentrant-factory-reference-jdk', 'completable-obtrude-reference-jdk',
            'completable-default-async-reference-jdk', 'completable-minimal-reference-jdk',
            'future-task-interrupt-monitor-reference-jdk', 'managed-null-factory-reference-jdk',
            'managed-executor-status-reference-jdk', 'scheduled-executor-status-reference-jdk',
            'scheduled-factory-concurrency-reference-jdk', 'managed-first-admission-reference-jdk', 'managed-cached-factory-reference-jdk')
        new_source_stages = ('completable-obtrude-source', *('completable-obtrude-owner-' + mode for mode in obtrude_modes),
            'completable-default-async-source', *('completable-default-async-owner-' + mode for mode in default_async_modes),
            'completable-minimal-source', *('completable-minimal-owner-' + mode for mode in minimal_modes),
            'future-task-interrupt-monitor-source', *('future-task-interrupt-monitor-owner-' + mode for mode in interrupt_monitor_modes),
            'scheduled-periodic-validation-source', 'scheduled-null-factory-source',
            'scheduled-throw-factory-source', 'manual-periodic-throw-source', 'managed-reentrant-factory-source',
            *('managed-reentrant-factory-owner-' + mode for mode in managed_factory_modes),
            'managed-first-admission-source', *('managed-first-admission-owner-' + mode for mode in managed_first_modes),
            'managed-cached-factory-source', *('managed-cached-factory-owner-' + mode for mode in cached_factory_modes),
            *('managed-cached-handoff-owner-' + mode for mode in cached_handoff_modes),
            'managed-null-factory-source', *('managed-null-factory-owner-' + mode for mode in managed_null_modes),
            'managed-executor-status-source', *('managed-executor-status-owner-' + mode for mode in managed_status_modes),
            'scheduled-executor-status-source', *('scheduled-executor-status-owner-' + mode for mode in scheduled_status_modes),
            'scheduled-factory-concurrency-source', *('scheduled-factory-concurrency-owner-' + mode for mode in factory_concurrency_modes))

        def run(stage, *argv):
            calls.append((stage, argv))
            if stage == 'scheduled-stopped-reference-jdk':
                return ('SCHEDULED_STOPPED_REFERENCE PASS delayed;fixed-rate;fixed-delay;nested;future;'
                    'running;shutdown;shutdown-policy;physical-runner;worker-capacity;factory-failure-retry')
            if stage == 'scheduled-periodic-reference-jdk':
                return ('SCHEDULED_PERIODIC_REFERENCE PASS fixed-rate;fixed-delay;reentrant;failure;self-cancel;'
                    'concurrent-manual;concurrent-worker;shutdown;continue-policy')
            if stage in ('scheduled-periodic-validation-reference-jdk', 'scheduled-periodic-validation-source'):
                return 'SCHEDULED_PERIODIC_VALIDATION PASS null-task;null-unit;nonpositive;open;shutdown'
            if stage in ('scheduled-null-factory-reference-jdk', 'scheduled-null-factory-source'):
                return 'SCHEDULED_NULL_FACTORY PASS accepted;recovery;cancel;shutdown-now;reentrant'
            if stage in ('scheduled-throw-factory-reference-jdk', 'scheduled-throw-factory-source'):
                return ('SCHEDULED_THROW_FACTORY PASS accepted;recovery;withdraw;reentrant-shutdown;'
                        'completable;submission-apis;wake-existing')
            if stage in ('manual-periodic-throw-reference-jdk', 'manual-periodic-throw-source'):
                return 'MANUAL_PERIODIC_THROW PASS fixed-rate;fixed-delay;error;copies;reentrant'
            if stage in ('managed-reentrant-factory-reference-jdk', 'managed-reentrant-factory-source'):
                return 'MANAGED_REENTRANT_FACTORY PASS fixed-one;single;fixed-two;cached;graceful-sole'
            if stage in ('managed-first-admission-reference-jdk', 'managed-first-admission-source'):
                return ('MANAGED_FIRST_ADMISSION PASS nested;graceful;immediate;committed;null;throw;'
                        'fallback-shutdown;older;two-firsts;active-worker')
            if stage.startswith('managed-first-admission-owner-'):
                return 'MANAGED_FIRST_ADMISSION_OWNER PASS ' + argv[-1]
            if stage in ('managed-cached-factory-reference-jdk', 'managed-cached-factory-source'):
                return ('MANAGED_CACHED_FACTORY PASS nested;shutdown-thread-null-throw;refusal;committed;'
                        'idle-reuse;growth;concurrent-reservations;idle-shutdown-handoff;two-handoffs;live-thread;factory-names')
            if stage.startswith('managed-cached-factory-owner-'):
                return 'MANAGED_CACHED_FACTORY_OWNER PASS ' + argv[-1]
            if stage.startswith('managed-cached-handoff-owner-'):
                return 'MANAGED_CACHED_HANDOFF_OWNER PASS ' + argv[-1]
            if stage in ('completable-obtrude-reference-jdk', 'completable-obtrude-source'):
                return ('COMPLETABLE_OBTRUDE_REFERENCE PASS observers;overwrite;exception-identity;'
                        'cancellation;overrides;deferred;waiting-destination;running')
            if stage.startswith('completable-obtrude-owner-'):
                return 'COMPLETABLE_OBTRUDE_OWNER PASS ' + argv[-1]
            if stage in ('completable-default-async-reference-jdk', 'completable-default-async-source'):
                return ('COMPLETABLE_DEFAULT_ASYNC_REFERENCE PASS pending;ready;five-overloads;'
                        'default-executor;null-default;invalid-order;factory;explicit-virtual')
            if stage.startswith('completable-default-async-owner-'):
                return 'COMPLETABLE_DEFAULT_ASYNC_OWNER PASS ' + argv[-1]
            if stage in ('completable-minimal-reference-jdk', 'completable-minimal-source'):
                return 'COMPLETABLE_MINIMAL_STAGE PASS restriction;factories;copies;composition;failure;cancel'
            if stage.startswith('completable-minimal-owner-'):
                return 'COMPLETABLE_MINIMAL_STAGE_OWNER PASS ' + argv[-1]
            if stage in ('future-task-interrupt-monitor-reference-jdk', 'future-task-interrupt-monitor-source'):
                return 'FUTURE_TASK_INTERRUPT_MONITOR PASS visible;run-handoff;reset-handoff'
            if stage.startswith('future-task-interrupt-monitor-owner-'):
                return 'FUTURE_TASK_INTERRUPT_MONITOR_OWNER PASS ' + argv[-1]
            if stage.startswith('managed-reentrant-factory-owner-'):
                return 'MANAGED_REENTRANT_FACTORY_OWNER PASS ' + argv[-1]
            if stage in ('managed-null-factory-reference-jdk', 'managed-null-factory-source'):
                return ('MANAGED_NULL_FACTORY PASS fixed;single;two-attempts;recovery;fallback-throw;'
                        'existing-worker;nested;nested-initial-order;nested-fallback-throw;cached-rejection;completable;live-thread;recovery-order;reentrant-recovery-order')
            if stage.startswith('managed-null-factory-owner-'):
                return 'MANAGED_NULL_FACTORY_OWNER PASS ' + argv[-1]
            if stage in ('managed-executor-status-reference-jdk', 'managed-executor-status-source'):
                return 'MANAGED_EXECUTOR_STATUS PASS open;shutdown;terminated;interrupt-hook'
            if stage.startswith('managed-executor-status-owner-'):
                return 'MANAGED_EXECUTOR_STATUS_OWNER PASS ' + argv[-1]
            if stage in ('scheduled-executor-status-reference-jdk', 'scheduled-executor-status-source'):
                return 'SCHEDULED_EXECUTOR_STATUS PASS open;shutdown;terminated;interrupt-hook'
            if stage.startswith('scheduled-executor-status-owner-'):
                return 'SCHEDULED_EXECUTOR_STATUS_OWNER PASS ' + argv[-1]
            if stage in ('scheduled-factory-concurrency-reference-jdk', 'scheduled-factory-concurrency-source'):
                return ('SCHEDULED_FACTORY_CONCURRENCY PASS nested;shutdown;shutdown-throw;'
                        'graceful-pruned;null-recovery;throw-recovery')
            if stage.startswith('scheduled-factory-concurrency-owner-'):
                return 'SCHEDULED_FACTORY_CONCURRENCY_OWNER PASS ' + argv[-1]
            if stage in ('executor-invoke-interrupt-reference-jdk', 'executor-invoke-interrupt-source'):
                return ('EXECUTOR_INVOKE_INTERRUPT PASS preinterrupted-ready;empty;zero;pending-cancel;'
                    'blocked-interrupt')
            if stage == 'executor-invoke-interrupt-owner':
                return 'EXECUTOR_INVOKE_INTERRUPT_OWNER PASS all;any;queued-until-drain;delivery-held'
            if stage in ('executor-await-termination-reference-jdk', 'executor-await-termination-source'):
                return 'EXECUTOR_AWAIT_TERMINATION PASS zero;negative;positive;terminated;blocked-interrupt;override'
            if stage == 'executor-await-termination-owner':
                return 'EXECUTOR_AWAIT_TERMINATION_OWNER PASS managed;scheduled;owners-held-until-worker-return;override'
            if stage in ('future-task-null-failure-reference-jdk', 'future-task-null-failure-source'):
                return 'FUTURE_TASK_NULL_FAILURE PASS pending;null-success;terminal-noop;nonnull;blocked-getter'
            if stage == 'future-task-null-failure-owner':
                return 'FUTURE_TASK_NULL_FAILURE_OWNER PASS original-result-held-until-runner-exit'
            if stage in ('future-task-monitor-reference-jdk', 'future-task-monitor-source'):
                return 'FUTURE_TASK_MONITOR_REFERENCE PASS run;cancel;completed-get;executor;scheduled-cancel;failed-get-callback'
            if stage == 'future-task-monitor-owner':
                return 'FUTURE_TASK_MONITOR_OWNER PASS managed;active-owners;scheduled;retired-under-public-monitor;failure-owner'
            if stage in ('default-executor-monitor-reference-jdk', 'default-executor-monitor-source'):
                return 'DEFAULT_EXECUTOR_MONITOR_REFERENCE PASS cold;warm'
            if stage.startswith('default-executor-monitor-owner-'):
                return 'DEFAULT_EXECUTOR_OWNER PASS ' + argv[-1]
            if stage.endswith('-compile'):
                return ''
            raise AssertionError('execution continued after the failed matrix')

        compiler = SimpleNamespace(sdk=sdk, run=run)
        failure = RuntimeError('cancellation-control-failed')
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(subject, 'future_cancel_interrupt_control', side_effect=failure) as matrix:
            output = Path(temporary) / 'source'
            with self.assertRaises(RuntimeError) as caught:
                subject.scheduled_source_control(compiler, output)
            self.assertIs(caught.exception, failure)
            matrix.assert_called_once_with(compiler, output)
        source_compile = next(index for index, (stage, _) in enumerate(calls) if stage == 'scheduled-source-compile')
        self.assertEqual([stage for stage, _ in calls[source_compile:]], ['scheduled-source-compile', *new_source_stages,
            'executor-invoke-interrupt-source', 'executor-invoke-interrupt-owner',
            'executor-await-termination-source', 'executor-await-termination-owner',
            'future-task-null-failure-source', 'future-task-null-failure-owner',
            'future-task-monitor-source', 'future-task-monitor-owner', 'default-executor-monitor-source',
            'default-executor-monitor-owner-denied', 'default-executor-monitor-owner-manage',
            'default-executor-monitor-owner-uncertain', 'default-executor-monitor-owner-concurrent',
            'default-executor-monitor-owner-rejection-lock'])
        self.assertIn('executor-invoke-interrupt-reference-jdk', [stage for stage, _ in calls])
        self.assertIn('executor-await-termination-reference-jdk', [stage for stage, _ in calls])
        self.assertIn('future-task-null-failure-reference-jdk', [stage for stage, _ in calls])
        self.assertIn('future-task-monitor-reference-jdk', [stage for stage, _ in calls])
        self.assertIn('default-executor-monitor-reference-jdk', [stage for stage, _ in calls])
        argv = calls[source_compile][1]
        self.assertEqual(argv[:4], ('javac', '-proc:none', '--release', '25'))
        self.assertEqual(argv.count(control), 1)
        self.assertIn(sdk / 'fibers/dev/latent/guest/runtime/concurrent/FutureTask.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ExecutorInvokeInterruptOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ExecutorAwaitTerminationOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/FutureTaskNullFailureOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/FutureTaskMonitorOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/DefaultExecutorOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ExecutorInvokeAllOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/CompletableObtrudeOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/CompletableDefaultAsyncOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/CompletableMinimalStageOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/FutureTaskInterruptMonitorOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedExecutorStatusOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ScheduledExecutorStatusOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ScheduledFactoryConcurrencyOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedFirstAdmissionOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedCachedFactoryOwnerControl.java', argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedCachedHandoffOwnerControl.java', argv)
        for stage in new_reference_stages:
            self.assertIn(stage, [name for name, _ in calls])
        reference_argv = next(args for stage, args in calls if stage == 'scheduled-stopped-reference-compile')
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ExecutorInvokeAllWaitReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/CompletableObtrudeReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/CompletableDefaultAsyncReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/CompletableMinimalStageReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/FutureTaskInterruptMonitorReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedExecutorStatusReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ScheduledExecutorStatusReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ScheduledFactoryConcurrencyReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedFirstAdmissionReferenceControl.java',
                      reference_argv)
        self.assertIn(sdk / 'fibers/conformance/compiler/scheduled-source-control/ManagedCachedFactoryReferenceControl.java',
                      reference_argv)
        for missing in ('executor-invoke-interrupt-reference-jdk', 'executor-invoke-interrupt-source',
                        'executor-invoke-interrupt-owner', 'executor-await-termination-reference-jdk',
                        'executor-await-termination-source', 'executor-await-termination-owner',
                        'future-task-null-failure-reference-jdk', 'future-task-null-failure-source',
                        'future-task-null-failure-owner', 'future-task-monitor-reference-jdk',
                        'future-task-monitor-source', 'future-task-monitor-owner',
                        'default-executor-monitor-reference-jdk', 'default-executor-monitor-source',
                        'default-executor-monitor-owner-denied', 'default-executor-monitor-owner-manage',
                        'default-executor-monitor-owner-uncertain', 'default-executor-monitor-owner-concurrent',
                        'default-executor-monitor-owner-rejection-lock'):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as temporary, \
                    patch.object(subject, 'future_cancel_interrupt_control') as matrix:
                def incomplete(stage, *arguments):
                    return 'SKIPPED' if stage == missing else run(stage, *arguments)
                incomplete_compiler = SimpleNamespace(sdk=sdk, run=incomplete)
                with self.assertRaisesRegex(ValueError, 'Java (executor (invoke|termination)|future task null failure|FutureTask monitor|default executor monitor) .*'):
                    subject.scheduled_source_control(incomplete_compiler, Path(temporary) / 'source')
                matrix.assert_not_called()
        for missing in (*new_reference_stages, *new_source_stages):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as temporary, \
                    patch.object(subject, 'future_cancel_interrupt_control') as matrix:
                def incomplete(stage, *arguments):
                    return 'SKIPPED' if stage == missing else run(stage, *arguments)
                incomplete_compiler = SimpleNamespace(sdk=sdk, run=incomplete)
                with self.assertRaisesRegex(ValueError, 'Java (periodic validation|null-factory|throwing-factory|manual periodic|managed|scheduled executor status|scheduled factory concurrency|completable obtrude|completable default async|completable minimal|future task interrupt monitor).* (did not complete|differs from reference)'):
                    subject.scheduled_source_control(incomplete_compiler, Path(temporary) / 'source')
                matrix.assert_not_called()

    def test_missing_control_is_refused_before_compilation_or_execution(self):
        sdk = subject.ROOT / 'sdk/java-guest'
        original = subject.read_file

        def read(path, *args):
            if path.name == 'FutureTaskInterruptFailureControl.java':
                raise FileNotFoundError('missing-cancellation-control')
            return original(path, *args)

        with tempfile.TemporaryDirectory() as temporary, patch.object(subject, 'read_file', side_effect=read), \
                patch.object(subject, 'future_cancel_interrupt_control') as matrix:
            calls = []
            compiler = SimpleNamespace(sdk=sdk, run=lambda *args: calls.append(args))
            output = Path(temporary) / 'source'
            with self.assertRaisesRegex(FileNotFoundError, 'missing-cancellation-control'):
                subject.scheduled_source_control(compiler, output)
            matrix.assert_not_called()
            self.assertEqual(calls, [])
            self.assertFalse(output.exists())


class ScheduledReadyShutdownControl(unittest.TestCase):
    @staticmethod
    def receipt(stage):
        if stage in ('scheduled-ready-shutdown-jdk', 'scheduled-ready-shutdown-source'):
            return 'SCHEDULED_READY_SHUTDOWN PASS disabled;changed;elapsed;default;periodic;owners'
        if stage in ('scheduled-ready-clock-compile', 'scheduled-ready-manual-clock-compile'): return ''
        if stage == 'scheduled-ready-clock-boundary':
            return ('boundary=49:cancelled=true:held=1:1:1:active=none:final=0:0:0\n'
                    'boundary=50:cancelled=false:held=1:2:2:active=1:1:1:final=0:0:0\n'
                    'boundary=51:cancelled=false:held=1:2:2:active=1:1:1:final=0:0:0')
        if stage == 'scheduled-ready-clock-failure':
            return 'clock-failure=propagated:held=1:1:1:laterCancelled=true:final=0:0:0'
        if stage == 'scheduled-ready-clock-post': return 'normal-post:clock-unread;all-settled-once'
        if stage == 'scheduled-ready-clock-manual': return 'manual-post:result-held-until-caller-return;all-settled-once'
        raise AssertionError(stage)

    @staticmethod
    def sources():
        fibers = subject.ROOT / 'sdk/java-guest/fibers'
        return (sorted((fibers / 'dev/latent/guest/runtime/concurrent').glob('*.java')),
                fibers / 'conformance/compiler/scheduled-source-control')

    def run_control(self, root, run):
        ports, private = self.sources()
        output = root / 'source'; output.mkdir()
        return subject.scheduled_ready_shutdown_control(SimpleNamespace(run=run), output, root / 'reference', ports, private)

    def test_all_selected_receipts_and_limits(self):
        calls = []
        def run(stage, *args):
            calls.append(stage)
            return self.receipt(stage)
        with tempfile.TemporaryDirectory() as temporary:
            report = self.run_control(Path(temporary), run)
        self.assertEqual(calls, ['scheduled-ready-shutdown-jdk', 'scheduled-ready-shutdown-source',
            'scheduled-ready-clock-compile', 'scheduled-ready-clock-boundary', 'scheduled-ready-clock-failure',
            'scheduled-ready-clock-post', 'scheduled-ready-manual-clock-compile', 'scheduled-ready-clock-manual'])
        self.assertEqual(report, {'status': 'JDK-and-SDK-source-controls-passed', 'clockFailure': 'synthetic-host-only',
            'postDequeue': 'normal-and-manual-source-ledger-passed',
            'componentExecutionPerformed': False, 'actualGuestBindingsUsed': False})

    def test_missing_and_wrong_receipts_fail_closed(self):
        for stage in ('scheduled-ready-shutdown-jdk', 'scheduled-ready-shutdown-source',
                      'scheduled-ready-clock-boundary', 'scheduled-ready-clock-failure',
                      'scheduled-ready-clock-post', 'scheduled-ready-clock-manual'):
            for bad in ('', 'SKIPPED'):
                with self.subTest(stage=stage, bad=bad), tempfile.TemporaryDirectory() as temporary:
                    calls = []
                    def run(actual, *args):
                        calls.append(actual)
                        return bad if actual == stage else self.receipt(actual)
                    with self.assertRaisesRegex(ValueError, 'Java scheduled (ready|post-dequeue|manual post-dequeue) .*control did not complete'):
                        self.run_control(Path(temporary), run)
                    self.assertEqual(calls[-1], stage)

    def test_changed_clock_hook_is_rejected_before_clock_compile(self):
        original = subject.read_file
        def read(path, *args):
            raw = original(path, *args)
            if path.name == 'ScheduledThreadPoolExecutor.java':
                return raw.replace(b'private long elapsed() { return System.nanoTime() - origin; }', b'changed clock')
            return raw
        calls = []
        def run(stage, *args):
            calls.append(stage)
            return self.receipt(stage)
        with tempfile.TemporaryDirectory() as temporary, patch.object(subject, 'read_file', side_effect=read):
            with self.assertRaisesRegex(ValueError, 'clock source is ambiguous'):
                self.run_control(Path(temporary), run)
        self.assertEqual(calls, ['scheduled-ready-shutdown-jdk', 'scheduled-ready-shutdown-source'])

    def test_changed_dequeue_hook_is_rejected_before_manual_compile(self):
        original = subject.read_file
        def read(path, *args):
            raw = original(path, *args)
            if path.name == 'ScheduledThreadPoolExecutor.java':
                self.assertEqual(raw.count(b'running++;'), 1)
                return raw.replace(b'running++;', b'running += 1;')
            return raw
        calls = []
        def run(stage, *args):
            calls.append(stage)
            return self.receipt(stage)
        with tempfile.TemporaryDirectory() as temporary, patch.object(subject, 'read_file', side_effect=read):
            with self.assertRaisesRegex(ValueError, 'dequeue source is ambiguous'):
                self.run_control(Path(temporary), run)
        self.assertEqual(calls[-1], 'scheduled-ready-clock-post')
        self.assertNotIn('scheduled-ready-manual-clock-compile', calls)


class ScheduledNoopCancellationControl(unittest.TestCase):
    @staticmethod
    def receipt(stage):
        if stage in ('scheduled-noop-cancel-jdk', 'scheduled-noop-cancel-source'):
            return 'SCHEDULED_NOOP_CANCEL_REFERENCE PASS completed;cancelled;public-monitor;default-retention;eager-removal;purge'
        owners = {
            'retained-root': 'retained-root:one-physical-lease-zero-callbacks',
            'retained-expiry': 'retained-expiry:original-deadline-other-occurrence-retained',
            'retained-purge': 'retained-purge:one-physical-lease-zero-callbacks',
            'retained-failure': 'retained-failure:original-lease-fenced-once',
            'copy': 'completed-copy:cancel=false:withdrawn=true:settled-once=true',
            'cancelled': 'cancelled:returnedWhileHeld=true:settled-once=true',
            'running': 'running:returnedWhileHeld=false:original-owners-held=true:settled-once=true',
            'manual': 'manual:returnedWhileHeld=true:result-held=true:settled-once=true',
            'refused': 'refused:returnedWhileHeld=true:poisoned=true:original-retained=true:attempts=1',
            'lost': 'lost:returnedWhileHeld=true:poisoned=true:original-retained=true:attempts=1'}
        if stage.startswith('scheduled-noop-owner-'): return owners[stage.removeprefix('scheduled-noop-owner-')]
        inflight = {'success': ('0:0:0', 'false'), 'refused': ('1:1:0', 'true'), 'lost': ('1:0:0', 'true')}
        if stage.startswith('scheduled-noop-inflight-'):
            mode = stage.removeprefix('scheduled-noop-inflight-'); remaining, poisoned = inflight[mode]
            return (mode + ':secondReturnedWhileSettlementPending=true:held=1:1:0:settlementAttempts=1:poisoned='
                    + poisoned + ':remaining=' + remaining)
        raise AssertionError(stage)

    def test_all_selected_receipts_and_limits(self):
        calls = []
        def run(stage, *args):
            calls.append(stage)
            return self.receipt(stage)
        report = subject.scheduled_noop_cancel_control(SimpleNamespace(run=run), Path('source'), Path('reference'))
        self.assertEqual(calls, ['scheduled-noop-cancel-jdk', 'scheduled-noop-cancel-source',
            'scheduled-noop-owner-retained-root', 'scheduled-noop-owner-retained-expiry',
            'scheduled-noop-owner-retained-purge', 'scheduled-noop-owner-retained-failure',
            'scheduled-noop-owner-copy', 'scheduled-noop-owner-cancelled', 'scheduled-noop-owner-running',
            'scheduled-noop-owner-manual', 'scheduled-noop-owner-refused', 'scheduled-noop-owner-lost', 'scheduled-noop-inflight-success',
            'scheduled-noop-inflight-refused', 'scheduled-noop-inflight-lost'])
        self.assertEqual(report, {'status': 'JDK-and-SDK-source-controls-passed', 'inflight': 'synthetic-host-only',
            'componentExecutionPerformed': False, 'actualGuestBindingsUsed': False})

    def test_missing_and_wrong_receipts_fail_closed(self):
        for stage in ('scheduled-noop-cancel-jdk', 'scheduled-noop-cancel-source',
                      'scheduled-noop-owner-retained-root', 'scheduled-noop-owner-retained-expiry',
                      'scheduled-noop-owner-retained-purge', 'scheduled-noop-owner-retained-failure', 'scheduled-noop-owner-copy',
                      'scheduled-noop-owner-cancelled', 'scheduled-noop-owner-running', 'scheduled-noop-owner-manual', 'scheduled-noop-owner-refused',
                      'scheduled-noop-owner-lost', 'scheduled-noop-inflight-success', 'scheduled-noop-inflight-refused',
                      'scheduled-noop-inflight-lost'):
            for bad in ('', 'SKIPPED'):
                with self.subTest(stage=stage, bad=bad):
                    calls = []
                    def run(actual, *args):
                        calls.append(actual)
                        return bad if actual == stage else self.receipt(actual)
                    with self.assertRaisesRegex(ValueError, 'Java scheduled no-op .* control did not complete'):
                        subject.scheduled_noop_cancel_control(SimpleNamespace(run=run), Path('source'), Path('reference'))
                    self.assertEqual(calls[-1], stage)

    def test_process_failure_is_propagated_without_retry(self):
        failure = RuntimeError('owned-process-failed');calls = []
        def run(stage, *args):
            calls.append(stage)
            if stage == 'scheduled-noop-inflight-refused': raise failure
            return self.receipt(stage)
        with self.assertRaises(RuntimeError) as caught:
            subject.scheduled_noop_cancel_control(SimpleNamespace(run=run), Path('source'), Path('reference'))
        self.assertIs(caught.exception, failure)
        self.assertEqual(calls.count('scheduled-noop-inflight-refused'), 1)
        self.assertNotIn('scheduled-noop-inflight-lost', calls)


class ExecutorInvokeAllWaitControl(unittest.TestCase):
    @staticmethod
    def receipt(stage):
        if stage in ('executor-invoke-all-wait-jdk', 'executor-invoke-all-wait-source'):
            return ('INVOKE_ALL_WAIT PASS completed;subclass;late;negative-get;timeout-suffix;'
                    'exception;done-failure;nonpositive;first-submission;untimed-order')
        if stage in ('executor-invoke-all-owner-timeout', 'executor-invoke-all-owner-optimistic',
                     'executor-invoke-all-owner-prefix', 'executor-invoke-all-owner-first-prepared',
                     'executor-invoke-all-owner-construction-failure', 'executor-invoke-all-owner-accept-then-throw'):
            mode = stage.removeprefix('executor-invoke-all-owner-')
            return ('INVOKE_ALL_OWNER ' + mode + ' held=1:1:' + ('1' if mode == 'prefix' else '0')
                    + ' retired=0:0:0 result-settle=1')
        raise AssertionError(stage)

    def test_original_source_and_owner_cases_are_required(self):
        calls = []
        def run(stage, *args):
            calls.append((stage, args)); return self.receipt(stage)
        report = subject.executor_invoke_all_wait_control(SimpleNamespace(run=run), Path('source'), Path('jdk'))
        self.assertEqual([stage for stage, _ in calls], ['executor-invoke-all-wait-jdk',
            'executor-invoke-all-wait-source', 'executor-invoke-all-owner-timeout',
            'executor-invoke-all-owner-optimistic', 'executor-invoke-all-owner-prefix',
            'executor-invoke-all-owner-first-prepared', 'executor-invoke-all-owner-construction-failure',
            'executor-invoke-all-owner-accept-then-throw'])
        self.assertEqual(calls[0][1], ('java', '-Xmx256m', '-cp', Path('jdk'),
                                      'ExecutorInvokeAllWaitReferenceControl'))
        self.assertEqual(calls[1][1], ('java', '-Xmx256m', '-cp', Path('source'),
                                      'ExecutorInvokeAllWaitReferenceControl'))
        self.assertEqual(calls[2][1][-2:], ('ExecutorInvokeAllOwnerControl', 'timeout'))
        self.assertEqual(calls[3][1][-2:], ('ExecutorInvokeAllOwnerControl', 'optimistic'))
        self.assertEqual(calls[4][1][-2:], ('ExecutorInvokeAllOwnerControl', 'prefix'))
        self.assertEqual(calls[5][1][-2:], ('ExecutorInvokeAllOwnerControl', 'first-prepared'))
        self.assertEqual(calls[6][1][-2:], ('ExecutorInvokeAllOwnerControl', 'construction-failure'))
        self.assertEqual(calls[7][1][-2:], ('ExecutorInvokeAllOwnerControl', 'accept-then-throw'))
        self.assertEqual(report, {'status': 'JDK-and-SDK-source-controls-passed',
            'ownership': 'synthetic-host-ledger-only', 'firstSubmissionDeadline': 'original-positive-then-elapsed',
            'untimedSubmissionOrder': 'construct-record-submit',
            'componentExecutionPerformed': False, 'actualGuestBindingsUsed': False})

    def test_missing_wrong_and_duplicate_receipts_fail_closed(self):
        stages = ('executor-invoke-all-wait-jdk', 'executor-invoke-all-wait-source',
                  'executor-invoke-all-owner-timeout', 'executor-invoke-all-owner-optimistic',
                  'executor-invoke-all-owner-prefix', 'executor-invoke-all-owner-first-prepared',
                  'executor-invoke-all-owner-construction-failure', 'executor-invoke-all-owner-accept-then-throw')
        for missing in stages:
            for bad in ('', 'SKIPPED', self.receipt(missing) + '\n' + self.receipt(missing)):
                with self.subTest(stage=missing, bad=bad):
                    calls = []
                    def run(stage, *args):
                        calls.append(stage); return bad if stage == missing else self.receipt(stage)
                    with self.assertRaisesRegex(ValueError, 'Java executor invokeAll .* control did not complete'):
                        subject.executor_invoke_all_wait_control(SimpleNamespace(run=run), Path('source'), Path('jdk'))
                    self.assertEqual(calls[-1], missing)

    def test_process_failure_is_not_retried(self):
        failure = RuntimeError('owned-process-failed'); calls = []
        def run(stage, *args):
            calls.append(stage)
            if stage == 'executor-invoke-all-owner-timeout': raise failure
            return self.receipt(stage)
        with self.assertRaises(RuntimeError) as caught:
            subject.executor_invoke_all_wait_control(SimpleNamespace(run=run), Path('source'), Path('jdk'))
        self.assertIs(caught.exception, failure)
        self.assertEqual(calls.count('executor-invoke-all-owner-timeout'), 1)
        self.assertNotIn('executor-invoke-all-owner-optimistic', calls)


class ExecutorInvokeAnyReadyControl(unittest.TestCase):
    @staticmethod
    def receipt(stage):
        if stage in ('executor-invoke-any-ready-jdk', 'executor-invoke-any-ready-source'):
            return ('EXECUTOR_INVOKE_ANY_READY PASS one;zero;failure;rejection;all-failed;'
                    'null-rule;iterator-observed;task-factories')
        owners = {
            'parallel': 'parallel:result=42:held=1:0:2:pending=true:cancelInterrupt=true:after=0:0:0',
            'timeout': 'timeout:outcome=timeout:held=1:2:2:pending=true:after=0:0:0',
            'interrupt': 'interrupt:outcome=interrupted:held=1:2:2:pending=true:after=0:0:0',
            'accepted-throw': 'accepted-throw:held=1:1:1:pending=true:callbacks=0:after=0:0:0',
        }
        owners.update({
            'factory-' + mode: 'INVOKE_ANY_FACTORY_OWNER PASS ' + mode
            for mode in ('timeout', 'accepted-throw', 'delivery-denied', 'inner-denied',
                         'default-delivery-denied', 'default-inner-denied', 'running', 'withdraw', 'default-withdraw',
                         'scheduled-timeout', 'scheduled-accepted-throw', 'scheduled-delivery-denied',
                         'scheduled-inner-denied', 'scheduled-default-inner-denied', 'scheduled-running',
                         'settlement-denied', 'settlement-lost')
        })
        if stage.startswith('executor-invoke-any-owner-'):
            return owners[stage.removeprefix('executor-invoke-any-owner-')]
        raise AssertionError(stage)

    def test_all_selected_receipts_and_limits(self):
        calls = []
        def run(stage, *args):
            calls.append((stage, args))
            return self.receipt(stage)
        source = Path('source'); reference = Path('reference')
        report = subject.executor_invoke_any_ready_control(SimpleNamespace(run=run), source, reference)
        self.assertEqual([stage for stage, _ in calls], ['executor-invoke-any-ready-jdk',
            'executor-invoke-any-ready-source', 'executor-invoke-any-owner-parallel',
            'executor-invoke-any-owner-timeout', 'executor-invoke-any-owner-interrupt',
            'executor-invoke-any-owner-accepted-throw',
            *('executor-invoke-any-owner-factory-' + mode for mode in
              ('timeout', 'accepted-throw', 'delivery-denied', 'inner-denied',
               'default-delivery-denied', 'default-inner-denied', 'running', 'withdraw', 'default-withdraw',
               'scheduled-timeout', 'scheduled-accepted-throw', 'scheduled-delivery-denied',
               'scheduled-inner-denied', 'scheduled-default-inner-denied', 'scheduled-running',
               'settlement-denied', 'settlement-lost'))])
        self.assertEqual(calls[0][1], ('java', '-Xmx256m', '-cp', reference,
                                       'ExecutorInvokeAnyReadyReferenceControl', 'jdk'))
        self.assertEqual(calls[1][1], ('java', '-Xmx256m', '-cp', source,
                                       'ExecutorInvokeAnyReadyReferenceControl', 'source'))
        self.assertEqual(calls[3][1][-2:], ('InvokeAnyPendingOwnerProbe', 'timeout'))
        self.assertEqual(calls[4][1][-2:], ('InvokeAnyPendingOwnerProbe', 'interrupt'))
        for (_, args), mode in zip(calls[6:],
                ('timeout', 'accepted-throw', 'delivery-denied', 'inner-denied',
                 'default-delivery-denied', 'default-inner-denied', 'running', 'withdraw', 'default-withdraw',
                 'scheduled-timeout', 'scheduled-accepted-throw', 'scheduled-delivery-denied',
                 'scheduled-inner-denied', 'scheduled-default-inner-denied', 'scheduled-running',
                 'settlement-denied', 'settlement-lost'), strict=True):
            self.assertEqual(args, ('java', '-Xmx256m', '-cp', source, 'InvokeAnyFactoryOwnerControl', mode))
        self.assertEqual(report, {'status': 'JDK-and-SDK-source-controls-passed',
            'iterator': 'SDK-validates-after-ready-JDK-returns-early', 'ownership': 'synthetic-host-ledger-only',
            'componentExecutionPerformed': False, 'actualGuestBindingsUsed': False})

    def test_every_missing_wrong_or_duplicate_receipt_fails_closed(self):
        stages = ('executor-invoke-any-ready-jdk', 'executor-invoke-any-ready-source',
                  'executor-invoke-any-owner-parallel', 'executor-invoke-any-owner-timeout',
                  'executor-invoke-any-owner-interrupt', 'executor-invoke-any-owner-accepted-throw',
                  *('executor-invoke-any-owner-factory-' + mode for mode in
                    ('timeout', 'accepted-throw', 'delivery-denied', 'inner-denied',
                     'default-delivery-denied', 'default-inner-denied', 'running', 'withdraw', 'default-withdraw',
                     'scheduled-timeout', 'scheduled-accepted-throw', 'scheduled-delivery-denied',
                     'scheduled-inner-denied', 'scheduled-default-inner-denied', 'scheduled-running',
                     'settlement-denied', 'settlement-lost')))
        for missing in stages:
            for bad in ('', 'SKIPPED', self.receipt(missing) + '\n' + self.receipt(missing)):
                with self.subTest(stage=missing, bad=bad):
                    calls = []
                    def run(stage, *args):
                        calls.append(stage)
                        return bad if stage == missing else self.receipt(stage)
                    with self.assertRaisesRegex(ValueError, 'Java executor invokeAny .* control did not complete'):
                        subject.executor_invoke_any_ready_control(SimpleNamespace(run=run), Path('source'), Path('reference'))
                    self.assertEqual(calls[-1], missing)

    def test_failure_is_propagated_without_retry(self):
        failure = RuntimeError('owned-process-failed'); calls = []
        def run(stage, *args):
            calls.append(stage)
            if stage == 'executor-invoke-any-owner-timeout': raise failure
            return self.receipt(stage)
        with self.assertRaises(RuntimeError) as caught:
            subject.executor_invoke_any_ready_control(SimpleNamespace(run=run), Path('source'), Path('reference'))
        self.assertIs(caught.exception, failure)
        self.assertEqual(calls.count('executor-invoke-any-owner-timeout'), 1)
        self.assertNotIn('executor-invoke-any-owner-interrupt', calls)


class ScheduledComparisonControl(unittest.TestCase):
    @staticmethod
    def receipt(stage):
        if stage.endswith('-compile'): return ''
        values = {
            'scheduled-compare-jdk': 'SCHEDULED_COMPARE_REFERENCE PASS close;fifo;maximum;transitive;retired;global-submission-order;reentrant-factory',
            'scheduled-compare-source': 'SCHEDULED_COMPARE_REFERENCE PASS close;fifo;maximum;transitive;retired;global-submission-order;reentrant-factory',
            'scheduled-compare-clock': 'SCHEDULED_COMPARE_CLOCK PASS close;tie-transitive;fifo;maximum;overdue;wrap;retired;unsigned;periodic;reentrant;same-pool-reentrant;overflow;owners;rollback',
            'scheduled-compare-key-uncertain': 'SCHEDULED_COMPARE_KEY_UNCERTAIN PASS original-owner-held;single-attempt',
            'scheduled-compare-overflow-uncertain': 'SCHEDULED_COMPARE_OVERFLOW_UNCERTAIN PASS original-owner-held;single-attempt',
        }
        return values[stage]

    @staticmethod
    def sources():
        fibers = subject.ROOT / 'sdk/java-guest/fibers'
        return (sorted((fibers / 'dev/latent/guest/runtime/concurrent').glob('*.java')),
                fibers / 'conformance/compiler/scheduled-source-control')

    def test_reference_source_and_owner_controls_are_selected(self):
        calls = []
        def run(stage, *args):
            calls.append((stage, args))
            return self.receipt(stage)
        ports, private = self.sources()
        with tempfile.TemporaryDirectory() as temporary:
            report = subject.scheduled_compare_control(SimpleNamespace(run=run), Path(temporary), ports, private)
        self.assertEqual([stage for stage, _ in calls], [
            'scheduled-compare-jdk-compile', 'scheduled-compare-jdk',
            'scheduled-compare-source-compile', 'scheduled-compare-source',
            'scheduled-compare-clock-compile', 'scheduled-compare-clock', 'scheduled-compare-key-uncertain',
            'scheduled-compare-overflow-uncertain'])
        self.assertIn('--add-opens=java.base/java.util.concurrent=ALL-UNNAMED', calls[1][1])
        self.assertIn(private / 'ScheduledCompareClockControl.java', calls[4][1])
        self.assertEqual(report['equalCrossPoolDeadlines'], 'activation-queued-work-admission-order')
        self.assertEqual(report['clockWrapAndOwners'], 'synthetic-host-ledger-only')
        self.assertFalse(report['componentExecutionPerformed'])
        self.assertFalse(report['actualGuestBindingsUsed'])

    def test_missing_comparison_receipts_fail_closed(self):
        ports, private = self.sources()
        for missing in ('scheduled-compare-jdk', 'scheduled-compare-source', 'scheduled-compare-clock',
                        'scheduled-compare-key-uncertain', 'scheduled-compare-overflow-uncertain'):
            with self.subTest(stage=missing), tempfile.TemporaryDirectory() as temporary:
                calls = []
                def run(stage, *args):
                    calls.append(stage)
                    return 'SKIPPED' if stage == missing else self.receipt(stage)
                with self.assertRaisesRegex(ValueError, 'Java scheduled comparison .* did not complete'):
                    subject.scheduled_compare_control(SimpleNamespace(run=run), Path(temporary), ports, private)
                self.assertEqual(calls[-1], missing)
