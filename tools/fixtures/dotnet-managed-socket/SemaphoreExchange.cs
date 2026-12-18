using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class SemaphoreExchange
{
    private static void Require(bool observed, string reason)
    {
        if (!observed) throw new InvalidOperationException(reason);
    }

    private static async Task<string?> TakePermit(SemaphoreSlim semaphore, AsyncLocal<string?> context)
    {
        await semaphore.WaitAsync().ConfigureAwait(false);
        return context.Value;
    }

    public static string Run(string mode, int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.WriteByte((byte)'O');
        if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");

        using var permits = new SemaphoreSlim(0, 2);
        using var source = new CancellationTokenSource();
        var context = new AsyncLocal<string?>();
        context.Value = "first caller";
        Task<string?> first = TakePermit(permits, context);
        context.Value = "root";
        var interval = TimeSpan.FromMilliseconds(225);
        Task<bool> second = permits.WaitAsync(mode == "semaphore-timeout" ? interval : Timeout.InfiniteTimeSpan,
                                              source.Token);
        Require(!first.IsCompleted && !second.IsCompleted && permits.CurrentCount == 0,
                "Both original callers must wait for a permit");

        string outcome;
        int count;
        switch (mode) {
            case "semaphore-handoff":
                outcome = "two permits handed to two pending callers";
                count = 2;
                break;
            case "semaphore-timeout":
                Require(!second.GetAwaiter().GetResult() && second.IsCompletedSuccessfully,
                        "The timed waiter must return false without a permit");
                outcome = "timed out, independent caller received one permit";
                count = 1;
                break;
            case "semaphore-cancel":
                source.CancelAfter(interval);
                try {
                    second.GetAwaiter().GetResult();
                    throw new InvalidOperationException("The cancelled waiter returned a permit");
                } catch (OperationCanceledException error) when (error.CancellationToken == source.Token && second.IsCanceled) {
                    outcome = "cancelled with original token, independent caller received one permit";
                }
                count = 1;
                break;
            default:
                throw new ArgumentOutOfRangeException(nameof(mode));
        }

        Require(!first.IsCompleted && permits.CurrentCount == 0, "A waiting call acquired an unreturned permit");
        stream.WriteByte((byte)'T');
        Task peer = Task.Run(() => {
            if (stream.ReadByte() != 'P') throw new IOException("Missing peer release");
            Require(permits.Release(count) == 0, "The release saw an available permit");
        });
        Require(first.WaitAsync(TimeSpan.FromSeconds(4)).GetAwaiter().GetResult() == "first caller",
                "The pending caller lost its execution context");
        if (count == 2) Require(second.GetAwaiter().GetResult(), "The other caller missed its permit");
        peer.GetAwaiter().GetResult();
        Require(context.Value == "root" && permits.CurrentCount == 0 && !permits.WaitAsync(0).GetAwaiter().GetResult(),
                "The original caller or empty semaphore changed after the handoff");

        Require(permits.Release(2) == 0 && permits.CurrentCount == 2, "The semaphore failed to refill");
        try {
            permits.Release();
            throw new InvalidOperationException("The semaphore exceeded its maximum count");
        } catch (SemaphoreFullException) { }
        Require(permits.WaitAsync(0).GetAwaiter().GetResult() && permits.WaitAsync(0).GetAwaiter().GetResult()
                && !permits.WaitAsync(0).GetAwaiter().GetResult(), "The failed release altered the permit count");
        stream.WriteByte((byte)'F');
        if (stream.ReadByte() != 'A') throw new IOException("Missing peer acknowledgement");
        return outcome;
    }
}
