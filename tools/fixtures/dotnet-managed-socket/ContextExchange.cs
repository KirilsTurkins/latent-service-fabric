using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class ContextExchange
{
    private static readonly AsyncLocal<string?> Current = new();

    private static string ObserveWorker()
    {
        string captured = Current.Value ?? "empty";
        Current.Value = "worker";
        return captured;
    }

    private static string RunWorkers()
    {
        Current.Value = "A";
        Task<string> first = Task.Run(ObserveWorker);
        Current.Value = "B";
        Task<string> second = Task.Run(ObserveWorker);
        Task<string> suppressed;
        using (ExecutionContext.SuppressFlow())
            suppressed = Task.Run(ObserveWorker);
        Current.Value = "root";
        if (!Task.WaitAll(new Task[] { first, second, suppressed }, 3000))
            throw new TimeoutException("The queued work did not finish");
        return first.Result + "/" + second.Result + "/" + suppressed.Result;
    }

    public static string Run(int port)
    {
        if (Current.Value != null) throw new InvalidOperationException("Unexpected initial context");
        try {
            string workers = RunWorkers();
            if (workers != "A/B/empty" || Current.Value != "root")
                throw new InvalidOperationException("The queued work lost its context");

            using var client = new TcpClient();
            client.Connect(IPAddress.Loopback, port);
            using NetworkStream stream = client.GetStream();
            stream.WriteByte((byte)'O');
            if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");

            using var source = new CancellationTokenSource();
            var completed = new TaskCompletionSource<string>();
            string? secondValue = null;
            Current.Value = "A";
            using var first = source.Token.Register(() => {
                try {
                    string order = secondValue + "/" + Current.Value;
                    if (order != "B/A") throw new InvalidOperationException("Cancellation callback order or context");
                    stream.WriteByte((byte)'T');
                    completed.SetResult(order);
                } catch (Exception failure) {
                    completed.SetException(failure);
                }
            });
            Current.Value = "B";
            using var second = source.Token.Register(() => {
                secondValue = Current.Value;
                Current.Value = "inside callback";
            });
            Current.Value = "root";
            source.CancelAfter(300);
            if (!completed.Task.Wait(3000)) throw new TimeoutException("Cancellation did not complete");
            if (stream.ReadByte() != 'P') throw new IOException("The peer missed the callback");
            stream.WriteByte((byte)'F');
            if (stream.ReadByte() != 'A' || Current.Value != "root")
                throw new InvalidOperationException("The calling context was not restored");
            return "tasks=" + workers + ", callbacks=" + completed.Task.Result + ", caller=" + Current.Value;
        } finally {
            Current.Value = null;
        }
    }
}
