package dev.latent.guest.tls.channels;

public abstract class SocketChannel {
    private SocketChannel() {}

    public static java.nio.channels.SocketChannel open() {
        throw new UnsupportedOperationException("nonblocking Java socket channels");
    }

    public abstract java.net.Socket socket();
}
