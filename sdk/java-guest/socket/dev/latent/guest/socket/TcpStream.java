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
    private static final int READ = 1, WRITE = 2;
    private LatentNetworkStreamsConnection connection;
    private Activation.Lease owner;
    private int timeoutMillis;
    private boolean connecting, connected, closed, eof, inputShutdown, outputShutdown;
    private int activeDirections;
    private int directionWaiters;
    private int remotePort;
    private java.net.InetAddress remoteAddress;
    private InputStream input;
    private OutputStream output;

    /** A named peer is resolved under the same activation and publication as its connect. */
    public interface Peer {
        int address();
        Result<LatentNetworkStreamsConnection, LatentNetworkStreamsStreamError> open(int port, int timeout);
    }

    /** Implemented by the selected InetSocketAddress substitution. */
    public interface Address {
        Peer namedPeer();
        String connectHost();
    }

    public TcpStream() { }

    public synchronized void checkConnectable() throws SocketException {
        open();
        if (connected) throw new SocketException("Already connected");
        if (connecting) throw new SocketException("Connection already in progress");
    }

    public void connect(String host, int port, int timeout) throws IOException {
        connect(host, port, timeout, null);
    }

    public void connect(String host, int port, int timeout, Peer namedPeer) throws IOException {
        connect(host, port, timeout, namedPeer, null);
    }

    public void connect(String host, int port, int timeout, Peer namedPeer, java.net.InetAddress address) throws IOException {
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        if (timeout < 0) throw new IllegalArgumentException("negative connect timeout");
        String destination = host == null ? "127.0.0.1" : host;
        // Never repeat resolution to answer a Socket metadata query. Only the
        // original endpoint can use a named peer to establish a connection.
        if (address == null && NumericIpv4.parse(destination) >= 0)
            address = java.net.InetAddress.getByName(destination);
        synchronized (this) {
            checkConnectable();
            connecting = true;
        }
        try {
            var reservation = Activation.owner(LatentRuntimeActivationOwnerKind.Native);
            var result = namedPeer != null ? namedPeer.open(port, timeout)
                : LatentNetworkStreams.connect(new LatentNetworkStreamsConnectRequest(destination, port,
                    LatentNetworkStreamsTransport.Tcp, timeout == 0 ? Option.none() : Option.some((long)timeout)));
            if (result.isError()) {
                reservation.close();
                throw error("connect", result.error(), 0);
            }
            var opened = result.value();
            synchronized (this) {
                if (!closed) {
                    owner = reservation;
                    connection = opened;
                    remotePort = port;
                    remoteAddress = address;
                    connected = true;
                    return;
                }
            }
            // A sibling closed the Java socket while the original connect was pending.
            try {
                value("close", LatentNetworkStreams.close(opened), 0);
                reservation.close();
            } catch (IOException uncertain) {
                Activation.fenceUncertainCompletion();
                throw uncertain;
            }
            throw new SocketException("Socket is closed");
        } catch (IOException failure) {
            synchronized (this) { closed = true; }
            throw failure;
        } catch (RuntimeException | Error uncertain) {
            synchronized (this) { closed = true; }
            Activation.fenceUncertainCompletion();
            throw uncertain;
        } finally {
            synchronized (this) { connecting = false; }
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

    private void requireConnected() throws SocketException {
        open();
        if (!connected) throw new SocketException("Socket is not connected");
    }

    private synchronized int enterIo(int direction) throws IOException {
        requireConnected();
        int timeout = direction == READ ? timeoutMillis : 0;
        if ((activeDirections & direction) == 0) {
            activeDirections |= direction;
            return timeout;
        }

        // SO_TIMEOUT includes time spent behind another reader of the same socket.
        // Object.wait releases the monitor and the runtime owns the wait and its timer.
        long budget = timeout * 1_000_000L;
        long start = timeout == 0 ? 0 : System.nanoTime();
        long remaining = budget;
        boolean interrupted = false;
        directionWaiters++;
        try {
            while ((activeDirections & direction) != 0) {
                try {
                    if (timeout == 0) wait();
                    else wait(remaining / 1_000_000L, (int)(remaining % 1_000_000L));
                } catch (InterruptedException signal) {
                    // Plain platform Socket streams preserve the caller's interrupt flag.
                    interrupted = true;
                }
                requireConnected();
                if (timeout != 0) {
                    remaining = budget - (System.nanoTime() - start);
                    if (remaining <= 0) throw new SocketTimeoutException("Read timed out");
                }
            }
            activeDirections |= direction;
            return (int)((remaining + 999_999L) / 1_000_000L);
        } finally {
            directionWaiters--;
            if (interrupted) Thread.currentThread().interrupt();
        }
    }

    private synchronized void enterShutdown(int directions) throws SocketException {
        requireConnected();
        if ((activeDirections & directions) != 0)
            throw new SocketException("Socket operation in progress in this direction");
        activeDirections |= directions;
    }

    private synchronized void leave(int directions) {
        activeDirections &= ~directions;
        if (directionWaiters != 0 || (closed && activeDirections == 0)) notifyAll();
    }

    private synchronized void checkWriteOpen(int sent) throws SocketException {
        if (closed) throw new SocketException("write: socket closed, confirmed bytes " + sent
            + ", possible effects " + (sent > 0));
    }

    public synchronized void setTimeout(int millis) throws SocketException {
        open();
        if (millis < 0) throw new IllegalArgumentException("negative timeout");
        timeoutMillis = millis;
    }
    public synchronized int timeout() throws SocketException { open(); return timeoutMillis; }
    public synchronized boolean isClosed() { return closed; }
    public synchronized boolean isConnected() { return connected; }
    public synchronized int port() { return remotePort; }
    public synchronized java.net.InetAddress remoteAddress() {
        if (connected && remoteAddress == null)
            throw new UnsupportedOperationException("The broker did not expose a numeric peer address");
        return remoteAddress;
    }
    public synchronized boolean isInputShutdown() { return inputShutdown; }
    public synchronized boolean isOutputShutdown() { return outputShutdown; }

    public synchronized InputStream input() throws IOException {
        requireConnected();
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
        requireConnected();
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
        if (length == 0) return 0;
        int timeout = enterIo(READ);
        try {
            if (eof || inputShutdown) return -1;
            int maximum = Math.min(length, WINDOW);
            var result = value("read", LatentNetworkStreams.read(connection, (long)maximum,
                timeout == 0 ? Option.none() : Option.some((long)timeout)), 0);
            if (!result.isSome()) {
                synchronized (this) {
                    open();
                    eof = true;
                }
                return -1;
            }
            try (var chunk = result.value()) {
                var payload = value("chunk", LatentNetworkStreams.chunkBytes(chunk), 0);
                if (payload.length < 1 || payload.length > maximum)
                    throw new IOException("Unexpected stream read count");
                System.arraycopy(payload, 0, bytes, offset, payload.length);
                return payload.length;
            }
        } finally { leave(READ); }
    }

    private void write(byte[] bytes, int offset, int length) throws IOException {
        Objects.checkFromIndexSize(offset, length, bytes.length);
        enterIo(WRITE);
        try {
            if (outputShutdown) throw new SocketException("Socket output is shut down");
            int sent = 0;
            while (sent < length) {
                checkWriteOpen(sent);
                int count = Math.min(length - sent, WINDOW);
                byte[] window = Arrays.copyOfRange(bytes, offset + sent, offset + sent + count);
                long accepted = value("write", LatentNetworkStreams.write(connection, window, Option.none()), sent);
                if (accepted < 0 || accepted > count) throw new IOException("Unexpected stream write count");
                sent += (int)accepted;
                if (accepted == 0) {
                    do {
                        checkWriteOpen(sent);
                    } while (!value("ready", LatentNetworkStreams.ready(connection,
                        LatentNetworkStreamsInterest.Writable, Option.none()), sent).writable());
                }
            }
        } finally { leave(WRITE); }
    }

    public void shutdown(boolean send) throws IOException {
        int direction = send ? WRITE : READ;
        enterShutdown(direction);
        try {
            if (send ? outputShutdown : inputShutdown) throw new SocketException("Socket already shut down");
            value("shutdown", LatentNetworkStreams.shutdown(connection, send ?
                LatentNetworkStreamsShutdownMode.Send : LatentNetworkStreamsShutdownMode.Receive), 0);
            if (send) outputShutdown = true; else inputShutdown = true;
        } finally { leave(direction); }
    }

    public void close() throws IOException {
        boolean pending;
        synchronized (this) {
            if (closed) return;
            closed = true;
            if (directionWaiters != 0) notifyAll();
            if (!connected) return;
            pending = activeDirections != 0;
        }
        boolean interrupted = false;
        IOException shutdownFailure = null;
        try {
            if (pending) {
                try {
                    // This call borrows the connection and wakes its original waiting I/O.
                    value("shutdown", LatentNetworkStreams.shutdown(connection, LatentNetworkStreamsShutdownMode.Both), 0);
                } catch (IOException failure) {
                    shutdownFailure = failure;
                }
                synchronized (this) {
                    while (activeDirections != 0) {
                        try {
                            wait();
                        } catch (InterruptedException failure) {
                            interrupted = true;
                        }
                    }
                }
            }
            // The consuming close runs only after every borrowed handle returned.
            value("close", LatentNetworkStreams.close(connection), 0);
            connection = null;
            owner.close();
            owner = null;
        } catch (IOException | RuntimeException | Error uncertain) {
            Activation.fenceUncertainCompletion();
            throw uncertain;
        } finally {
            if (interrupted) Thread.currentThread().interrupt();
        }
        if (shutdownFailure != null) throw shutdownFailure;
    }
}
