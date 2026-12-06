package dev.latent.guest.socket.factory;

import java.io.IOException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.SocketException;

/** Libraries may inspect the default server factory in the outbound-only profile. */
public abstract class ServerSocketFactory {
    private static final javax.net.ServerSocketFactory DEFAULT = new DefaultServerSocketFactory();

    protected ServerSocketFactory() { }

    public static javax.net.ServerSocketFactory getDefault() { return DEFAULT; }

    public ServerSocket createServerSocket() throws IOException {
        throw new SocketException("Unbound server sockets not implemented");
    }

    public abstract ServerSocket createServerSocket(int port) throws IOException;
    public abstract ServerSocket createServerSocket(int port, int backlog) throws IOException;
    public abstract ServerSocket createServerSocket(int port, int backlog, InetAddress address) throws IOException;
}

final class DefaultServerSocketFactory extends javax.net.ServerSocketFactory {
    private static SocketException unavailable() {
        return new SocketException("Listening sockets are unavailable in the TCP client profile");
    }

    @Override public ServerSocket createServerSocket() throws IOException { throw unavailable(); }
    @Override public ServerSocket createServerSocket(int port) throws IOException { throw unavailable(); }
    @Override public ServerSocket createServerSocket(int port, int backlog) throws IOException { throw unavailable(); }
    @Override public ServerSocket createServerSocket(int port, int backlog, InetAddress address) throws IOException {
        throw unavailable();
    }
}
