using System;
using System.Threading;
using System.Threading.Tasks;
using ServiceWorld;

namespace ServiceWorld.wit.Exports.examples.taskDelay;

// lsf-example-begin: capsule
public class ApiExportsImpl : IApiExports
{
    // Static state belongs to this invocation, even after a cancelled delay.
    private static bool entered;

    public static Result<string, string> Run(string mode)
    {
        if (entered) return Result<string, string>.Err("Invocation state was reused.");
        entered = true;
        if (mode != "wait" && mode != "cancel")
            return Result<string, string>.Err("Choose wait or cancel.");

        using var source = new CancellationTokenSource();
        Task pending = Task.Delay(mode == "cancel" ? 10000 : 20, source.Token);
        if (pending.IsCompleted) return Result<string, string>.Err("Expected a pending delay.");
        if (mode == "cancel") source.CancelAfter(1);

        try
        {
            // The async WIT export can suspend while the managed adapter waits.
            pending.GetAwaiter().GetResult();
            return Result<string, string>.Ok("Delay completed.");
        }
        catch (OperationCanceledException error) when (pending.IsCanceled && error.CancellationToken == source.Token)
        {
            return Result<string, string>.Err("Delay cancelled.");
        }
    }
}
// lsf-example-end: capsule
