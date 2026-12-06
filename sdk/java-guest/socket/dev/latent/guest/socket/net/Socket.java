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
    public Socket(String host, int port) throws IOException {
        stream.connect(host, port, 0);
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
        var peer = (Object) address instanceof TcpStream.Address retained ? retained.namedPeer() : null;
        stream.connect(address.getHostString(), address.getPort(), timeout, peer);
    }
    public InputStream getInputStream() throws IOException { return stream.input(); }
    public OutputStream getOutputStream() throws IOException { return stream.output(); }
    public void setSoTimeout(int millis) throws java.net.SocketException { stream.setTimeout(millis); }
    public int getSoTimeout() throws java.net.SocketException { return stream.timeout(); }
    public boolean isClosed() { return stream.isClosed(); }
    public boolean isConnected() { return stream.isConnected(); }
    public boolean isBound() { return stream.isConnected(); }
    public int getPort() { return stream.port(); }
    public boolean isInputShutdown() { return stream.isInputShutdown(); }
    public boolean isOutputShutdown() { return stream.isOutputShutdown(); }
    public void shutdownInput() throws IOException { stream.shutdown(false); }
    public void shutdownOutput() throws IOException { stream.shutdown(true); }
    @Override public void close() throws IOException { stream.close(); }
}
