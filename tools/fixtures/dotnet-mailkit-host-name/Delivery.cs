using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Net.NetworkInformation;
using MailKit.Net.Smtp;
using MailKit.Security;

namespace OrdinaryMail;

public static class Delivery
{
    public static string GuestName()
    {
        var properties = IPGlobalProperties.GetIPGlobalProperties();
        var name = Dns.GetHostName();
        if (properties.HostName != name)
            throw new InvalidOperationException("The two guest host-name APIs disagree");
        try {
            _ = properties.DomainName;
        } catch (PlatformNotSupportedException) {
            return name;
        }
        throw new InvalidOperationException("Unexpected network-domain support");
    }

    public static string Construct()
    {
        using var client = new SmtpClient();
        client.Timeout = 5000;
        return GuestName();
    }

    public static string ConnectStream(int port, string? stockLocalDomain = null, bool buffered = true)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using Stream stream = buffered ? new BufferedStream(tcp.GetStream()) : tcp.GetStream();
        using var client = new SmtpClient();
        if (stockLocalDomain != null) client.LocalDomain = stockLocalDomain;
        client.Connect(stream, "127.0.0.1", port, SecureSocketOptions.None);
        client.NoOp();
        client.Disconnect(true);
        return "accepted NOOP and QUIT";
    }

    public static string Connect(int port, string? stockLocalDomain = null)
    {
        using var client = new SmtpClient();
        // Stock .NET runs on a separate machine. Give the reference client the
        // same public EHLO name. The guest uses MailKit's normal default.
        if (stockLocalDomain != null) client.LocalDomain = stockLocalDomain;
        client.Timeout = 5000;
        client.Connect("127.0.0.1", port, SecureSocketOptions.None);
        client.NoOp();
        client.Disconnect(true);
        return "accepted NOOP and QUIT";
    }
}
