"""Normally captured outside NuGet library using default managed work queues."""
from pathlib import Path
import io
import shutil
import zipfile

from tools import dotnet_dependency_authoring as authoring
from tools import dotnet_monitor_wait_fixture as monitor_wait, dotnet_task_runtime_periodic as periodic
from tools import dotnet_task_runtime_context as event_context
from tools.application_dependencies import LOCK
from tools.build_observation import build_environment
from tools.build_snapshot import digest
from tools.dotnet_application_dependencies import resolve
from tools.dotnet_guest.compiler import Compiler
from tools.dotnet_guest.project import create
from tools.dotnet_guest import entropy_grants
from tools.dotnet_guest.runtime import ACTIVATION, WALL
from tools.phase2_operator_process import require
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, snapshot

PACKAGE = 'Outside.Standard.Tasks'
BASELINE_CASES = ('run', 'when-all', 'thread-pool', 'scheduler', 'error', 'cancel',
         'context', 'suppressed-context', 'delay', 'cancel-after', 'nested', 'monitor',
         'timer-periodic-context', 'timer-change', 'timer-dispose', 'timer-self-dispose-drain')
CASES = BASELINE_CASES + ('cancel-pending',)
RESET_NOTIFICATION_MODE = 'reset-notification-refusal'
EVENT_WAIT_MODE = 'manual-reset-sibling'
TIMER_CHANGE_CASES = ('timer-change-before-dispose', 'timer-change-after-dispose')
FAULT_CASES = ('attached-fault-observed', 'attached-fault-at-root', 'fresh-after-attached-fault')
WAIT_ANY_CASES = ('wait-any-sibling', 'wait-any-timeout', 'wait-any-cancel-detach')
QUALIFICATION_CASES = (CASES + (EVENT_WAIT_MODE,) + event_context.CASES + TIMER_CHANGE_CASES
                       + (RESET_NOTIFICATION_MODE,) + FAULT_CASES + WAIT_ANY_CASES + monitor_wait.CASES + periodic.CASES)
