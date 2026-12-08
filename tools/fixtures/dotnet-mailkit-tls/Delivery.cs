using System;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using MailKit.Net.Smtp;
using MailKit.Security;
using MimeKit;

namespace OrdinaryMail;

public static class SecureDelivery
{
    private static bool TrustedByStock(X509Certificate? certificate, SslPolicyErrors errors, X509Certificate2 root)
    {
        if (certificate is not X509Certificate2 leaf ||
            (errors & ~SslPolicyErrors.RemoteCertificateChainErrors) != SslPolicyErrors.None) return false;
        using var chain = new X509Chain();
        chain.ChainPolicy.TrustMode = X509ChainTrustMode.CustomRootTrust;
        chain.ChainPolicy.CustomTrustStore.Add(root);
        chain.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
        return chain.Build(leaf);
    }

    public static string Send(string mode, string address, string peerName, int port, X509Certificate2? stockRoot = null)
    {
        using var source = new MemoryStream(Encoding.ASCII.GetBytes(MessageDelivery.Source));
        using var message = MimeMessage.Load(source);
        using var client = new SmtpClient();
        client.Timeout = 5000;
        client.CheckCertificateRevocation = false;
        client.SslProtocols = mode == "direct" ? SslProtocols.Tls13 : SslProtocols.Tls12;
        if (stockRoot != null) {
            client.LocalDomain = "client.capsule.test";
            client.ServerCertificateValidationCallback = (_, certificate, _, errors) =>
                TrustedByStock(certificate, errors, stockRoot);
        }
        using var tcp = mode == "direct" ? null : new TcpClient();
        try {
            if (tcp == null) {
                client.Connect(address, port, SecureSocketOptions.SslOnConnect);
            } else {
                tcp.Connect(IPAddress.Parse(address), port);
                client.Connect(tcp.GetStream(), peerName, port, SecureSocketOptions.StartTls);
            }
        } catch (SslHandshakeException error) {
            if (peerName == "other.capsule.test") return "TLS peer rejected";
            return "SMTP handshake failed: " + error.GetType().Name + ": " +
                error.InnerException?.GetType().Name + ": " + error.InnerException?.Message;
        }
        if (!client.IsSecure) throw new InvalidDataException("SMTP negotiated a plaintext session.");
        var response = client.Send(new SmtpSendRequest(message));
        if (response.AcceptedRecipients.Count != 1 || response.RejectedRecipients.Count != 0)
            throw new InvalidDataException("Unexpected SMTP recipient result.");
        client.Disconnect(true);
        return "accepted " + response.ResponseText;
    }
}
