using System.Threading;
using System.Threading.Tasks;
namespace Lsf.CompilerOwned;
// The registry is production source. These are explicit test ports, not a
// replacement or qualification of the original CoreLib producer/native ledger.
public static partial class ManagedWorkRuntime
{
    internal static partial int ChangeFaultProducers(Task task, int delta) => delta == 0 ? 0 : throw new InvalidOperationException("unexpected-timer-control-fault-producer");

    static partial void TimerAllocationControl()
    {
        if (global::TimerControl.TimerAllocationCallback is { } callback)
        { global::TimerControl.TimerAllocationCallback = null; callback(); }
    }
    internal static (ulong Generation, ulong Id)? QueuedTokenForControl(object item)
    {
        foreach (var pending in queued!)
            if (pending is not null && ReferenceEquals(pending.Item, item)) return pending.Token;
        return null;
    }

    internal static int TimerAcceptedForControl(object item) => FindTimer(item)?.Accepted ?? -1;
    internal static int TimerMutationForControl(object item) => FindTimer(item)?.Mutation ?? -3;
    internal static (ulong Generation, ulong Id)? TimerTokenForControl(object item) => FindTimer(item)?.Owner.Token;

    private static partial bool TimerScheduled(object item) => ((TimerControl.State)item).Scheduled;
    private static partial int TimerCallbacks(object item) => ((TimerControl.State)item).Callbacks;
    private static partial object? InlineContinuationContext(Task task) => task;
    private static partial object? ContextValue(ExecutionContext? context) => null;
    private static partial ExecutionContext ContextWithOwner(ExecutionContext? context, object owner) =>
        context ?? ExecutionContext.Capture() ?? throw new InvalidOperationException("timer-control-context");
    private static partial void BindAsyncContext(Task task) { }
    private static partial bool Maintenance(object item) => false;
    private static partial bool RequiredContinuation(object item) => false;
    private static partial bool ReadySource() => global::TimerControl.Work.Count != 0;
    private static partial void WaitForCompletion(Task task)
    { while (!task.IsCompleted) global::TimerControl.Step(); }
    private static partial void DispatchOnce() => global::TimerControl.Step();
}