CANCEL_CASE = '        case "cancel-pending": {\n            using var cancellation = new CancellationTokenSource();\n            var token = cancellation.Token;\n            var entered = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);\n            var running = Task.Run(async () => {\n                Stage = "cancel-pending-delay";\n                var delay = Task.Delay(10000, token);\n                Incomplete(delay);\n                entered.SetResult(true);\n                await delay.ConfigureAwait(false);\n                throw new Exception("pending cancellation ignored");\n            }, token);\n            Stage = "cancel-pending-enter";\n            entered.Task.GetAwaiter().GetResult();\n            Incomplete(running);\n            Stage = "cancel-pending-cancel";\n            cancellation.Cancel();\n            try { running.GetAwaiter().GetResult(); throw new Exception("running task did not cancel"); }\n            catch (OperationCanceledException error) {\n                if (error.CancellationToken != token || !running.IsCanceled)\n                    throw new Exception("pending cancellation identity or state changed");\n            }\n            break;\n        }\n'
RESET_NOTIFICATION_CASE = r'''        case "reset-notification-refusal": {
            Stage = "reset-notification-setup";
            var completion = new TaskCompletionSource<int>();
            int notifications = 0, outcome = 0;
            bool callbackLeaving = false;
            Task? unexpected = null;
            var marker = new AsyncLocal<int>(change => {
                if (!change.ThreadContextChanged || change.PreviousValue != 1 || change.CurrentValue != 0) return;
                notifications++;
                if (!callbackLeaving) { outcome = -1; return; }
                try { unexpected = Task.Run(() => { }); outcome = -2; }
                catch (TaskSchedulerException error) {
                    outcome = error.InnerException is InvalidOperationException refusal
                        && refusal.Message == "managed-work-reset-context-unavailable" ? 1 : -3;
                }
                catch (Exception) { outcome = -4; }
            });
            if (!ThreadPool.UnsafeQueueUserWorkItem(_ => {
                // Queue the reporter while this owner is live, before reset fences admission.
                if (!ThreadPool.UnsafeQueueUserWorkItem(_ => completion.SetResult(outcome), null)) {
                    completion.SetResult(-5); return;
                }
                marker.Value = 1;
                callbackLeaving = true;
            }, null)) throw new Exception("reset witness callback rejected");
            Stage = "reset-notification-join";
            int observed = completion.Task.GetAwaiter().GetResult();
            if (unexpected is not null) unexpected.GetAwaiter().GetResult();
            if (observed != 1 || notifications != 1)
                throw new Exception("reset notification was not refused exactly once");
            break;
        }
'''
EVENT_WAIT_CASE = r'''        case "manual-reset-sibling": {
            Stage = "event-waiter-submit";
            var waiter = Task.Run(() => {
                Stage = "event-create";
                using var signal = new ManualResetEventSlim(false);
                int callbacks = 0, phase = 0, pendingSetter = 0;
                int waiterThread = Environment.CurrentManagedThreadId;
                if (signal.Wait(0)) throw new Exception("new event already signalled");
                // Submit from a live work item, not the application root: an
                // eager root dispatch must not satisfy this pending-wait case.
                if (!ThreadPool.QueueUserWorkItem(_ => {
                    bool duringWait = phase == 1 && !signal.IsSet
                        && Environment.CurrentManagedThreadId == waiterThread;
                    callbacks++;
                    pendingSetter = duringWait ? 1 : -1;
                    phase = 2;
                    signal.Set();
                })) throw new Exception("event setter rejected");
                if (phase != 0 || callbacks != 0 || signal.IsSet)
                    throw new Exception("event setter ran before wait entry");
                Stage = "event-wait";
                // No dispatching call is permitted between arming this witness
                // and Wait. A setter on this same physical managed thread can
                // therefore run only through the pending Wait's nested pump.
                phase = 1;
                signal.Wait();
                if (phase != 2 || pendingSetter != 1 || !signal.IsSet || callbacks != 1)
                    throw new Exception("pending event wait or same-thread setter lost");
                phase = 3;
                signal.Reset();
                if (signal.Wait(0)) throw new Exception("event reset lost");
            });
            Stage = "event-waiter-join";
            waiter.GetAwaiter().GetResult();
            if (SynchronizationContext.Current != null) throw new Exception("custom context escaped");
            return "ordinary-tasks:manual-reset-sibling|pending=1|same-thread=1|setter=1|fresh=1";
        }
'''
WAIT_ANY_SOURCE = r'''        case "wait-any-sibling": {
            var retainedChoice = new TaskCompletionSource<int>();
            var winningChoice = new TaskCompletionSource<int>();
            var original = new InvalidOperationException("wait-any-winning-task");
            Incomplete(retainedChoice.Task); Incomplete(winningChoice.Task);
            var publisher = Task.Run(async () => { await Task.Delay(10); winningChoice.SetException(original); });
            var choices = new Task[] { retainedChoice.Task, winningChoice.Task };
            Stage = "wait-any-original-sibling";
            if (Task.WaitAny(choices, 1000) != 1 || retainedChoice.Task.IsCompleted)
                throw new Exception("wrong pending WaitAny winner");
            try { winningChoice.Task.GetAwaiter().GetResult(); throw new Exception("missing original fault"); }
            catch (InvalidOperationException failure) when (ReferenceEquals(failure, original)) { }
            publisher.GetAwaiter().GetResult();
            retainedChoice.SetResult(11);
            if (Task.WaitAny(choices) != 0) throw new Exception("wrong completed WaitAny index");
            break;
        }
        case "wait-any-timeout": {
            var left = new TaskCompletionSource<int>();
            var right = new TaskCompletionSource<int>();
            var choices = new Task[] { left.Task, right.Task };
            Stage = "wait-any-original-timeout";
            if (Task.WaitAny(choices, 0) != -1 || Task.WaitAny(choices, 8) != -1
                || Task.WaitAny(Array.Empty<Task>(), 0) != -1)
                throw new Exception("WaitAny changed requested timeout");
            Incomplete(left.Task); Incomplete(right.Task);
            right.SetResult(2);
            if (Task.WaitAny(choices, 0) != 1) throw new Exception("WaitAny consumed a later result");
            left.SetResult(1);
            break;
        }
        case "wait-any-cancel-detach": {
            var retained = new TaskCompletionSource<int>();
            Stage = "wait-any-cancel-registration";
            var other = CancelWaitAny(retained.Task);
            GC.Collect(); GC.Collect();
            if (other.IsAlive) throw new Exception("cancelled WaitAny retained its other candidate");
            Incomplete(retained.Task); retained.SetResult(1); GC.KeepAlive(retained);
            break;
        }
'''
WAIT_ANY_HELPER = r'''    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private static WeakReference CancelWaitAny(Task retained) {
        using var source = new CancellationTokenSource();
        var other = new TaskCompletionSource<int>().Task;
        var weak = new WeakReference(other);
        var publisher = Task.Run(async () => { await Task.Delay(10); source.Cancel(); });
        Incomplete(retained); Incomplete(other);
        try {
            Task.WaitAny(new[] { retained, other }, Timeout.Infinite, source.Token);
            throw new Exception("WaitAny returned after wait cancellation");
        } catch (OperationCanceledException error) when (error.CancellationToken == source.Token) { }
        publisher.GetAwaiter().GetResult(); Incomplete(retained); Incomplete(other);
        return weak;
    }
'''

