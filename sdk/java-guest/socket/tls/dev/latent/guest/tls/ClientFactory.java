package dev.latent.guest.tls;

import java.io.IOException;
import java.net.InetAddress;
import java.net.Socket;
import java.net.SocketException;
import javax.net.ssl.SSLSocketFactory;

/** A layered socket reuses its caller's original, already admitted TCP connection. */
public final class ClientFactory extends SSLSocketFactory {
    @Override public String[] getDefaultCipherSuites() { return GuestTls.suites(); }
    @Override public String[] getSupportedCipherSuites() { return GuestTls.suites(); }
    @Override public Socket createSocket() { return new ClientSocket(new Socket(), null, true); }
    @Override public Socket createSocket(String host, int port) throws IOException {
        return new ClientSocket(new Socket(host, port), host, true);
    }
    @Override public Socket createSocket(InetAddress address, int port) throws IOException {
        return new ClientSocket(new Socket(address, port), address.getHostName(), true);
    }
    @Override public Socket createSocket(Socket socket, String host, int port, boolean autoClose) throws IOException {
        if (socket == null || host == null) throw new NullPointerException();
        if (port < 0 || port > 65535) throw new IllegalArgumentException("Invalid TLS peer port");
        if (!socket.isConnected() || socket.isClosed()) throw new SocketException("TLS requires a connected socket");
        return new ClientSocket(socket, host, autoClose);
    }
    @Override public Socket createSocket(String host, int port, InetAddress local, int localPort) throws IOException {
        return new ClientSocket(javax.net.SocketFactory.getDefault().createSocket(host, port, local, localPort), host, true);
    }
    @Override public Socket createSocket(InetAddress address, int port, InetAddress local, int localPort) throws IOException {
        return new ClientSocket(javax.net.SocketFactory.getDefault().createSocket(address, port, local, localPort),
                                address.getHostName(), true);
    }
}
