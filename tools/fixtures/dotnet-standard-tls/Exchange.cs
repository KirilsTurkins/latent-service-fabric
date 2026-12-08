using System;
using System.IO;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;

namespace StandardNetworking;

public static class SecureExchange
{
    private static string Line(Stream stream)
    {
        var buffer = new byte[32];
        int count = 0;
        while (count < buffer.Length) {
            if (stream.Read(buffer, count, 1) != 1) throw new EndOfStreamException();
            if (buffer[count++] == 10) return Encoding.ASCII.GetString(buffer, 0, count - 1);
        }
        throw new InvalidDataException("TLS response exceeds its expected length.");
    }

    public static string Run(string mode, string address, string peerName, int port, X509Certificate2? stockRoot = null)
    {
        using var tcp = new TcpClient();
        tcp.Connect(address, port);
        using var wire = tcp.GetStream();
        if (mode == "starttls") {
            byte[] command = Encoding.ASCII.GetBytes("STARTTLS\n");
            wire.Write(command, 0, command.Length);
            if (Line(wire) != "OK") throw new InvalidDataException("TLS upgrade refused.");
        }
        using var stream = new SslStream(wire, leaveInnerStreamOpen: true);
        var options = new SslClientAuthenticationOptions {
            TargetHost = peerName,
            EnabledSslProtocols = mode == "direct" ? SslProtocols.Tls13 : SslProtocols.Tls12,
            CertificateRevocationCheckMode = X509RevocationMode.NoCheck,
            RemoteCertificateValidationCallback = (_, certificate, _, errors) =>
                errors == SslPolicyErrors.None && certificate is X509Certificate2 leaf &&
                leaf.GetCertHashString(HashAlgorithmName.SHA256) == PeerPin.Sha256
        };
        if (stockRoot != null) {
            var chain = new X509ChainPolicy { TrustMode = X509ChainTrustMode.CustomRootTrust,
                RevocationMode = X509RevocationMode.NoCheck };
            chain.CustomTrustStore.Add(stockRoot);
            options.CertificateChainPolicy = chain;
        }
        try { stream.AuthenticateAsClient(options); }
        catch (AuthenticationException) { return "TLS peer rejected"; }
        if (stream.RemoteCertificate is not X509Certificate2 peer || peer.HasPrivateKey || peer.Version != 3 ||
            peer.NotBefore >= peer.NotAfter || peer.GetSerialNumberString() != peer.SerialNumber ||
            peer.RawDataMemory.Span.Length != peer.GetRawCertData().Length)
            throw new InvalidDataException("Unexpected public certificate.");
        byte[] ping = Encoding.ASCII.GetBytes("ping\n");
        stream.Write(ping, 0, ping.Length);
        return (stream.SslProtocol == SslProtocols.Tls13 ? "TLSv1.3:" : "TLSv1.2:") + Line(stream);
    }
}