FAULT_SOURCE = r'''        case "attached-fault-observed":
        case "attached-fault-at-root": {
            using var cancel = new CancellationTokenSource();
            var attached = new TaskCompletionSource<TaskCompletionSource<int>>(TaskCreationOptions.RunContinuationsAsynchronously);
            var original = new InvalidOperationException("attached-child-fault-after-parent-cancellation");
            Stage = "parent-submit";
            var parent = Task.Factory.StartNew(() => {
                attached.SetResult(new TaskCompletionSource<int>(TaskCreationOptions.AttachedToParent));
                cancel.Cancel();
                cancel.Token.ThrowIfCancellationRequested();
            }, cancel.Token, TaskCreationOptions.None, TaskScheduler.Default);
            Stage = "parent-cancellation";
            var child = attached.Task.GetAwaiter().GetResult();
            for (int i = 0; i < 32 && !parent.IsCompleted && parent.Status != TaskStatus.WaitingForChildrenToComplete; i++)
                Task.Delay(1).Wait();
            if (parent.Status != TaskStatus.WaitingForChildrenToComplete || child.Task.IsCompleted)
                throw new InvalidOperationException("parent did not retain the pending attached child");
            Stage = "late-attached-fault";
            child.SetException(original);
            if (!parent.IsFaulted) throw new InvalidOperationException("child fault did not reach parent");
            if (mode == "attached-fault-observed") {
                var faults = parent.Exception!.Flatten().InnerExceptions;
                if (faults.Count != 1 || !ReferenceEquals(faults[0], original))
                    throw new InvalidOperationException("parent lost original child exception");
            }
            break;
        }
        case "fresh-after-attached-fault":
            goto case "run";
'''


