using System;
using System.IO;
using System.Net;
using System.Net.Sockets;

namespace StandardNetworking;

public static class Client
{
    public static string Exchange(int port)
    {
        using TcpClient client = new TcpClient(AddressFamily.InterNetwork);
        if (!client.Client.Blocking) throw new IOException("unexpected initial socket mode");
        client.Connect(IPAddress.Loopback, port);
        using NetworkStream stream = client.GetStream();
        stream.Write("ping"u8);
        client.Client.Shutdown(SocketShutdown.Send);
        if (!client.Client.Blocking) throw new IOException("send shutdown changed the socket mode");
        Span<byte> reply = stackalloc byte[4];
        stream.ReadExactly(reply);
        if (!reply.SequenceEqual("pong"u8) || stream.ReadByte() != -1)
            throw new IOException("unexpected response");
        return "pong";
    }
}
