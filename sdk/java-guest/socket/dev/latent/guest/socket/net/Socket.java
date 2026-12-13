package dev.latent.guest.socket.net;

import dev.latent.guest.socket.TcpStream;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.SocketAddress;
import java.net.UnknownHostException;

/** Ordinary blocking calls park the current admitted Java fiber. */
public class Socket implements Closeable {
    private final TcpStream stream = new TcpStream();

    public Socket() { }
    public Socket(java.net.Proxy proxy) {
        if (proxy == null) throw new IllegalArgumentException("Invalid Proxy");
        if (proxy != java.net.Proxy.NO_PROXY)
            throw new UnsupportedOperationException("java-proxy-transport-not-qualified");
    }
    public Socket(String host, int port) throws IOException {
        stream.connect(host, port, 0);
    }
    public Socket(java.net.InetAddress address, int port) throws IOException {
        if (address == null) throw new NullPointerException();
        connect(new InetSocketAddress(address, port));
    }
    public void connect(SocketAddress endpoint) throws IOException { connect(endpoint, 0); }
    public void connect(SocketAddress endpoint, int timeout) throws IOException {
        if (endpoint == null) throw new IllegalArgumentException("connect: The address can't be null");
        if (timeout < 0) throw new IllegalArgumentException("connect: timeout can't be negative");
        stream.checkConnectable();
        if (!(endpoint instanceof InetSocketAddress address)) throw new IllegalArgumentException("Unsupported address type");
        if (address.isUnresolved()) {
            stream.close();
            throw new UnknownHostException(address.getHostString());
        }
        if ((Object) address instanceof TcpStream.Address retained) {
            stream.connect(retained.connectHost(), address.getPort(), timeout, retained.namedPeer(), address.getAddress());
        } else {
            stream.connect(address.getHostString(), address.getPort(), timeout);
        }
    }
    public void bind(SocketAddress endpoint) throws IOException {
        if (isClosed()) throw new java.net.SocketException("Socket is closed");
        if (isBound()) throw new java.net.SocketException("Already bound");
        if (endpoint != null && !(endpoint instanceof InetSocketAddress))
            throw new IllegalArgumentException("Unsupported address type");
        if (endpoint instanceof InetSocketAddress address && address.isUnresolved())
            throw new java.net.SocketException("Unresolved address");
        throw new java.net.SocketException("Explicit local binding is unavailable in the TCP client profile");
    }
    public InputStream getInputStream() throws IOException { return stream.input(); }
    public OutputStream getOutputStream() throws IOException { return stream.output(); }
    public void setSoTimeout(int millis) throws java.net.SocketException { stream.setTimeout(millis); }
    public int getSoTimeout() throws java.net.SocketException { return stream.timeout(); }
    public void setReceiveBufferSize(int bytes) throws java.net.SocketException {
        if (bytes <= 0) throw new IllegalArgumentException("invalid receive size");
        if (isClosed()) throw new java.net.SocketException("Socket is closed");
        throw new java.net.SocketException("The provider fixes the TCP receive buffer size");
    }
    public void setSendBufferSize(int bytes) throws java.net.SocketException {
        if (bytes <= 0) throw new IllegalArgumentException("negative send size");
        if (isClosed()) throw new java.net.SocketException("Socket is closed");
        throw new java.net.SocketException("The provider fixes the TCP send buffer size");
    }
    public boolean isClosed() { return stream.isClosed(); }
    public boolean isConnected() { return stream.isConnected(); }
    public boolean isBound() { return stream.isConnected(); }
    public int getPort() { return stream.port(); }
    public java.net.InetAddress getInetAddress() { return stream.remoteAddress(); }
    public SocketAddress getRemoteSocketAddress() {
        var address = getInetAddress();
        return address == null ? null : new InetSocketAddress(address, getPort());
    }
    public java.net.InetAddress getLocalAddress() {
        // The socket profile has no permission to reveal a host interface.
        try {
            return java.net.InetAddress.getByAddress(new byte[4]);
        } catch (UnknownHostException impossible) {
            throw new AssertionError(impossible);
        }
    }
    public boolean isInputShutdown() { return stream.isInputShutdown(); }
    public boolean isOutputShutdown() { return stream.isOutputShutdown(); }
    public void shutdownInput() throws IOException { stream.shutdown(false); }
    public void shutdownOutput() throws IOException { stream.shutdown(true); }
    @Override public void close() throws IOException { stream.close(); }
}