TIMER_CHANGE_SOURCE = r'''        case "timer-change-before-dispose":
        case "timer-change-after-dispose": {
            bool changeFirst = mode == "timer-change-before-dispose";
            int callbacks = 0, callbackActive = 0;
            var finished = new TaskCompletionSource<(Task Drain, bool Changed)>(
                TaskCreationOptions.RunContinuationsAsynchronously);
            Timer? timer = null;
            timer = new Timer(_ => {
                try {
                    if (Interlocked.Increment(ref callbacks) != 1)
                        throw new InvalidOperationException("unexpected second timer callback");
                    Volatile.Write(ref callbackActive, 1);
                    Stage = "timer-callback-submits-worker";
                    var worker = Task.Run(() => {
                        if (Volatile.Read(ref callbackActive) != 1 || TaskScheduler.Current != TaskScheduler.Default)
                            throw new InvalidOperationException("timer worker outside the active callback");
                        bool changed = false;
                        if (changeFirst)
                            changed = timer!.Change(TimeSpan.FromHours(1), Timeout.InfiniteTimeSpan);
                        var drain = timer!.DisposeAsync();
                        if (drain.IsCompleted)
                            throw new InvalidOperationException("timer disposal completed during callback");
                        if (!changeFirst)
                            changed = timer.Change(TimeSpan.FromHours(1), Timeout.InfiniteTimeSpan);
                        return (Drain: drain.AsTask(), Changed: changed);
                    });
                    Stage = "timer-callback-joins-worker";
                    var callbackResult = worker.GetAwaiter().GetResult();
                    if (callbackResult.Changed != changeFirst || callbackResult.Drain.IsCompleted)
                        throw new InvalidOperationException("timer change or pending disposal state changed");
                    finished.TrySetResult(callbackResult);
                } catch (Exception error) {
                    finished.TrySetException(error);
                } finally {
                    Volatile.Write(ref callbackActive, 0);
                }
            }, null, Timeout.Infinite, Timeout.Infinite);
            try {
                Stage = "timer-change-start";
                if (!timer.Change(1, Timeout.Infinite))
                    throw new InvalidOperationException("initial timer change refused");
                var disposed = finished.Task.GetAwaiter().GetResult();
                Stage = "timer-callback-disposal-join";
                disposed.Drain.GetAwaiter().GetResult();
                timer.DisposeAsync().AsTask().GetAwaiter().GetResult();
                if (!disposed.Drain.IsCompletedSuccessfully || Volatile.Read(ref callbackActive) != 0
                    || Volatile.Read(ref callbacks) != 1 || SynchronizationContext.Current != null)
                    throw new InvalidOperationException("timer callbacks or context survived disposal");
                return "ordinary-tasks:" + mode + "|changed=" + (disposed.Changed ? 1 : 0)
                    + "|pending=1|callbacks=" + callbacks + "|drained=1|fresh=1";
            } finally {
                timer.Dispose();
            }
        }
'''


