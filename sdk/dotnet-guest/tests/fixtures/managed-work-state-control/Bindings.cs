using System.Threading;
using System.Threading.Tasks;

namespace Lsf.CompilerOwned;

// State controls use the actual registry core with explicit test ports. These
// ports do NOT qualify the production context lowering, dispatcher or native
// ledger. Those have separate exact metadata and signed-execution gates.
public static partial class ManagedWorkRuntime
{
    internal static int TableSlots => (records?.Length ?? 0) + (queued?.Length ?? 0)
        + (required?.Length ?? 0) + (timers?.Length ?? 0);

    static partial void WorkTableAllocationControl()
    {
        if (global::StateControl.WorkTableCallback is { } callback)
        {
            global::StateControl.WorkTableCallback = null;
            callback();
        }
    }

    static partial void StartupAllocationControl()
    {
        if (global::StateControl.StartupAllocationCallback is { } callback)
        { global::StateControl.StartupAllocationCallback = null; callback(); }
    }
    static partial void StartupRootPublishedControl()
    {
        if (global::StateControl.StartupRootPublishedCallback is { } callback)
        { global::StateControl.StartupRootPublishedCallback = null; callback(); }
    }
    static partial void RequiredResultPublishedControl()
    {
        if (global::StateControl.RequiredPublishedCallback is { } callback)
        { global::StateControl.RequiredPublishedCallback = null; callback(); }
    }
    static partial void RequiredResultReservedControl()
    {
        if (global::StateControl.RequiredReservedCallback is { } callback)
        { global::StateControl.RequiredReservedCallback = null; callback(); }
    }
    static partial void QueueAllocationControl()
    {
        if (global::StateControl.QueueAllocationCallback is { } callback)
        { global::StateControl.QueueAllocationCallback = null; callback(); }
        if (global::StateControl.FailQueueAllocation) throw global::StateControl.QueueAllocationFailure;
    }
    static partial void RecordAllocationControl()
    {
        if (global::StateControl.RecordAllocationCallback is { } callback)
        { global::StateControl.RecordAllocationCallback = null; callback(); }
    }

    // Read-only test-port observation; this member is never copied into CoreLib.
    internal static (ulong Generation, ulong Id)? QueuedTokenForControl(object item)
    {
        foreach (var pending in queued!)
            if (pending is not null && ReferenceEquals(pending.Item, item)) return pending.Token;
        return null;
    }

    internal static (ulong Generation, ulong Id)? QueuedOwnerForControl(object item)
    {
        foreach (var pending in queued!)
            if (pending is not null && ReferenceEquals(pending.Item, item)) return pending.Owner.Token;
        return null;
    }

    internal static bool CallbackDoneForControl(object item) =>
        Find(item)?.CallbackDone ?? throw new InvalidOperationException("control-owner-missing");
    internal static object? OwnerObjectForControl(object item) => Find(item);
    internal static object? CurrentOwnerForControl() => current?.Value;

    internal static (ulong Generation, ulong Id)? PendingResultForControl(object item) =>
        Find(item)?.PendingResult;
    internal static ((ulong Generation, ulong Id)? Root, bool RootActive,
        (ulong Generation, ulong Id) Native, bool Installed) StartupForControl() =>
        (root?.Token, root?.Active ?? false, storage, installed);

    internal static void Observed(Task task) => Observed(task, true);

    // The emitted CoreLib stores this count directly on the original Task.
    private static readonly System.Runtime.CompilerServices.ConditionalWeakTable<Task, System.Runtime.CompilerServices.StrongBox<int>> producerDepth = new();
    internal static partial int ChangeFaultProducers(Task task, int delta)
        => Interlocked.Add(ref producerDepth.GetOrCreateValue(task).Value, delta);

    private static partial bool TimerScheduled(object item) => throw new InvalidOperationException("unexpected-control-timer");
    private static partial int TimerCallbacks(object item) => throw new InvalidOperationException("unexpected-control-timer");
    private static partial object? ContextValue(ExecutionContext? context) =>
        context is null ? null : global::StateControl.ContextOwnerForControl;
    private static partial object? InlineContinuationContext(Task task) =>
        global::StateControl.InlineContinuationForControl ? global::StateControl.ContextOwnerForControl : task;
    private static partial ExecutionContext ContextWithOwner(ExecutionContext? context, object owner) =>
        context ?? ExecutionContext.Capture() ?? throw new InvalidOperationException("control-context");
    private static partial void BindAsyncContext(Task task) { }
    private static partial bool Maintenance(object item) => global::StateControl.IsMaintenanceForControl(item);
    private static partial bool RequiredContinuation(object item) => false;
    private static partial bool ReadySource() => global::StateControl.ReadyForControl();
    private static partial void WaitForCompletion(Task task)
    {
        while (!task.IsCompleted) global::StateControl.Step();
    }
    private static partial void DispatchOnce() => global::StateControl.Step();
}
