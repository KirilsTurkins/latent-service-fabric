using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class TimedExchange
{
    // The peer releases its reply only after the actual callback uses this stream.
    public static string Run(string operation, int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.WriteByte((byte)'O');
        Expect(stream, 'G');

        int callbacks = 0;
        var completed = new TaskCompletionSource<bool>();
        using var abandoned = new CancellationTokenSource();
        using var abandonedCallback = abandoned.Token.Register(() => stream.WriteByte((byte)'X'));
        abandoned.CancelAfter(100);
        abandoned.Dispose();

        using var source = operation switch {
            "constructor" => new CancellationTokenSource(250),
            "rearm" => new CancellationTokenSource(),
            _ => throw new ArgumentOutOfRangeException(nameof(operation))
        };
        using var callback = source.Token.Register(() => {
            try {
                callbacks++;
                stream.WriteByte((byte)'T');
                completed.SetResult(true);
            } catch (Exception failure) {
                completed.SetException(failure);
            }
        });
        if (operation == "rearm") {
            source.CancelAfter(5000);
            source.CancelAfter(Timeout.Infinite);
            source.CancelAfter(250);
        }
        if (!completed.Task.Wait(3000) || callbacks != 1 || !source.IsCancellationRequested)
            throw new InvalidOperationException("The selected cancellation deadline did not complete once");
        Expect(stream, 'P');
        stream.WriteByte((byte)'F');
        Expect(stream, 'A');
        return "one cancellation callback on the original connection";
    }

    private static void Expect(Stream stream, char value)
    {
        if (stream.ReadByte() != value) throw new IOException("Unexpected peer reply");
    }
}