LIBRARY_SOURCE = r'''using System;
using System.Threading;
using System.Threading.Tasks;
namespace OutsideTasks;
public static class Library {
    public static string Stage { get; private set; } = "entry";
    private static int calls;
    private static readonly AsyncLocal<string?> local = new();
    public static string Run(string mode) {
        Stage = "guards";
        if (++calls != 1) throw new Exception("managed request state leaked");
        if (SynchronizationContext.Current != null) throw new Exception("custom context installed");
        Stage = "gate-create";
        var gate = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        Task<int> pending;
        int result;
        switch (mode) {
        case "run":
            Stage = "run-submit";
            pending = Task.Run(async () => { await gate.Task; return 7; });
            Stage = "run-pending";
            Incomplete(pending); gate.SetResult(true);
            Stage = "run-join";
            result = pending.GetAwaiter().GetResult();
            Stage = "run-joined";
            if (result != 7) throw new Exception("Task.Run result changed");
            break;
        case "when-all":
            var first = Task.Run(async () => { await gate.Task; return 3; });
            var second = Task.Run(async () => { await gate.Task; return 5; });
            var all = Task.WhenAll(first, second); Incomplete(all); gate.SetResult(true);
            var values = all.GetAwaiter().GetResult();
            if (values.Length != 2 || values[0] != 3 || values[1] != 5)
                throw new Exception("WhenAll ordering changed");
            break;
        case "thread-pool":
            var queued = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
            if (!ThreadPool.QueueUserWorkItem(_ => queued.SetResult(11)))
                throw new Exception("ThreadPool rejected ordinary work");
            if (queued.Task.GetAwaiter().GetResult() != 11) throw new Exception("queued work lost");
            break;
        case "scheduler":
            pending = Task.Factory.StartNew(() => 13, CancellationToken.None,
                TaskCreationOptions.DenyChildAttach, TaskScheduler.Default);
            if (pending.GetAwaiter().GetResult() != 13) throw new Exception("default scheduler lost work");
            break;
        case "error":
            pending = Task.Run<int>(async () => { await gate.Task; throw new InvalidOperationException("original-task-error"); });
            Incomplete(pending); gate.SetResult(true);
            try { pending.GetAwaiter().GetResult(); throw new Exception("task error swallowed"); }
            catch (InvalidOperationException error) when (error.Message == "original-task-error") { }
            break;
        case "cancel":
            using (var cancelled = new CancellationTokenSource()) {
                cancelled.Cancel(); bool ran = false;
                var task = Task.Run(() => { ran = true; }, cancelled.Token);
                try { task.GetAwaiter().GetResult(); throw new Exception("cancel ignored"); }
                catch (OperationCanceledException error) {
                    if (ran || error.CancellationToken != cancelled.Token) throw new Exception("cancel identity changed");
                }
            }
            break;
        case "context":
            local.Value = "parent";
            pending = Task.Run(async () => {
                if (local.Value != "parent") throw new Exception("ExecutionContext was not captured");
                local.Value = "child"; await gate.Task; await Task.Delay(1);
                if (local.Value != "child") throw new Exception("continuation context was lost");
                return 17;
            });
            Incomplete(pending); gate.SetResult(true);
            if (pending.GetAwaiter().GetResult() != 17 || local.Value != "parent")
                throw new Exception("child context leaked into caller");
            break;
        case "suppressed-context":
            local.Value = "parent";
            using (ExecutionContext.SuppressFlow()) {
                pending = Task.Run(() => { if (local.Value != null) throw new Exception("suppressed context flowed"); return 19; });
            }
            if (pending.GetAwaiter().GetResult() != 19 || local.Value != "parent" || ExecutionContext.IsFlowSuppressed())
                throw new Exception("suppression scope leaked");
            break;
        case "delay":
            pending = Task.Run(async () => { await gate.Task; await Task.Delay(1); return 23; });
            Incomplete(pending); gate.SetResult(true);
            if (pending.GetAwaiter().GetResult() != 23) throw new Exception("timer continuation lost");
            break;
        case "cancel-after":
            using (var deadline = new CancellationTokenSource()) {
                var waiting = Task.Delay(10000, deadline.Token); Incomplete(waiting);
                deadline.CancelAfter(1);
                try { waiting.GetAwaiter().GetResult(); throw new Exception("deadline ignored"); }
                catch (OperationCanceledException error) {
                    if (error.CancellationToken != deadline.Token) throw new Exception("deadline token changed");
                }
            }
            break;
        case "nested":
            pending = Task.Run(() => Task.Run(() => 29).GetAwaiter().GetResult());
            if (pending.GetAwaiter().GetResult() != 29) throw new Exception("nested queue did not progress");
            break;
        case "monitor":
            object sync = new();
            pending = Task.Run(() => { lock (sync) { lock (sync) { return 31; } } });
            if (pending.GetAwaiter().GetResult() != 31) throw new Exception("reentrant monitor changed");
            break;
        case "timer-periodic-context": {
            Stage = "periodic-create";
            local.Value = "timer-captured";
            var ticks = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            int count = 0;
            Timer? timer = null;
            timer = new Timer(_ => {
                try {
                    Stage = "periodic-callback";
                    if (local.Value != "timer-captured") throw new InvalidOperationException("timer context lost");
                    local.Value = "timer-callback";
                    if (++count >= 3) { timer!.Change(Timeout.Infinite, Timeout.Infinite); ticks.TrySetResult(true); }
                } catch (Exception error) { ticks.TrySetException(error); }
            }, null, Timeout.Infinite, Timeout.Infinite);
            try {
                local.Value = "timer-caller";
                Incomplete(ticks.Task); timer.Change(1, 1);
                Stage = "periodic-join"; ticks.Task.GetAwaiter().GetResult();
                timer.DisposeAsync().AsTask().GetAwaiter().GetResult();
                int retired = count;
                Task.Delay(3).GetAwaiter().GetResult();
                if (retired < 3 || count != retired || local.Value != "timer-caller")
                    throw new InvalidOperationException("periodic disposal or caller context changed");
            } finally { timer.Dispose(); }
            break;
        }
        case "timer-change": {
            Stage = "change-create";
            int count = 0;
            var next = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
            using var timer = new Timer(_ => next.TrySetResult(++count), null, Timeout.Infinite, Timeout.Infinite);
            Task.Run(() => { if (count != 0) throw new InvalidOperationException("disabled timer fired"); })
                .GetAwaiter().GetResult();
            timer.Change(10000, Timeout.Infinite);
            timer.Change(1, Timeout.Infinite);
            Stage = "change-first";
            if (next.Task.GetAwaiter().GetResult() != 1) throw new InvalidOperationException("changed due time lost");
            next = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
            Incomplete(next.Task); timer.Change(1, Timeout.Infinite);
            Stage = "change-second";
            if (next.Task.GetAwaiter().GetResult() != 2) throw new InvalidOperationException("timer reset lost");
            timer.DisposeAsync().AsTask().GetAwaiter().GetResult();
            Task.Delay(3).GetAwaiter().GetResult();
            if (count != 2) throw new InvalidOperationException("retired reset fired again");
            break;
        }
        case "timer-dispose": {
            Stage = "dispose-create";
            int count = 0;
            var timer = new Timer(_ => ++count, null, 10000, Timeout.Infinite);
            timer.Dispose(); timer.Dispose();
            Task.Delay(3).GetAwaiter().GetResult();
            if (count != 0) throw new InvalidOperationException("disposed timer fired");
            if (timer.Change(0, Timeout.Infinite)) throw new InvalidOperationException("disposed timer accepted reset");
            timer.DisposeAsync().AsTask().GetAwaiter().GetResult();
            break;
        }
        case "timer-self-dispose-drain": {
            Stage = "self-dispose-create";
            var completion = new TaskCompletionSource<Task>(TaskCreationOptions.RunContinuationsAsynchronously);
            Timer? timer = null;
            timer = new Timer(_ => {
                try {
                    Stage = "self-dispose-callback";
                    var disposal = timer!.DisposeAsync();
                    if (disposal.IsCompleted) throw new InvalidOperationException("live timer callback marked retired");
                    completion.SetResult(disposal.AsTask());
                } catch (Exception error) { completion.TrySetException(error); }
            }, null, Timeout.Infinite, Timeout.Infinite);
            try {
                Incomplete(completion.Task); timer.Change(1, Timeout.Infinite);
                Stage = "self-dispose-join";
                completion.Task.GetAwaiter().GetResult().GetAwaiter().GetResult();
                timer.Dispose();
            } finally { timer.Dispose(); }
            break;
        }
        default: throw new Exception("unknown finite managed task case");
        }
        if (SynchronizationContext.Current != null) throw new Exception("custom context escaped");
        return "ordinary-tasks:" + mode + "|fresh=1";
    }
    private static void Incomplete(Task value) {
        if (value.IsCompleted) throw new Exception("pending task was fabricated as complete");
    }
}
'''


