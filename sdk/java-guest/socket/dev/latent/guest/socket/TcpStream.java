package dev.latent.guest.socket;

import dev.latent.generated.Bindings.LatentNetworkStreams;
import dev.latent.generated.Bindings.LatentNetworkStreamsConnection;
import dev.latent.generated.Bindings.LatentNetworkStreamsConnectRequest;
import dev.latent.generated.Bindings.LatentNetworkStreamsInterest;
import dev.latent.generated.Bindings.LatentNetworkStreamsShutdownMode;
import dev.latent.generated.Bindings.LatentNetworkStreamsStreamError;
import dev.latent.generated.Bindings.LatentNetworkStreamsTransport;
import dev.latent.generated.Bindings.LatentRuntimeActivationOwnerKind;
import dev.latent.guest.Option;
import dev.latent.guest.Result;
import dev.latent.guest.runtime.Activation;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.util.Arrays;
import java.util.Objects;

/** One Java close obligation. The provider owns its physical socket independently. */
public final class TcpStream {
    private static final int WINDOW = 16384;
    private LatentNetworkStreamsConnection connection;
    private Activation.Lease owner;
    private int timeoutMillis;
    private boolean closed, active, eof, inputShutdown, outputShutdown;
    private InputStream input;
    private OutputStream output;

    private TcpStream() { }

    public static TcpStream connect(String host, int port) throws IOException {
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        String destination = host == null ? "127.0.0.1" : host;
        var request = new LatentNetworkStreamsConnectRequest(destination, port,
            LatentNetworkStreamsTransport.Tcp, Option.none());
        var stream = new TcpStream();
        stream.owner = Activation.owner(LatentRuntimeActivationOwnerKind.Native);
        try {
            var result = LatentNetworkStreams.connect(request);
            if (result.isError()) {
                stream.owner.close();
                throw error("connect", result.error(), 0);
            }
            stream.connection = result.value();
            return stream;
        } catch (RuntimeException | Error uncertain) {
            Activation.fenceUncertainCompletion();
            throw uncertain;
        }
    }

    private static IOException error(String operation, LatentNetworkStreamsStreamError error, int prefix) {
        long accepted = prefix + error.acceptedPrefixBytes();
        String message = operation + ": " + error.code() + ", confirmed bytes " + accepted
            + ", possible effects " + (accepted > 0 || error.mayHaveApplied());
        if (error.code() == dev.latent.generated.Bindings.LatentNetworkStreamsErrorCode.Timeout) {
            var timeout = new SocketTimeoutException(message);
            timeout.bytesTransferred = (int)Math.min(accepted, Integer.MAX_VALUE);
            return timeout;
        }
        return new SocketException(message);
    }

    private static <T> T value(String operation, Result<T, LatentNetworkStreamsStreamError> result,
                                int prefix) throws IOException {
        if (result.isError()) throw error(operation, result.error(), prefix);
        return result.value();
    }

    private void open() throws SocketException {
        if (closed) throw new SocketException("Socket is closed");
    }

    private synchronized void enter() throws SocketException {
        open();
        if (active) throw new SocketException("Concurrent use of the same Java socket is unsupported");
        active = true;
    }
    private synchronized void leave() { active = false; }

    public synchronized void setTimeout(int millis) throws SocketException {
        open();
        if (millis < 0) throw new IllegalArgumentException("negative timeout");
        timeoutMillis = millis;
    }
    public synchronized int timeout() throws SocketException { open(); return timeoutMillis; }
    public synchronized boolean isClosed() { return closed; }
    public synchronized boolean isInputShutdown() { return inputShutdown; }
    public synchronized boolean isOutputShutdown() { return outputShutdown; }

    public synchronized InputStream input() throws IOException {
        open();
        if (inputShutdown) throw new SocketException("Socket input is shut down");
        if (input == null) input = new InputStream() {
            @Override public int read() throws IOException {
                byte[] byteValue = new byte[1];
                return read(byteValue, 0, 1) < 0 ? -1 : byteValue[0] & 255;
            }
            @Override public int read(byte[] bytes, int offset, int length) throws IOException {
                return TcpStream.this.read(bytes, offset, length);
            }
            @Override public void close() throws IOException { TcpStream.this.close(); }
        };
        return input;
    }

    public synchronized OutputStream output() throws IOException {
        open();
        if (outputShutdown) throw new SocketException("Socket output is shut down");
        if (output == null) output = new OutputStream() {
            @Override public void write(int byteValue) throws IOException {
                write(new byte[]{(byte)byteValue}, 0, 1);
            }
            @Override public void write(byte[] bytes, int offset, int length) throws IOException {
                TcpStream.this.write(bytes, offset, length);
            }
            @Override public void close() throws IOException { TcpStream.this.close(); }
        };
        return output;
    }

    private int read(byte[] bytes, int offset, int length) throws IOException {
        Objects.checkFromIndexSize(offset, length, bytes.length);
        enter();
        try {
            if (length == 0) return 0;
            if (eof || inputShutdown) return -1;
            int maximum = Math.min(length, WINDOW);
            int timeout = timeoutMillis;
            var result = value("read", LatentNetworkStreams.read(connection, (long)maximum,
                timeout == 0 ? Option.none() : Option.some((long)timeout)), 0);
            if (!result.isSome()) { eof = true; return -1; }
            try (var chunk = result.value()) {
                var payload = value("chunk", LatentNetworkStreams.chunkBytes(chunk), 0);
                if (payload.length < 1 || payload.length > maximum)
                    throw new IOException("Unexpected stream read count");
                System.arraycopy(payload, 0, bytes, offset, payload.length);
                return payload.length;
            }
        } finally { leave(); }
    }

    private void write(byte[] bytes, int offset, int length) throws IOException {
        Objects.checkFromIndexSize(offset, length, bytes.length);
        enter();
        try {
            if (outputShutdown) throw new SocketException("Socket output is shut down");
            int sent = 0;
            while (sent < length) {
                int count = Math.min(length - sent, WINDOW);
                byte[] window = Arrays.copyOfRange(bytes, offset + sent, offset + sent + count);
                long accepted = value("write", LatentNetworkStreams.write(connection, window, Option.none()), sent);
                if (accepted < 0 || accepted > count) throw new IOException("Unexpected stream write count");
                sent += (int)accepted;
                if (accepted == 0) {
                    while (!value("ready", LatentNetworkStreams.ready(connection,
                            LatentNetworkStreamsInterest.Writable, Option.none()), sent).writable()) {
                        // Each wait parks just this fiber under the original operation authority.
                    }
                }
            }
        } finally { leave(); }
    }

    public void shutdown(boolean send) throws IOException {
        enter();
        try {
            if (send ? outputShutdown : inputShutdown) throw new SocketException("Socket already shut down");
            value("shutdown", LatentNetworkStreams.shutdown(connection, send ?
                LatentNetworkStreamsShutdownMode.Send : LatentNetworkStreamsShutdownMode.Receive), 0);
            if (send) outputShutdown = true; else inputShutdown = true;
        } finally { leave(); }
    }

    public void close() throws IOException {
        synchronized (this) {
            if (closed) return;
            enter();
            closed = true;
        }
        try {
            value("close", LatentNetworkStreams.close(connection), 0);
            connection = null;
            owner.close();
            owner = null;
        } catch (IOException | RuntimeException | Error uncertain) {
            Activation.fenceUncertainCompletion();
            throw uncertain;
        } finally { leave(); }
    }
}
