using System;
using System.Threading;
using System.Threading.Tasks;

namespace Example.WorkSignals;

public static class WorkSignals
{
    private static readonly AsyncLocal<int> Context = new();

    public static bool Run(bool nested)
    {
        Context.Value = 7;
        return Advance(nested) && Context.Value == 7;
    }

    private static bool Advance(bool nested)
    {
        using var available = new SemaphoreSlim(0, 1);
        var retained = new byte[4096];
        int previous = Context.Value;
        int probes = 0, finished = 0;
        uint checksum = 1;
        Task? producer = null;
        try {
            while (available.CurrentCount == 0) {
                for (int i = 0; i < 256; i++)
                    checksum = unchecked(checksum * 33 + (uint)i);
                if (++probes == 32) {
                    producer = Task.Run(() => {
                        Context.Value = previous + 1;
                        if (nested && !Advance(false))
                            throw new InvalidOperationException("Nested worker lost its context or permit");
                        GC.Collect();
                        retained[retained.Length - 1] = 37;
                        Volatile.Write(ref finished, 1);
                        available.Release();
                    });
                }
                if (probes == 131072)
                    throw new TimeoutException("The queued producer made no progress during the CPU loop");
            }
        } finally {
            retained[0] = 19;
        }
        producer!.GetAwaiter().GetResult();
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        try {
            available.Wait(TimeSpan.Zero, cancelled.Token);
            throw new InvalidOperationException("The cancelled probe consumed a permit");
        } catch (OperationCanceledException error) when (error.CancellationToken == cancelled.Token) { }
        // Recompute the same caller-local arithmetic after a sibling collected.
        // Each 256-step block changes the low byte by the same amount.
        return probes >= 32 && (byte)checksum == (byte)(1 + 128 * probes) &&
            Volatile.Read(ref finished) == 1 && retained[0] == 19 && retained[retained.Length - 1] == 37 &&
            Context.Value == previous && available.CurrentCount == 1 &&
            available.Wait(0) && !available.Wait(TimeSpan.Zero) && !available.Wait(0, CancellationToken.None);
    }
}