def with_pending_cancel(source: str) -> str:
    marker = '        case "context":\n'
    require(type(source) is str and source.count(marker) == 1
            and 'case "cancel-pending"' not in source,
            'dotnet-task-pending-cancel-source')
    return source.replace(marker, CANCEL_CASE + marker)


def selected_fixture(monitor_cancel: bool = False, *, reset_notification: bool = False):
    require(type(monitor_cancel) is bool and type(reset_notification) is bool
            and not (monitor_cancel and reset_notification), 'dotnet-task-closed-fixture-selection')
    if monitor_cancel:
        from tools import dotnet_monitor_cancel_fixture as witness
        return witness.library_source(LIBRARY_SOURCE), witness.CASES
    source = with_pending_cancel(LIBRARY_SOURCE)
    if reset_notification:
        marker = '        case "context":\n'
        require(source.count(marker) == 1 and 'case "reset-notification-refusal"' not in source
                and 'case "manual-reset-sibling"' not in source,
                'dotnet-task-reset-notification-source')
        helper = '    private static void Incomplete(Task value) {'
        require(source.count(helper) == 1, 'dotnet-task-wait-any-helper-insertion')
        source = source.replace(helper, WAIT_ANY_HELPER + helper)
        from tools.dotnet_monitor_cancel_fixture import MONITOR_CASE
        additions = (EVENT_WAIT_CASE + event_context.SOURCE + TIMER_CHANGE_SOURCE + RESET_NOTIFICATION_CASE
                     + FAULT_SOURCE + WAIT_ANY_SOURCE + MONITOR_CASE + monitor_wait.SOURCE + periodic.SOURCE)
        return source.replace(marker, additions + marker), QUALIFICATION_CASES
    return source, CASES


