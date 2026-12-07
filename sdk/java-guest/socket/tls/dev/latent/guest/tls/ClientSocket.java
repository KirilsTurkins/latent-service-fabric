package dev.latent.guest.tls;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketAddress;
import java.net.SocketException;
import java.util.ArrayList;
import javax.net.ssl.HandshakeCompletedEvent;
import javax.net.ssl.HandshakeCompletedListener;
import javax.net.ssl.SSLException;
import javax.net.ssl.SSLHandshakeException;
import javax.net.ssl.SSLSession;
import javax.net.ssl.SSLSocket;
import org.teavm.interop.Address;

final class ClientSocket extends SSLSocket {
    private final Socket transport;
    private final boolean autoClose;
    private final Object handshake = new Object(), driver = new Object(), receiver = new Object();
    private final Object engine = new Object(), reader = new Object(), writer = new Object();
    private final byte[] incoming = new byte[GuestTls.WINDOW], outgoing = new byte[GuestTls.WINDOW];
    private final int[] progress = new int[4];
    private final ArrayList<HandshakeCompletedListener> listeners = new ArrayList<>();
    private String peer;
    private String[] protocols = GuestTls.protocols(), suites = GuestTls.suites();
    private int handle, received, cursor, generation, active;
    private boolean eof, closed, createSessions = true, outputClosed;
    private ClientSession session;

    ClientSocket(Socket socket, String peer, boolean autoClose) {
        this.transport = socket;
        this.peer = peer;
        this.autoClose = autoClose;
    }

    @Override public void connect(SocketAddress endpoint, int timeout) throws IOException {
        if (!(endpoint instanceof InetSocketAddress address)) throw new IllegalArgumentException("Expected TCP address");
        transport.connect(endpoint, timeout);
        peer = address.getHostString();
    }
    @Override public void connect(SocketAddress endpoint) throws IOException { connect(endpoint, 0); }
    @Override public void bind(SocketAddress endpoint) throws IOException { transport.bind(endpoint); }
    @Override public int getPort() { return transport.getPort(); }
    @Override public boolean isBound() { return transport.isBound(); }
    @Override public boolean isConnected() { return transport.isConnected(); }
    @Override public boolean isClosed() { synchronized (engine) { return closed || transport.isClosed(); } }
    @Override public void setSoTimeout(int millis) throws SocketException { transport.setSoTimeout(millis); }
    @Override public int getSoTimeout() throws SocketException { return transport.getSoTimeout(); }

    @Override public void startHandshake() throws IOException {
        synchronized (handshake) {
            synchronized (engine) {
                checkOpen();
                if (session != null) return;
                if (!transport.isConnected()) throw new SocketException("Socket is not connected");
                if (!createSessions || protocols.length == 0 || suites.length == 0)
                    throw new SSLHandshakeException("No enabled TLS session configuration");
                if (peer == null || peer.isEmpty()) throw new SSLHandshakeException("Expected TLS peer identity");
                byte[] name = peer.getBytes(java.nio.charset.StandardCharsets.UTF_8);
                int versions = 0;
                for (String protocol : protocols) versions |= 1 << GuestTls.index(protocol, GuestTls.protocols());
                int[] ids = GuestTls.suiteCodes(suites);
                handle = GuestTls.open(Address.ofData(name), name.length, versions, Address.ofData(ids), ids.length).toInt();
                if (handle == 0) throw new SSLHandshakeException("TLS trust, configuration or guest entropy is unavailable");
                active++;
            }
            try {
                drive(GuestTls.HANDSHAKE, null, 0, 0);
                synchronized (engine) {
                    checkOpen();
                    session = new ClientSession(Address.fromInt(handle), peer, transport.getPort());
                }
            } catch (IOException | RuntimeException error) {
                abort();
                throw error;
            } finally { leave(); }
            if (!listeners.isEmpty()) {
                HandshakeCompletedEvent event = new HandshakeCompletedEvent(this, session);
                for (HandshakeCompletedListener listener : new ArrayList<>(listeners)) listener.handshakeCompleted(event);
            }
        }
    }

