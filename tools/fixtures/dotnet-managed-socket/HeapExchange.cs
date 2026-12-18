using System;
using System.Buffers.Binary;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class HeapExchange
{
    private static readonly TimeSpan Limit = TimeSpan.FromSeconds(3);

    public static string Run(string mode, int port)
    {
        int length = mode == "heap-empty" ? 0 : 256 * 1024;
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        var frame = new byte[25];
        Observe(stream, frame, 'B');
        int checksum = HoldUntilReply(stream, frame, length, out var observed);
        Observe(stream, frame, 'F');
        if (length != 0 && observed.TryGetTarget(out _))
            throw new InvalidOperationException("The finished worker retained its capture");
        if (stream.ReadByte() != 'A' || checksum != (length == 0 ? 0 : 2080))
            throw new InvalidDataException("Managed capture changed");
        return length == 0 ? "empty task capture released" : "262144-byte task capture released";
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    private static int HoldUntilReply(NetworkStream stream, byte[] frame, int length, out WeakReference<byte[]> observed)
    {
        var ready = new TaskCompletionSource<WeakReference<byte[]>>(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        var worker = Task.Run(async () => {
            var bytes = new byte[length];
            for (int i = 0; i < bytes.Length; i += 4096)
                bytes[i] = checked((byte)(i / 4096 + 1));
            ready.SetResult(new WeakReference<byte[]>(bytes));
            await release.Task.ConfigureAwait(false);
            int sum = 0;
            for (int i = 0; i < bytes.Length; i += 4096)
                sum += bytes[i];
            GC.KeepAlive(bytes);
            return sum;
        });
        try {
            observed = ready.Task.WaitAsync(Limit).GetAwaiter().GetResult();
            if (worker.IsCompleted) throw new InvalidOperationException("Capture was not parked");
            Observe(stream, frame, 'H');
            if (stream.ReadByte() != 'P') throw new IOException("Missing peer release");
        } finally {
            release.TrySetResult(true);
        }
        return worker.WaitAsync(Limit).GetAwaiter().GetResult();
    }

    private static void Observe(NetworkStream stream, byte[] frame, char phase)
    {
        GC.Collect();
        long allocated = GC.GetTotalAllocatedBytes(precise: true);
        long managed = GC.GetTotalMemory(forceFullCollection: false);
        int collections = GC.CollectionCount(0);
        frame[0] = (byte)phase;
        BinaryPrimitives.WriteInt64LittleEndian(frame.AsSpan(1), allocated);
        BinaryPrimitives.WriteInt64LittleEndian(frame.AsSpan(9), managed);
        BinaryPrimitives.WriteInt64LittleEndian(frame.AsSpan(17), collections);
        stream.Write(frame, 0, frame.Length);
    }
}