def expected(mode):
    require(mode in QUALIFICATION_CASES, 'dotnet-task-unknown-case')
    if mode in event_context.CASES:
        return event_context.expected(mode)
    if mode in TIMER_CHANGE_CASES:
        changed = int(mode == 'timer-change-before-dispose')
        return f'ordinary-tasks:{mode}|changed={changed}|pending=1|callbacks=1|drained=1|fresh=1'
    witness = '|pending=1|same-thread=1|setter=1' if mode == EVENT_WAIT_MODE else ''
    return 'ordinary-tasks:' + mode + witness + '|fresh=1'


def declare(project: Path):
    wit = project / 'wit/world.wit'
    source = wit.read_text(encoding='utf-8')
    require(source.count('greet: func(') == 1 and source.count('world service {') == 1,
            'dotnet-task-canonical-greeting')
    wit.write_text(source.replace('greet: func(', 'greet: async func(')
        .replace('world service {', 'world service {\n    import ' + ACTIVATION + ';\n    import ' + WALL + ';'), encoding='utf-8')
    for name, body in snapshot(ROOT / 'wit/platform/activation-runtime').items():
        target = project / 'wit/deps/activation-runtime' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream: stream.write(body)
    entropy_grants.declare(project)


def prepare(output: Path, outside: Path, tools: Path, *, monitor_cancel: bool = False,
            reset_notification: bool = False):
    library_source, cases = selected_fixture(monitor_cancel, reset_notification=reset_notification)
    project = create(output, 'greeting')
    declare(project)
    outside.mkdir(mode=0o700)
    library, evidence, feed = (outside / name for name in ('library', 'evidence', 'feed'))
    for directory in (library, evidence, feed): directory.mkdir()
    (library / 'Library.cs').write_text(library_source, encoding='utf-8', newline='\n')
    (library / 'Library.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><OutputType>Library</OutputType>'
        '<AssemblyName>' + PACKAGE + '</AssemblyName><Nullable>enable</Nullable>'
        '<UseSharedCompilation>false</UseSharedCompilation><ImportDirectoryBuildProps>false</ImportDirectoryBuildProps>'
        '<ImportDirectoryBuildTargets>false</ImportDirectoryBuildTargets></PropertyGroup></Project>', encoding='utf-8')
    (library / 'nuget.config').write_text('<configuration><packageSources><clear /></packageSources></configuration>')
    (library / 'global.json').write_bytes((project / 'global.json').read_bytes())
    originals = {name: digest(data) for name, data in snapshot(library).items()}
    commands = Commands(library, evidence, build_environment(outside))
    compiler = Compiler(tools, commands, project / 'vendor/lsf', offline=True, captured=True)
    compiler.run('outside-task-library', compiler.dotnet, 'build', library / 'Library.csproj', '-c', 'Release',
        '-p:RestoreConfigFile=' + str(library / 'nuget.config'), '-p:NuGetAudit=false', '-nodeReuse:false',
        '-p:UseSharedCompilation=false', '-p:ImportDirectoryBuildProps=false', '-p:ImportDirectoryBuildTargets=false')
    compiler.check_unchanged()
    assembly = (library / 'bin/Release/net10.0' / (PACKAGE + '.dll')).read_bytes()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(PACKAGE + '.nuspec', '<?xml version="1.0"?><package><metadata><id>' + PACKAGE
            + '</id><version>1.0.0</version><authors>SDK qualification</authors>'
            '<description>Outside ordinary managed Task library</description></metadata></package>')
        archive.writestr('lib/net10.0/' + PACKAGE + '.dll', assembly)
    package = buffer.getvalue()
    (feed / (PACKAGE.lower() + '.1.0.0.nupkg')).write_bytes(package)
    path = project / 'src/Main.cs'; before = path.read_text(encoding='utf-8')
    marker = '    public static Result<string, string> Greet(string name)\n    {'
    require(before.count(marker) == 1, 'dotnet-task-greeting-preimage')
    path.write_text(before.replace(marker, marker + r'''
        if (name.StartsWith("task:", System.StringComparison.Ordinal)) {
            try { return Result<string, string>.Ok(OutsideTasks.Library.Run(name.Substring(5))); }
            catch (System.Exception error) {
                string kind = error switch {
                    System.PlatformNotSupportedException => "unsupported",
                    System.InvalidOperationException => "invalid-operation",
                    System.OperationCanceledException => "cancelled",
                    System.AggregateException => "aggregate",
                    System.TimeoutException => "timeout",
                    _ => "unknown"
                };
                return Result<string, string>.Err("ordinary-task-failure:" + OutsideTasks.Library.Stage + ":" + kind);
            }
        }
'''), encoding='utf-8', newline='\n')
    authoring.edit(project, 'add', identity=PACKAGE, version='1.0.0')
    candidate = project / 'target/task-candidate.json'; candidate.parent.mkdir(exist_ok=True)
    lock = resolve(project, candidate, dotnet=compiler.dotnet, tools=tools,
        policy={'sources': [{'name': 'outside', 'path': str(feed), 'patterns': [PACKAGE]}]})
    require(authoring.review(project, candidate, digest(candidate.read_bytes()))['status'] == 'reviewed'
            and authoring.status(project)['status'] == 'verified', 'dotnet-task-exact-native-review')
    require(PACKAGE.lower() in {row['metadata']['package'] for row in lock['artifacts']}
            and all(row['role'] != 'build-tool' for row in lock['artifacts']), 'dotnet-task-pure-capture')
    for directory in (library, feed):
        require(directory.resolve(strict=True).parent == outside.resolve(strict=True), 'dotnet-task-owned-cleanup')
        shutil.rmtree(directory)
    return project, {'schemaVersion': 'latent.dotnet.tasks.fixture.v1', 'originalFiles': originals,
        'assemblyDigest': digest(assembly), 'packageDigest': digest(package),
        'dependencyLock': digest((project / LOCK).read_bytes()),
        'originalLibraryAndFeedRemoved': not library.exists() and not feed.exists(),
        'applicationSchedulerReplacement': False, 'httpDeclaration': False,
        'entropyDeclaration': 'explicit-threadpool-selector-seed', 'cases': list(cases)}
