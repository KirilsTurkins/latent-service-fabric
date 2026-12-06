using System;
using System.IO;
using System.Net;
using System.Net.Sockets;

namespace StandardNetworking;

public static class Client
{
    private const int Size = 3 * 16384 + 37;
    private static byte Pattern(int index) => (byte)(index * 17 + 31);

    public static string SendPastLimit(int port)
    {
        using TcpClient client = new TcpClient(AddressFamily.InterNetwork);
        client.Connect(IPAddress.Loopback, port);
        using NetworkStream stream = client.GetStream();
        byte[] window = new byte[16384];
        for (int i = 0; i < window.Length; i++) window[i] = Pattern(i);
        for (int i = 0; i < 4; i++) stream.Write(window, 0, window.Length);
        stream.Write(window, 0, 1);
        client.Client.Shutdown(SocketShutdown.Send);
        return "sent 65537";
    }

    public static string Transfer(int port, bool truncate)
    {
        using TcpClient client = new TcpClient(AddressFamily.InterNetwork);
        client.Connect(IPAddress.Loopback, port);
        using NetworkStream stream = client.GetStream();
        if (truncate)
        {
            stream.Write("short"u8);
            client.Client.Shutdown(SocketShutdown.Send);
            byte[] destination = new byte[10];
            Array.Fill(destination, (byte)0xa5);
            try
            {
                stream.ReadExactly(destination, 2, 6);
                throw new IOException("incomplete frame claimed success");
            }
            catch (EndOfStreamException)
            {
                byte[] expected = [0xa5, 0xa5, 1, 0, 0xff, 0xa5, 0xa5, 0xa5, 0xa5, 0xa5];
                if (!destination.AsSpan().SequenceEqual(expected) || stream.ReadByte() != -1)
                    throw new IOException("short frame altered the untouched bytes");
                return "short frame: 3";
            }
        }

        byte[] source = new byte[Size + 14];
        Array.Fill(source, (byte)0x5a);
        for (int i = 0; i < Size; i++) source[i + 7] = Pattern(i);
        try
        {
            stream.Write(source, source.Length, 1);
            throw new IOException("invalid array range accepted");
        }
        catch (ArgumentOutOfRangeException) { }
        stream.Write(source, 7, Size);
        client.Client.Shutdown(SocketShutdown.Send);
        using var destinationStream = new MemoryStream(Size);
        stream.CopyTo(destinationStream, 4096);
        if (destinationStream.Length != Size || stream.ReadByte() != -1)
            throw new IOException("wrong response length");
        byte[] reply = destinationStream.GetBuffer();
        for (int i = 0; i < Size; i++)
            if (reply[i] != (byte)(Pattern(i) ^ 0xa5)) throw new IOException("response byte mismatch");
        return "copied " + Size;
    }

    public static string Lookup(string host)
    {
        IPAddress[] addresses = Dns.GetHostAddresses(host, AddressFamily.InterNetwork);
        if (addresses.Length != 1 || !IPAddress.Loopback.Equals(addresses[0]))
            throw new IOException("unexpected IPv4 lookup result");
        return addresses[0].ToString();
    }

    public static string ExchangeAddresses(int port)
    {
        using TcpClient client = new TcpClient(AddressFamily.InterNetwork);
        client.Connect(new[] { IPAddress.Loopback }, port);
        return Exchange(client);
    }

    public static string ExchangeNamed(string host, int port)
    {
        using TcpClient client = new TcpClient(AddressFamily.InterNetwork);
        client.Connect(host, port);
        return Exchange(client);
    }

    public static string Exchange(int port)
    {
        using TcpClient client = new TcpClient(AddressFamily.InterNetwork);
        if (!client.Client.Blocking) throw new IOException("unexpected initial socket mode");
        client.Connect(IPAddress.Loopback, port);
        return Exchange(client);
    }

    private static string Exchange(TcpClient client)
    {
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
