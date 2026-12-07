using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using MailKit.Net.Smtp;
using MailKit.Security;
using MimeKit;

namespace OrdinaryMail;

public static class MessageDelivery
{
    private const string Source =
        "From: Sender <sender@example.test>\r\n" +
        "To: Recipient <recipient@example.test>\r\n" +
        "Date: Fri, 4 Dec 2026 12:00:00 +0000\r\n" +
        "Message-Id: <sdk-message@example.test>\r\n" +
        "Subject: SDK message\r\n" +
        "MIME-Version: 1.0\r\n" +
        "Content-Type: text/plain; charset=us-ascii\r\n\r\n" +
        ".first line\r\nsecond line\r\n";

    public static string Send(int port, string? stockLocalDomain = null, bool hostAndPort = false)
    {
        using var input = new MemoryStream(Encoding.ASCII.GetBytes(Source));
        using var message = MimeMessage.Load(input);
        using var tcp = hostAndPort ? null : new TcpClient();
        using var client = new SmtpClient();
        if (stockLocalDomain != null) client.LocalDomain = stockLocalDomain;
        if (tcp == null) {
            client.Timeout = 5000;
            client.Connect("127.0.0.1", port, SecureSocketOptions.None);
        } else {
            tcp.Connect(IPAddress.Loopback, port);
            client.Connect(tcp.GetStream(), "127.0.0.1", port, SecureSocketOptions.None);
        }
        try {
            var response = client.Send(new SmtpSendRequest(message));
            if (response.AcceptedRecipients.Count != 1 || response.RejectedRecipients.Count != 0)
                throw new InvalidDataException("Unexpected recipient result");
            client.Disconnect(true);
            return "accepted " + response.ResponseText;
        } catch (SmtpCommandException rejected) {
            if (client.IsConnected) client.Disconnect(true);
            return rejected.ErrorCode + " " + (int)rejected.StatusCode;
        } catch (SmtpProtocolException lost) {
            return lost.GetType().Name;
        } catch (IOException lost) {
            return lost.GetType().Name;
        }
    }
}
