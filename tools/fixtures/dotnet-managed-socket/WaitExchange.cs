using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class WaitExchange
{
    private static async Task<int> ReceiveReply(Task dispatch, NetworkStream stream)
    {
        await dispatch.ConfigureAwait(false);
        return stream.ReadByte();
    }

    public static string Run(string operation, int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.WriteByte((byte)'O');
        if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");

        var dispatch = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        Task<int> reply = ReceiveReply(dispatch.Task, stream);
        Task<int> observer = reply.WaitAsync(TimeSpan.FromSeconds(4));
        using var cancellation = new CancellationTokenSource();
        TimeSpan limit = TimeSpan.FromMilliseconds(225);
        Task<int> shortWait;
        if (operation == "wait-timeout") {
            shortWait = reply.WaitAsync(limit);
        } else if (operation == "wait-cancel") {
            shortWait = reply.WaitAsync(cancellation.Token);
            cancellation.CancelAfter(limit);
        } else {
            throw new ArgumentOutOfRangeException(nameof(operation));
        }

        if (shortWait.IsCompleted || reply.IsCompleted || observer.IsCompleted)
            throw new InvalidOperationException("The peer reply was completed before dispatch");
        try {
            shortWait.GetAwaiter().GetResult();
            throw new InvalidOperationException("The shortened wait received a reply before dispatch");
        } catch (TimeoutException) when (operation == "wait-timeout" && shortWait.IsFaulted) {
        } catch (OperationCanceledException outcome) when (
            operation == "wait-cancel" && shortWait.IsCanceled && outcome.CancellationToken == cancellation.Token) {
        }
        if (reply.IsCompleted || observer.IsCompleted)
            throw new InvalidOperationException("Ending one wait completed an independent waiter");

        stream.WriteByte((byte)'T');
        dispatch.SetResult(true);
        if (observer.GetAwaiter().GetResult() != 'P' || reply.GetAwaiter().GetResult() != 'P')
            throw new IOException("The original task and second waiter did not receive the peer reply");
        if (shortWait.IsCompletedSuccessfully)
            throw new InvalidOperationException("The later reply changed the first wait outcome");
        stream.WriteByte((byte)'F');
        if (stream.ReadByte() != 'A') throw new IOException("Missing completion acknowledgement");
        return operation == "wait-timeout" ? "one wait timed out, original reply received" :
                                            "one wait cancelled, original reply received";
    }
}
