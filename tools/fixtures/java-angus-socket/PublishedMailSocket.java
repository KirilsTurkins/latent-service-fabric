package dev.latent.app;

import java.io.EOFException;
import java.io.IOException;
import java.net.Socket;
import java.net.SocketException;
import java.util.Arrays;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.eclipse.angus.mail.util.WriteTimeoutSocket;

public final class PublishedMailSocket {
    private PublishedMailSocket() {}
    public static String exchange(String host, int port, boolean lost) throws IOException {
        byte[] sent = {(byte)(lost ? 1 : 0), 80, -1, 13};
        byte[] reply = new byte[sent.length];
        try (WriteTimeoutSocket socket = new WriteTimeoutSocket(host, port, 3000)) {
            socket.getOutputStream().write(sent, 0, sent.length);
            int offset = 0;
            while (offset < reply.length) {
                int count = socket.getInputStream().read(reply, offset, reply.length - offset);
                if (count < 0) throw new EOFException("missing reply");
                offset += count;
            }
        }
        if (!Arrays.equals(sent, reply)) throw new IOException("unexpected bytes");
        return "echoed";
    }

    private static String closeDuringRead(String host, int port) throws Exception {
        var timers = new ScheduledThreadPoolExecutor(1);
        try (Socket socket = new Socket(host, port)) {
            socket.setSoTimeout(1800);
            socket.getOutputStream().write(3);
            var input = socket.getInputStream();
            var closing = timers.schedule(() -> {
                socket.close();
                return true;
            }, 600, TimeUnit.MILLISECONDS);
            try {
                input.read();
                throw new IOException("read returned after local close");
            } catch (SocketException expected) {
                if (!socket.isClosed() || !closing.get()) throw expected;
                return "sibling closed pending read";
            }
        } finally {
            timers.shutdownNow();
        }
    }

    private static String expireWrite(String host, int port) throws IOException {
        byte[] payload = new byte[16 * 1024];
        Arrays.fill(payload, (byte)90);
        try (WriteTimeoutSocket socket = new WriteTimeoutSocket(host, port, 600)) {
            var output = socket.getOutputStream();
            output.write(2);
            if (socket.getInputStream().read() != 2) throw new IOException("missing write gate");
            try {
                for (int window = 0; window < 256; window++) output.write(payload);
            } catch (IOException failure) {
                if (!socket.isClosed()) throw failure;
                return "Angus closed pending write";
            }
            throw new IOException("write completed before deadline");
        }
    }

    public static String run(String mode, String host, int port) throws Exception {
        if (mode.startsWith("cost-")) return SocketSchedulerCost.run(mode, host, port);
        if ("read-close".equals(mode)) return closeDuringRead(host, port);
        if ("write-deadline".equals(mode)) return expireWrite(host, port);
        return exchange(host, port, "lost".equals(mode));
    }

    public static void main(String[] args) throws Exception {
        try {
            System.out.println(run(args[0], args[1], Integer.parseInt(args[2])));
        } catch (EOFException expected) {
            if (!"lost".equals(args[0])) throw expected;
            System.out.println(expected.getClass().getName() + "/" + expected.getMessage());
        }
    }
}