    private void checkOpen() throws SocketException {
        if (closed) throw new SocketException("TLS socket is closed");
    }

    private void refill(int observed) throws IOException {
        synchronized (receiver) {
            synchronized (engine) {
                checkOpen();
                if (generation != observed || cursor != received || eof) return;
            }
            int count = transport.getInputStream().read(incoming);
            synchronized (engine) {
                checkOpen();
                if (count < 0) eof = true;
                else if (count == 0) throw new SSLException("TCP reader returned zero bytes");
                cursor = 0;
                received = Math.max(0, count);
                ++generation;
            }
        }
    }

    private int drive(int operation, byte[] clear, int offset, int length) throws IOException {
        while (true) {
            int observed;
            synchronized (driver) {
                // Keep record writes ordered across fibers. A reader releases the
                // driver before parking on TCP so another fiber can send a request.
                while (true) {
                    int status, produced, count, reason;
                    synchronized (engine) {
                        checkOpen();
                        Address plain = clear == null ? Address.fromInt(0) : Address.ofData(clear).add(offset);
                        status = GuestTls.step(Address.fromInt(handle), operation,
                            Address.ofData(incoming).add(cursor), received - cursor, eof ? 1 : 0,
                            Address.ofData(outgoing), outgoing.length, plain, length, Address.ofData(progress));
                        cursor += progress[0];
                        produced = progress[1];
                        count = progress[2];
                        reason = progress[3];
                        observed = generation;
                    }
                    if (produced > 0) transport.getOutputStream().write(outgoing, 0, produced);
                    if (status == GuestTls.DONE) return count;
                    if (status == GuestTls.PEER_CLOSED && operation == GuestTls.READ) return -1;
                    if (status == GuestTls.NEED_OUTPUT) continue;
                    if (status != GuestTls.NEED_INPUT) {
                        if (operation == GuestTls.HANDSHAKE) throw new SSLHandshakeException("TLS handshake failed (" + reason + ")");
                        if (status == 4) throw new SSLException("TCP closed without a TLS close_notify");
                        throw new SSLException("TLS record operation failed (" + reason + ")");
                    }
                    if (operation == GuestTls.READ) break;
                    refill(observed);
                }
            }
            refill(observed);
        }
    }

    private void enter() throws SocketException { synchronized (engine) { checkOpen(); active++; } }
    private void leave() { synchronized (engine) { active--; } }
    private static void bounds(byte[] bytes, int off, int len) {
        if (off < 0 || len < 0 || off > bytes.length - len) throw new IndexOutOfBoundsException();
    }

    private final InputStream input = new InputStream() {
        @Override public int read() throws IOException {
            byte[] one = new byte[1];
            return read(one, 0, 1) == -1 ? -1 : one[0] & 255;
        }
        @Override public int read(byte[] b, int off, int len) throws IOException {
            bounds(b, off, len);
            if (len == 0) return 0;
            startHandshake();
            synchronized (reader) {
                enter();
                try { return drive(GuestTls.READ, b, off, Math.min(len, GuestTls.WINDOW)); }
                catch (java.net.SocketTimeoutException timeout) { throw timeout; }
                catch (IOException error) { abort(); throw error; }
                finally { leave(); }
            }
        }
        @Override public void close() throws IOException { ClientSocket.this.close(); }
    };

    private final OutputStream output = new OutputStream() {
        @Override public void write(int val) throws IOException { write(new byte[] {(byte)val}, 0, 1); }
        @Override public void write(byte[] b, int off, int len) throws IOException {
            bounds(b, off, len);
            if (len == 0) return;
            startHandshake();
            synchronized (writer) {
                enter();
                try {
                    while (len > 0) {
                        int n = Math.min(GuestTls.WINDOW, len);
                        int sent;
                        synchronized (driver) {
                            synchronized (engine) {
                                checkOpen();
                                if (outputClosed || GuestTls.queue(Address.fromInt(handle), Address.ofData(b).add(off), n) == 0)
                                    throw new SSLException("TLS output is closed or busy");
                            }
                            sent = drive(GuestTls.WRITE, null, 0, 0);
                        }
                        if (sent <= 0 || sent > n) throw new SSLException("Invalid TLS write progress");
                        off += sent;
                        len -= sent;
                    }
                } catch (IOException error) { abort(); throw error; }
                finally { leave(); }
            }
        }
        @Override public void close() throws IOException { ClientSocket.this.close(); }
    };

