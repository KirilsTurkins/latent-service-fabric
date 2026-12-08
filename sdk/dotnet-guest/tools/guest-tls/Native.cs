using System.Runtime.InteropServices;

namespace Lsf.GuestTls;

internal static unsafe class Native
{
    private const string Library = "lsf_guest_tls";

    internal enum Action { Handshake, Read, Write, Close }
    internal enum State { Done, NeedInput, NeedOutput, PeerClosed, UnexpectedEof, Error, Invalid }

    [StructLayout(LayoutKind.Sequential)]
    internal struct Progress
    {
        internal uint Consumed, Produced, Plaintext;
        internal int Error;
    }

    [DllImport(Library, EntryPoint = "lsf_dotnet_tls_open")]
    internal static extern nint Open(byte* host, nuint length, uint versions);
    [DllImport(Library, EntryPoint = "lsf_tls_free")]
    internal static extern void Free(nint session);
    [DllImport(Library, EntryPoint = "lsf_tls_version")]
    internal static extern int Version(nint session);
    [DllImport(Library, EntryPoint = "lsf_tls_cipher")]
    internal static extern int Cipher(nint session);
    [DllImport(Library, EntryPoint = "lsf_tls_peer_der")]
    internal static extern int Certificate(nint session, uint index, byte* buffer, nuint size);
    [DllImport(Library, EntryPoint = "lsf_tls_queue_write")]
    internal static extern int Queue(nint session, byte* data, nuint size);
    [DllImport(Library, EntryPoint = "lsf_tls_step")]
    internal static extern State Step(nint session, Action action, byte* encrypted, nuint length, int eof,
                                     byte* output, nuint capacity, byte* plaintext, nuint maximum, out Progress result);
}
