using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;

namespace Lsf.GuestTls;

public sealed unsafe class CertificateData
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Info
    {
        public int Version, SerialOffset, SerialSize;
        public fixed int NotBefore[6];
        public fixed int NotAfter[6];
    }

    [DllImport("lsf_guest_tls", EntryPoint = "lsf_dotnet_x509_parse")]
    private static extern int Parse(byte* der, nuint length, out Info parsed);

    [DllImport("lsf_guest_tls", EntryPoint = "lsf_dotnet_x509_fingerprint")]
    private static extern int Fingerprint(byte* der, nuint length, uint bits, byte* hash, nuint capacity);

    private readonly byte[] raw;
    private readonly byte[] serial;
    private readonly DateTime fromUtc, toUtc;

    public CertificateData(byte[] data)
    {
        ArgumentNullException.ThrowIfNull(data);
        if (data.Length is 0 or > 65536) throw new ArgumentException("Expected a bounded DER certificate.", nameof(data));
        raw = (byte[])data.Clone();
        Info info;
        fixed (byte* bytes = raw)
            if (Parse(bytes, (nuint)raw.Length, out info) != 1)
                throw new FormatException("Invalid DER certificate.");
        var number = raw.AsSpan(info.SerialOffset, info.SerialSize);
        // DER can encode a positive integer with a leading sign octet.
        if (number.Length > 1 && number[0] == 0) number = number[1..];
        serial = number.ToArray();
        Version = info.Version;
        fromUtc = Utc(info.NotBefore);
        toUtc = Utc(info.NotAfter);
    }

    private static DateTime Utc(int* value) => new(value[0], value[1], value[2], value[3], value[4], value[5], DateTimeKind.Utc);

    public static CertificateData Require(CertificateData? record) =>
        record ?? throw new InvalidOperationException("The certificate has been reset or disposed.");

    public bool HasPrivateKey => false;
    public int Version { get; }
    public DateTime NotBefore => fromUtc.ToLocalTime();
    public DateTime NotAfter => toUtc.ToLocalTime();
    public byte[] RawData => (byte[])raw.Clone();
    public ReadOnlyMemory<byte> RawDataMemory => RawData;
    public byte[] GetRawCertData() => RawData;
    public string GetRawCertDataString() => Convert.ToHexString(raw);
    public ReadOnlyMemory<byte> SerialNumberBytes => (byte[])serial.Clone();
    public string SerialNumber => Convert.ToHexString(serial);
    public string GetSerialNumberString() => SerialNumber;
    public byte[] GetSerialNumber()
    {
        var result = (byte[])serial.Clone();
        Array.Reverse(result);
        return result;
    }
    public byte[] Export(X509ContentType type) => type == X509ContentType.Cert ? RawData :
        throw new NotSupportedException("The guest certificate profile exports public DER certificates.");

    public byte[] GetCertHash(HashAlgorithmName name)
    {
        uint bits = name.Name switch {
            "SHA256" => 256u,
            "SHA384" => 384u,
            _ => throw new NotSupportedException("The guest certificate profile supports SHA-256 and SHA-384 fingerprints.")
        };
        var result = new byte[bits / 8];
        fixed (byte* bytes = raw, hash = result)
            if (Fingerprint(bytes, (nuint)raw.Length, bits, hash, (nuint)result.Length) != 1)
                throw new InvalidOperationException("The certificate fingerprint is unavailable.");
        return result;
    }
    public string GetCertHashString(HashAlgorithmName name) => Convert.ToHexString(GetCertHash(name));
    public static X509Certificate2 Load(ReadOnlySpan<byte> data)
    {
        if (data.Length is 0 or > 65536) throw new ArgumentException("Expected a bounded DER certificate.", nameof(data));
#pragma warning disable SYSLIB0057
        return new X509Certificate2(data.ToArray());
#pragma warning restore SYSLIB0057
    }
}
