package dev.latent.guest.socket.net;

import dev.latent.guest.socket.TcpStream;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/** Ordinary blocking calls park the current admitted Java fiber. */
public class Socket implements Closeable {
    private final TcpStream stream;

    public Socket(String host, int port) throws IOException {
        stream = TcpStream.connect(host, port);
    }
    public InputStream getInputStream() throws IOException { return stream.input(); }
    public OutputStream getOutputStream() throws IOException { return stream.output(); }
    public void setSoTimeout(int millis) throws java.net.SocketException { stream.setTimeout(millis); }
    public int getSoTimeout() throws java.net.SocketException { return stream.timeout(); }
    public boolean isClosed() { return stream.isClosed(); }
    public boolean isConnected() { return true; }
    public boolean isInputShutdown() { return stream.isInputShutdown(); }
    public boolean isOutputShutdown() { return stream.isOutputShutdown(); }
    public void shutdownInput() throws IOException { stream.shutdown(false); }
    public void shutdownOutput() throws IOException { stream.shutdown(true); }
    @Override public void close() throws IOException { stream.close(); }
}
