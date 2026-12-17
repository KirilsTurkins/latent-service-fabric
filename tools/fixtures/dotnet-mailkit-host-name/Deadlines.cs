using System;
using System.IO;
using System.Net;
using System.Net.Sockets;

namespace OrdinaryMail;

public static class Deadlines
{
    private static void Check(bool condition, string property)
    {
        if (!condition) throw new InvalidOperationException(property);
    }

    private static void RequireRangeError(Action set)
    {
        try { set(); }
        catch (ArgumentOutOfRangeException) { return; }
        throw new InvalidOperationException("Invalid timeout was accepted");
    }

    public static string Write(int port, bool reference = false)
    {
        using var tcp = new TcpClient();
        // The socket provider installs a 16 KiB sender. Match it on the stock reference.
        if (reference) tcp.Client.SendBufferSize = 16 * 1024;
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.ReadTimeout = 5000;
        stream.WriteTimeout = 300;
        stream.WriteByte((byte)'W');
        Check(stream.ReadByte() == 'G', "write deadline start acknowledgement");
        var payload = new byte[16 * 1024];
        for (int offset = 0; offset < payload.Length; ++offset)
            payload[offset] = (byte)(offset ^ (offset >> 8));
        try {
            for (int window = 0; window < 256; ++window) {
                payload[0] = (byte)window;
                stream.Write(payload, 0, payload.Length);
            }
        } catch (IOException error) when (error.InnerException is SocketException socketError &&
                                         socketError.SocketErrorCode == SocketError.TimedOut) {
            return "finite write timed out";
        }
        throw new InvalidOperationException("The stalled peer accepted every write");
    }

    public static string Read(int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        Socket socket = tcp.Client;
        using var stream = tcp.GetStream();
        Check(stream.CanTimeout && stream.ReadTimeout == -1 && stream.WriteTimeout == -1, "initial stream timeouts");
        Check(socket.ReceiveTimeout == 0 && socket.SendTimeout == 0, "initial socket timeouts");
        socket.ReceiveTimeout = 2400;
        socket.SendTimeout = 3100;
        Check(stream.ReadTimeout == 2400 && stream.WriteTimeout == 3100, "socket-to-stream timeouts");
        RequireRangeError(() => stream.ReadTimeout = 0);
        RequireRangeError(() => stream.WriteTimeout = -2);
        RequireRangeError(() => socket.ReceiveTimeout = -2);
        RequireRangeError(() => socket.SendTimeout = -2);
        stream.ReadTimeout = -1;
        stream.WriteTimeout = -1;
        Check(socket.ReceiveTimeout == 0 && socket.SendTimeout == 0, "infinite timeouts");
        stream.ReadTimeout = 200;
        stream.WriteTimeout = 2500;
        Check(socket.ReceiveTimeout == 200 && socket.SendTimeout == 2500, "stream-to-socket timeouts");
        stream.ReadTimeout = 120_000;
        Check(socket.ReceiveTimeout == 120_000, "long socket timeout round trip");
        stream.WriteByte((byte)'R');
        Check(stream.ReadByte() == 'G', "read deadline start acknowledgement");
        stream.ReadTimeout = 200;
        bool expired = false;
        try { stream.ReadByte(); }
        catch (IOException error) when (error.InnerException is SocketException socketError &&
                                        socketError.SocketErrorCode == SocketError.TimedOut) { expired = true; }
        Check(expired, "finite read did not time out");
        stream.ReadTimeout = 5000;
        stream.WriteByte((byte)'T');
        Check(stream.ReadByte() == 'P', "read after timeout");
        stream.ReadTimeout = -1;
        stream.WriteByte((byte)'U');
        Check(stream.ReadByte() == 'I', "infinite read");
        socket.Dispose();
        try { _ = socket.ReceiveTimeout; }
        catch (ObjectDisposedException) { return "finite read timed out and recovered"; }
        throw new InvalidOperationException("Disposed socket exposed a timeout");
    }
}
