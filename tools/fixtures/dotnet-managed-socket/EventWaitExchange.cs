using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class EventWaitExchange
{
    public static string Run(string operation, int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.WriteByte((byte)'O');
        if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");

        using var signal = new ManualResetEventSlim(false);
        using var cancellation = new CancellationTokenSource();
        var caller = new AsyncLocal<string?>();
        caller.Value = "caller";
        var interval = TimeSpan.FromMilliseconds(225);
        string outcome;
        switch (operation) {
            case "event-timeout":
                if (signal.Wait(interval) || signal.IsSet)
                    throw new InvalidOperationException("The timeout signalled the event");
                outcome = "timed out";
                break;
            case "event-cancel":
                cancellation.CancelAfter(interval);
                try {
                    signal.Wait(cancellation.Token);
                    throw new InvalidOperationException("Cancellation returned as a signal");
                } catch (OperationCanceledException error) when (error.CancellationToken == cancellation.Token) {
                    if (signal.IsSet) throw new InvalidOperationException("Cancellation signalled the event");
                }
                outcome = "cancelled with original token";
                break;
            case "event-nested":
                Task inner = Task.Run(() => {
                    if (caller.Value != "caller") throw new InvalidOperationException("Missing captured context");
                    caller.Value = "inner";
                    if (signal.Wait(interval, cancellation.Token) || caller.Value != "inner")
                        throw new InvalidOperationException("The inner wait lost its deadline or context");
                    signal.Set();
                });
                if (!signal.Wait(TimeSpan.FromSeconds(3), cancellation.Token))
                    throw new InvalidOperationException("The outer wait missed the same event");
                inner.GetAwaiter().GetResult();
                signal.Reset();
                outcome = "two waiters on one event";
                break;
            default:
                throw new ArgumentOutOfRangeException(nameof(operation));
        }

        if (caller.Value != "caller" || signal.Wait(0))
            throw new InvalidOperationException("The completed wait changed the caller or event");
        stream.WriteByte((byte)'T');
        Task reply = Task.Run(() => {
            if (stream.ReadByte() != 'P') throw new IOException("Missing peer release");
            signal.Set();
        });
        if (!signal.Wait(3000)) throw new TimeoutException("The peer release did not wake the waiter");
        reply.GetAwaiter().GetResult();
        stream.WriteByte((byte)'F');
        if (stream.ReadByte() != 'A') throw new IOException("Missing acknowledgement");
        return outcome + ", same event signalled by peer";
    }
}
