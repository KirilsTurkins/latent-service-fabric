using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;
using System.Text;

namespace Lsf.GuestTls;

public sealed unsafe class Client
{
    private const int Window = 16384;
    private readonly Stream wire;
    private readonly bool leaveOpen;
    private readonly object sender;
    private readonly RemoteCertificateValidationCallback? defaultValidation;
    private byte[]? incoming, outgoing;
    private nint session;
    private int offset, remaining, busy;
    private int disposed;
    private bool eof, authenticated, attempted, writeClosed;
    private bool Closed => Volatile.Read(ref disposed) != 0;
    private string target = string.Empty;
    private X509Certificate2? peer;
    private SslProtocols protocol;
    private TlsCipherSuite cipher;

    public Client(object sender, Stream wire, bool leaveOpen, RemoteCertificateValidationCallback? validation,
                  LocalCertificateSelectionCallback? selection, EncryptionPolicy policy)
    {
        ValidateInner(wire);
        if (selection != null || policy != EncryptionPolicy.RequireEncryption)
            throw new NotSupportedException("The guest TLS profile supports server authentication and encrypted records.");
        this.sender = sender;
        this.wire = wire;
        this.leaveOpen = leaveOpen;
        defaultValidation = validation;
    }

    public static void ValidateInner(Stream inner)
    {
        ArgumentNullException.ThrowIfNull(inner);
        if (inner == Stream.Null || !inner.CanRead || !inner.CanWrite)
            throw new ArgumentException("TLS requires a readable and writable stream.", nameof(inner));
    }

    public bool IsAuthenticated => authenticated && !Closed;
    public bool IsEncrypted => IsAuthenticated;
    public bool IsSigned => IsAuthenticated;
    public bool IsServer => false;
    public bool IsMutuallyAuthenticated => false;
    public bool CanSeek => false;
    public bool CanRead => IsAuthenticated && wire.CanRead;
    public bool CanWrite => IsAuthenticated && !writeClosed && wire.CanWrite;
    public bool CanTimeout => wire.CanTimeout;
    public int ReadTimeout { get => wire.ReadTimeout; set => wire.ReadTimeout = value; }
    public int WriteTimeout { get => wire.WriteTimeout; set => wire.WriteTimeout = value; }
    public string TargetHostName => target;
    public SslProtocols SslProtocol { get { Ready(); return protocol; } }
    public TlsCipherSuite NegotiatedCipherSuite { get { Ready(); return cipher; } }
    public X509Certificate? LocalCertificate { get { Ready(); return null; } }
    public X509Certificate? RemoteCertificate
    {
        get {
            Enter();
            try { Ready(); return PeerCertificate(); }
            finally { Exit(); }
        }
    }

    private X509Certificate2 PeerCertificate()
    {
        if (peer != null) return peer;
        int length = Native.Certificate(session, 0, null, 0);
        if (length <= 0 || length > 65536) throw new AuthenticationException("The TLS peer certificate is unavailable.");
        byte[] der = new byte[length];
        fixed (byte* bytes = der)
            if (Native.Certificate(session, 0, bytes, (nuint)length) != length)
                throw new AuthenticationException("The TLS peer certificate changed.");
        return peer = X509CertificateLoader.LoadCertificate(der);
    }

    private void Enter()
    {
        ObjectDisposedException.ThrowIf(Closed, this);
        if (Interlocked.CompareExchange(ref busy, 1, 0) != 0)
            throw new InvalidOperationException("Another TLS operation is active.");
    }
    private void Ready()
    {
        ObjectDisposedException.ThrowIf(Closed, this);
        if (!authenticated) throw new InvalidOperationException("TLS authentication has not completed.");
    }
    private void ReleaseSession()
    {
        var handle = Interlocked.Exchange(ref session, 0);
        authenticated = false;
        if (handle != 0) Native.Free(handle);
        incoming = outgoing = null;
        peer = null;
    }

    public void AuthenticateAsClient(string targetHost) =>
        AuthenticateAsClient(new SslClientAuthenticationOptions { TargetHost = targetHost });

