package dev.latent.app;

import java.io.IOException;
import java.lang.ref.WeakReference;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import org.eclipse.angus.mail.util.WriteTimeoutSocket;

/** The accepted callback is the sole strong owner of the captured array. */
final class CapturedMailBuffer {
    private CapturedMailBuffer() {}

    private static final class HeapSamples {
        final Runtime runtime = Runtime.getRuntime();
        final long maximum = runtime.maxMemory();
        final long[] totals = new long[4];
        final long[] free = new long[4];

        void sample(int index) {
            totals[index] = runtime.totalMemory();
            free[index] = runtime.freeMemory();
        }

        String measurements() {
            StringBuilder values = new StringBuilder().append(maximum);
            for (int i = 0; i < free.length; i++) {
                values.append('/').append(totals[i]).append('/').append(free[i]);
            }
            return values.toString();
        }
    }

    private static final class Gate {
        private boolean open;

        synchronized void await() throws InterruptedException {
            while (!open) wait();
        }

        synchronized void release() {
            open = true;
            notifyAll();
        }
    }

    private static final class Pending {
        final ScheduledFuture<String> result;
        final WeakReference<byte[]> bytes;

        Pending(ScheduledFuture<String> result, WeakReference<byte[]> bytes) {
            this.result = result;
            this.bytes = bytes;
        }
    }

    private static WeakReference<Object> discarded() {
        Object object = new Object();
        WeakReference<Object> observed = new WeakReference<>(object);
        if (observed.get() != object) throw new IllegalStateException("missing collection witness");
        return observed;
    }

    private static void collect() {
        WeakReference<Object> witness = discarded();
        System.gc();
        if (witness.get() != null) throw new IllegalStateException("collection was not observed");
    }

    private static Pending submit(ScheduledExecutorService executor, Gate gate, String host, int port, HeapSamples heap) {
        heap.sample(0);
        byte[] retained = new byte[256 * 1024];
        heap.sample(1);
        // The byte pattern repeats every 256 entries. Copying initialized bytes
        // keeps the queued buffer identical across different host CPU speeds.
        for (int i = 0; i < 256; i++) retained[i] = (byte)(31 * i + 7);
        for (int filled = 256; filled < retained.length; filled *= 2) {
            System.arraycopy(retained, 0, retained, filled, filled);
        }
        WeakReference<byte[]> observer = new WeakReference<>(retained);
        ScheduledFuture<String> result = executor.schedule(() -> {
            gate.await();
            try (WriteTimeoutSocket socket = new WriteTimeoutSocket(host, port, 3000)) {
                socket.setSoTimeout(3500);
                socket.getOutputStream().write(new byte[]{45, 46});
                if (socket.getInputStream().read() != 47) throw new IOException("missing gate reply");
            }
            return SocketSchedulerCost.checksum(retained);
        }, 20, TimeUnit.MILLISECONDS);
        return new Pending(result, observer);
    }

    private static WeakReference<byte[]> runWorker(String host, int port, HeapSamples heap) throws Exception {
        var executor = Executors.newSingleThreadScheduledExecutor();
        Gate gate = new Gate();
        try {
            Pending pending = submit(executor, gate, host, port, heap);
            try {
                collect();
                if (pending.bytes.get() == null) throw new IllegalStateException("queued capture lost");
                heap.sample(2);
            } finally {
                gate.release();
            }
            if (!"262144/33423360".equals(pending.result.get()))
                throw new IllegalStateException("buffer changed across the socket read");
            return pending.bytes;
        } finally {
            executor.shutdown();
            if (!executor.awaitTermination(5, TimeUnit.SECONDS))
                throw new IllegalStateException("scheduled worker did not terminate");
        }
    }

    static String run(String host, int port) throws Exception {
        HeapSamples heap = new HeapSamples();
        WeakReference<byte[]> bytes = runWorker(host, port, heap);
        collect();
        if (bytes.get() != null) throw new IllegalStateException("completed capture retained");
        heap.sample(3);
        return "queued-live/retired-cleared/262144/33423360|" + heap.measurements();
    }
}
