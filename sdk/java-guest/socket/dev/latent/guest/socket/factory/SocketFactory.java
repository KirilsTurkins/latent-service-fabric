package dev.latent.guest.socket.factory;

import java.io.IOException;
import java.net.InetAddress;
import java.net.Socket;
import java.net.SocketException;

/** Standard client factory for the explicitly selected TCP socket profile. */
public abstract class SocketFactory {
    private static final javax.net.SocketFactory DEFAULT = new DefaultSocketFactory();

    protected SocketFactory() { }

    public static javax.net.SocketFactory getDefault() { return DEFAULT; }

    public Socket createSocket() throws IOException {
        var failure = new SocketException("Unconnected sockets not implemented");
        failure.initCause(new UnsupportedOperationException());
        throw failure;
    }

    public abstract Socket createSocket(String host, int port) throws IOException;
    public abstract Socket createSocket(InetAddress address, int port) throws IOException;
    public abstract Socket createSocket(String host, int port, InetAddress localAddress, int localPort) throws IOException;
    public abstract Socket createSocket(InetAddress address, int port, InetAddress localAddress, int localPort) throws IOException;
}

final class DefaultSocketFactory extends javax.net.SocketFactory {
    @Override public Socket createSocket() { return new Socket(); }

    @Override public Socket createSocket(String host, int port) throws IOException {
        return new Socket(host, port);
    }

    @Override public Socket createSocket(InetAddress address, int port) throws IOException {
        return new Socket(address, port);
    }

    private static void requireAutomaticLocalEndpoint(InetAddress address, int port) throws SocketException {
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        if (port != 0 || (address != null && !address.isAnyLocalAddress()))
            throw new SocketException("The provider selects the local TCP endpoint");
    }

    @Override public Socket createSocket(String host, int port, InetAddress localAddress, int localPort)
            throws IOException {
        requireAutomaticLocalEndpoint(localAddress, localPort);
        return createSocket(host, port);
    }

    @Override public Socket createSocket(InetAddress address, int port, InetAddress localAddress, int localPort)
            throws IOException {
        requireAutomaticLocalEndpoint(localAddress, localPort);
        return createSocket(address, port);
    }
}
