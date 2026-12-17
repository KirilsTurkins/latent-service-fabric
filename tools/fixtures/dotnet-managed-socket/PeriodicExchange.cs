using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class PeriodicExchange
{
    private static readonly TimeSpan LongPeriod = TimeSpan.FromSeconds(30);

    private static void Require(bool expected, string message)
    {
        if (!expected) throw new InvalidOperationException(message);
    }

    private static void ObserveCancellationAndReuse(PeriodicTimer timer)
    {
        using var source = new CancellationTokenSource();
        Task<bool> waiting = timer.WaitForNextTickAsync(source.Token).AsTask();
        Require(!waiting.IsCompleted, "The first periodic wait must be pending");
        bool busy = false;
        try {
            timer.WaitForNextTickAsync().GetAwaiter().GetResult();
        } catch (InvalidOperationException) {
            busy = true;
        }
        Require(busy, "A second consumer entered the periodic timer");

        source.CancelAfter(200);
        try {
            waiting.GetAwaiter().GetResult();
            throw new InvalidOperationException("The cancelled wait delivered a tick");
        } catch (OperationCanceledException outcome) {
            Require(outcome.CancellationToken == source.Token, "The periodic wait lost its cancellation token");
        }
        timer.Period = TimeSpan.FromMilliseconds(150);
        Require(timer.WaitForNextTickAsync().AsTask().GetAwaiter().GetResult(), "The timer did not resume after cancellation");
        timer.Period = LongPeriod;
    }

    private static void ObserveCoalescing(PeriodicTimer timer)
    {
        timer.Period = TimeSpan.FromMilliseconds(60);
        Task.Delay(350).GetAwaiter().GetResult();
        timer.Period = LongPeriod;
        var retained = timer.WaitForNextTickAsync();
        Require(retained.IsCompletedSuccessfully && retained.Result, "The timer lost its retained tick");
    }

    public static string Run(string operation, int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.WriteByte((byte)'O');
        if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");

        using var timer = new PeriodicTimer(LongPeriod);
        if (operation == "periodic-cancel")
            ObserveCancellationAndReuse(timer);
        else if (operation == "periodic-coalesce")
            ObserveCoalescing(timer);
        else
            throw new ArgumentOutOfRangeException(nameof(operation));

        var pending = timer.WaitForNextTickAsync().AsTask();
        Require(!pending.IsCompleted, "The timer accumulated an extra tick");
        stream.WriteByte((byte)'T');
        if (stream.ReadByte() != 'P') throw new IOException("Missing peer acknowledgement");
        timer.Dispose();
        Require(!pending.GetAwaiter().GetResult(), "Disposal completed the pending wait with a tick");
        var closed = timer.WaitForNextTickAsync();
        Require(closed.IsCompletedSuccessfully && !closed.Result, "The disposed timer accepted another wait");
        stream.WriteByte((byte)'F');
        if (stream.ReadByte() != 'A') throw new IOException("Missing completion acknowledgement");
        return operation == "periodic-cancel" ? "cancelled one waiter, resumed and disposed" : "coalesced ticks and disposed pending waiter";
    }
}
