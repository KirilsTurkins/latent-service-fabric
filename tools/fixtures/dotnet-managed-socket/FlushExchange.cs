using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class FlushExchange
{
    private static readonly AsyncLocal<string?> Scope = new();
    public const string Result = "queued original connection flush";

    private static void Flush(TcpClient client, string operation)
    {
        using (client) {
            if (Scope.Value != operation) throw new InvalidOperationException("Lost work context");
            using var stream = client.GetStream();
            stream.WriteByte((byte)'T');
            if (stream.ReadByte() != 'P') throw new IOException("Missing flush permission");
            stream.WriteByte((byte)'F');
            if (stream.ReadByte() != 'A') throw new IOException("Missing flush acknowledgement");
        }
    }

    public static Task Queue(string operation, int port)
    {
        if (Scope.Value != null) throw new InvalidOperationException("Inherited work context");
        var client = new TcpClient();
        try {
            client.Connect(IPAddress.Loopback, port);
            var stream = client.GetStream();
            stream.WriteByte((byte)'O');
            if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");
            Scope.Value = operation;
            if (operation == "flush-delayed") {
                return Task.Run(async () => {
                    await Task.Delay(50);
                    Flush(client, operation);
                });
            }
            return Task.Run(() => Flush(client, operation));
        } catch {
            client.Dispose();
            throw;
        } finally {
            Scope.Value = null;
        }
    }

    public static string Submit(string operation, int port)
    {
        _ = Queue(operation, port);
        return Result;
    }
}
