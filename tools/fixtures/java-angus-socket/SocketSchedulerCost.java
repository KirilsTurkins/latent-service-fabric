package dev.latent.app;

import java.io.IOException;
import java.net.Socket;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Retain the same application array through a direct or scheduled socket read. */
final class SocketSchedulerCost {
    private SocketSchedulerCost() {}

    static String run(String mode, String host, int port) throws Exception {
        if (mode.equals("cost-gc-scheduled")) return CapturedMailBuffer.run(host, port);
        byte[] retained = new byte[32 * 1024];
        for (int i = 0; i < retained.length; i++) retained[i] = (byte)(31 * i + 7);
        if (mode.equals("cost-local-first") || mode.equals("cost-local-repeat"))
            return checksum(retained);
        if (mode.equals("cost-direct")) return waitForPeer(retained, host, port);
        if (!mode.equals("cost-scheduled")) throw new IllegalArgumentException(mode);

        var executor = Executors.newSingleThreadScheduledExecutor();
        try {
            return executor.schedule(() -> waitForPeer(retained, host, port),
                                     20, TimeUnit.MILLISECONDS).get();
        } finally {
            executor.shutdown();
        }
    }

    private static String waitForPeer(byte[] retained, String host, int port) throws IOException {
        try (Socket socket = new Socket(host, port)) {
            socket.setSoTimeout(3500);
            socket.getOutputStream().write(new byte[]{45, 46});
            if (socket.getInputStream().read() != 47) throw new IOException("missing gate reply");
            return checksum(retained);
        }
    }

    static String checksum(byte[] retained) {
        int sum = 0;
        for (byte value : retained) sum += value & 255;
        return retained.length + "/" + sum;
    }
}
