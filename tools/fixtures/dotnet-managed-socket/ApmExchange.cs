using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class ApmExchange
{
    private static void ExpectAtBegin<T>(Socket socket, IPAddress address, int port) where T : Exception
    {
        try {
            socket.BeginConnect(address, port, null, null);
        } catch (T) {
            return;
        }
        throw new InvalidOperationException("Expected synchronous " + typeof(T).Name);
    }

    public static string Connect(int port)
    {
        using var socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        using (var closed = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp)) {
            closed.Dispose();
            ExpectAtBegin<ObjectDisposedException>(closed, IPAddress.Loopback, port);
            ExpectAtBegin<ArgumentNullException>(closed, null!, port);
        }
        ExpectAtBegin<ArgumentOutOfRangeException>(socket, IPAddress.Loopback, -1);
        ExpectAtBegin<NotSupportedException>(socket, IPAddress.IPv6Loopback, port);
        var completion = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var context = new AsyncLocal<string?>();
        var state = new object();
        context.Value = "connect";
        var pending = socket.BeginConnect(IPAddress.Loopback, port, result => {
            try {
                socket.EndConnect(result);
                if (!ReferenceEquals(result.AsyncState, state) || !result.IsCompleted || context.Value != "connect")
                    throw new InvalidOperationException("Connect callback state changed");
                completion.SetResult(true);
            } catch (Exception error) {
                completion.SetException(error);
            }
        }, state);
        context.Value = "caller";
        completion.Task.GetAwaiter().GetResult();
        if (!pending.IsCompleted || !ReferenceEquals(pending.AsyncState, state) || context.Value != "caller")
            throw new InvalidOperationException("Connect caller state changed");
        using var stream = new NetworkStream(socket);
        stream.WriteByte((byte)'P');
        if (stream.ReadByte() != 'A')
            throw new IOException("Missing connect acknowledgement");
        return "callback and state preserved";
    }
}