    @Override public InputStream getInputStream() throws IOException {
        synchronized (engine) { checkOpen(); }
        if (!isConnected()) throw new SocketException("Socket is not connected");
        return input;
    }
    @Override public OutputStream getOutputStream() throws IOException {
        synchronized (engine) { checkOpen(); }
        if (!isConnected()) throw new SocketException("Socket is not connected");
        return output;
    }

    private void release() {
        synchronized (engine) {
            closed = true;
            if (handle != 0) {
                GuestTls.free(Address.fromInt(handle));
                handle = 0;
            }
        }
    }
    private void abort() {
        release();
        if (autoClose) try { transport.close(); } catch (IOException ignored) { }
    }
    @Override public void close() throws IOException {
        boolean notify;
        synchronized (engine) {
            if (closed) return;
            notify = session != null && !outputClosed && active == 0;
        }
        try {
            if (notify) drive(GuestTls.CLOSE, null, 0, 0);
        } finally {
            release();
            if (autoClose) transport.close();
        }
    }
    @Override public void shutdownOutput() throws IOException {
        startHandshake();
        synchronized (writer) {
            drive(GuestTls.CLOSE, null, 0, 0);
            outputClosed = true;
            transport.shutdownOutput();
        }
    }
    @Override public void shutdownInput() throws IOException { transport.shutdownInput(); }
    @Override public boolean isOutputShutdown() { return outputClosed || transport.isOutputShutdown(); }
    @Override public boolean isInputShutdown() { return transport.isInputShutdown(); }
    @Override public SSLSession getSession() {
        try { startHandshake(); } catch (IOException failure) {
            if (session == null) return new ClientSession(peer, transport.getPort());
        }
        return session;
    }

    @Override public String[] getSupportedCipherSuites() { return GuestTls.suites(); }
    @Override public String[] getEnabledCipherSuites() { return suites.clone(); }
    @Override public String[] getSupportedProtocols() { return GuestTls.protocols(); }
    @Override public String[] getEnabledProtocols() { return protocols.clone(); }
    private String[] select(String[] names, String[] choices) {
        if (names == null) throw new IllegalArgumentException("TLS selection is null");
        if (handle != 0) throw new IllegalStateException("Handshake already started");
        ArrayList<String> selection = new ArrayList<>();
        for (String name : names) {
            GuestTls.index(name, choices);
            if (!selection.contains(name)) selection.add(name);
        }
        return selection.toArray(new String[0]);
    }
    @Override public void setEnabledCipherSuites(String[] names) { suites = select(names, GuestTls.suites()); }
    @Override public void setEnabledProtocols(String[] names) { protocols = select(names, GuestTls.protocols()); }
    @Override public boolean getUseClientMode() { return true; }
    @Override public void setUseClientMode(boolean enabled) {
        if (!enabled) throw new IllegalArgumentException("The selected TLS profile is client-only");
    }
    @Override public boolean getNeedClientAuth() { return false; }
    @Override public boolean getWantClientAuth() { return false; }
    @Override public void setNeedClientAuth(boolean value) {
        if (value) throw new UnsupportedOperationException("No client identity was configured");
    }
    @Override public void setWantClientAuth(boolean value) { setNeedClientAuth(value); }
    @Override public boolean getEnableSessionCreation() { return createSessions; }
    @Override public void setEnableSessionCreation(boolean enabled) { createSessions = enabled; }
    @Override public void addHandshakeCompletedListener(HandshakeCompletedListener listener) {
        if (listener == null) throw new IllegalArgumentException("null listener");
        synchronized (handshake) { listeners.add(listener); }
    }
    @Override public void removeHandshakeCompletedListener(HandshakeCompletedListener listener) {
        synchronized (handshake) {
            if (!listeners.remove(listener)) throw new IllegalArgumentException("Listener was not registered");
        }
    }
}