    public void AuthenticateAsClient(string targetHost, X509CertificateCollection? clientCertificates,
                                     SslProtocols enabledSslProtocols, bool checkCertificateRevocation) =>
        AuthenticateAsClient(new SslClientAuthenticationOptions {
            TargetHost = targetHost, ClientCertificates = clientCertificates, EnabledSslProtocols = enabledSslProtocols,
            CertificateRevocationCheckMode = checkCertificateRevocation ? X509RevocationMode.Online : X509RevocationMode.NoCheck
        });

    public void AuthenticateAsClient(SslClientAuthenticationOptions options)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentException.ThrowIfNullOrEmpty(options.TargetHost);
        if (options.TargetHost.Length > 253 || options.TargetHost.Any(ch => ch <= 32 || ch >= 127))
            throw new ArgumentException("TLS requires a canonical ASCII host name.", nameof(options));
        if (options.ClientCertificates?.Count > 0 || options.ClientCertificateContext != null ||
            options.LocalCertificateSelectionCallback != null || options.CipherSuitesPolicy != null ||
            options.CertificateChainPolicy != null || options.ApplicationProtocols?.Count > 0 ||
            options.CertificateRevocationCheckMode != X509RevocationMode.NoCheck ||
            options.EncryptionPolicy != EncryptionPolicy.RequireEncryption)
            throw new NotSupportedException("The requested TLS client policy is outside the guest profile.");
        uint versions = options.EnabledSslProtocols switch {
            SslProtocols.None or (SslProtocols.Tls12 | SslProtocols.Tls13) => 3,
            SslProtocols.Tls12 => 1,
            SslProtocols.Tls13 => 2,
            _ => throw new NotSupportedException("The guest TLS profile supports TLS 1.2 and TLS 1.3.")
        };
        var validation = options.RemoteCertificateValidationCallback ?? defaultValidation;
        if (defaultValidation != null && validation != defaultValidation)
            throw new InvalidOperationException("TLS has two different certificate validation callbacks.");
        Enter();
        try {
            if (attempted) throw new InvalidOperationException("TLS authentication was already attempted.");
            attempted = true;
            target = options.TargetHost;
            byte[] host = Encoding.ASCII.GetBytes(target);
            incoming = new byte[Window];
            outgoing = new byte[Window];
            fixed (byte* bytes = host) session = Native.Open(bytes, (nuint)host.Length, versions);
            if (session == 0) throw new AuthenticationException("Unable to initialize the TLS client.");
            try {
                Pump(Native.Action.Handshake, Span<byte>.Empty);
                protocol = Native.Version(session) switch {
                    0x0303 => SslProtocols.Tls12,
                    0x0304 => SslProtocols.Tls13,
                    _ => throw new AuthenticationException("Unknown TLS version.")
                };
                cipher = (TlsCipherSuite)Native.Cipher(session);
                if (validation != null && !validation(sender, PeerCertificate(), null, SslPolicyErrors.None))
                    throw new AuthenticationException("The certificate validation callback rejected the peer.");
                authenticated = true;
            } catch {
                ReleaseSession();
                throw;
            }
        } finally { Exit(); }
    }

    private int Pump(Native.Action action, Span<byte> plaintext)
    {
        var input = incoming!;
        var output = outgoing!;
        while (true) {
            if (Closed && action != Native.Action.Close) throw new ObjectDisposedException(nameof(Client));
            Native.Progress progress;
            Native.State state;
            fixed (byte* from = input, to = output, plain = plaintext)
                state = Native.Step(session, action, from + offset, (nuint)remaining, eof ? 1 : 0,
                                    to, (nuint)output.Length, plain, (nuint)plaintext.Length, out progress);
            if (progress.Consumed > remaining || progress.Produced > output.Length)
                throw new IOException("TLS returned an invalid buffer range.");
            offset += (int)progress.Consumed;
            remaining -= (int)progress.Consumed;
            if (progress.Produced > 0) wire.Write(output, 0, (int)progress.Produced);
            switch (state) {
                case Native.State.Done: return checked((int)progress.Plaintext);
                case Native.State.PeerClosed when action == Native.Action.Read: return 0;
                case Native.State.NeedOutput when progress.Produced > 0: continue;
                case Native.State.NeedInput when remaining == 0 && !eof:
                    offset = 0;
                    remaining = wire.Read(input, 0, input.Length);
                    eof = remaining == 0;
                    continue;
                default:
                    if (action == Native.Action.Handshake) throw new AuthenticationException("The TLS handshake failed.");
                    throw new IOException("The TLS peer closed unexpectedly or sent an invalid record.");
            }
        }
    }

    public int Read(byte[] buffer, int offset, int count) => Read(buffer.AsSpanChecked(offset, count));
    public int Read(Span<byte> buffer)
    {
        Ready();
        if (buffer.IsEmpty) return 0;
        Enter();
        try {
            var output = buffer[..Math.Min(buffer.Length, Window)];
            int count = Pump(Native.Action.Read, output);
            if (count > output.Length) throw new IOException("Invalid TLS read count.");
            return count;
        } catch { ReleaseSession(); throw; }
        finally { Exit(); }
    }
    public void Write(byte[] buffer, int offset, int count) => Write(buffer.AsSpanChecked(offset, count));
    public void Write(byte[] buffer) { ArgumentNullException.ThrowIfNull(buffer); Write(buffer.AsSpan()); }
    public void Write(ReadOnlySpan<byte> buffer)
    {
        Ready();
        if (writeClosed) throw new InvalidOperationException("The TLS write side is closed.");
        Enter();
        try {
            while (!buffer.IsEmpty) {
                int count = Math.Min(Window, buffer.Length);
                fixed (byte* bytes = buffer)
                    if (Native.Queue(session, bytes, (nuint)count) != 1)
                        throw new IOException("TLS refused an application record.");
                if (Pump(Native.Action.Write, Span<byte>.Empty) != count)
                    throw new IOException("TLS returned an incomplete record.");
                buffer = buffer[count..];
            }
        } catch { ReleaseSession(); throw; }
        finally { Exit(); }
    }
    public void Flush() => wire.Flush();

    private void Exit()
    {
        Volatile.Write(ref busy, 0);
        if (Closed && Interlocked.CompareExchange(ref busy, 1, 0) == 0) {
            try { ReleaseSession(); }
            finally { Volatile.Write(ref busy, 0); }
        }
    }

    public static void CloseInner(Stream inner, bool leaveOpen, bool disposing)
    {
        if (!disposing) return;
        if (leaveOpen) inner.Flush();
        else inner.Dispose();
    }

    public static ValueTask CloseInnerAsync(Stream inner, bool leaveOpen)
    {
        if (!leaveOpen) return inner.DisposeAsync();
        inner.Flush();
        return default;
    }

    public void Dispose(bool disposing)
    {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;
        try {
            // An in-flight canonical read can still own the native buffers.
            // It frees them when the read returns through Exit.
            if (Interlocked.CompareExchange(ref busy, 1, 0) == 0) {
                try {
                    if (disposing && authenticated && !writeClosed) {
                        writeClosed = true;
                        Pump(Native.Action.Close, Span<byte>.Empty);
                    }
                } finally {
                    ReleaseSession();
                    Volatile.Write(ref busy, 0);
                }
            }
        } finally {
            if (disposing) {
                GC.SuppressFinalize(this);
                CloseInner(wire, leaveOpen, true);
            }
        }
    }
    ~Client() { ReleaseSession(); }
    public ValueTask DisposeAsync() { Dispose(true); return default; }
}

internal static class ArrayRange
{
    internal static Span<byte> AsSpanChecked(this byte[] buffer, int offset, int count)
    {
        ArgumentNullException.ThrowIfNull(buffer);
        ArgumentOutOfRangeException.ThrowIfNegative(offset);
        ArgumentOutOfRangeException.ThrowIfNegative(count);
        if (offset > buffer.Length - count) throw new ArgumentException("The range exceeds the buffer.");
        return buffer.AsSpan(offset, count);
    }
}
