package dev.latent.app;

import java.io.EOFException;
import java.io.IOException;
import java.util.Arrays;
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

    public static void main(String[] args) throws Exception {
        try {
            System.out.println(exchange(args[1], Integer.parseInt(args[2]), "lost".equals(args[0])));
        } catch (EOFException expected) {
            if (!"lost".equals(args[0])) throw expected;
            System.out.println(expected.getClass().getName() + "/" + expected.getMessage());
        }
    }
}
