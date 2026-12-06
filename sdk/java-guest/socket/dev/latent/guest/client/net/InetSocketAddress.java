package dev.latent.guest.client.net;

import dev.latent.guest.socket.HostnameLookup;
import dev.latent.guest.socket.TcpStream;
import java.util.Locale;

/** A resolved address retains its original name and the authority used by connect. */
public final class InetSocketAddress extends SocketAddress implements TcpStream.Address {
    private final String host;
    private final int port;
    private final boolean unresolved;
    private final int address;
    private final TcpStream.Peer peer;

    public InetSocketAddress(String host, int port) { this(host, port, false); }

    private InetSocketAddress(String host, int port, boolean unresolved) {
        if (host == null) throw new IllegalArgumentException("hostname can't be null");
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        this.host = host;
        this.port = port;
        long numeric = unresolved ? -1 : dev.latent.guest.socket.NumericIpv4.parse(host);
        peer = !unresolved && numeric < 0 ? HostnameLookup.resolve(host, port) : null;
        this.unresolved = numeric < 0 && peer == null;
        address = peer == null ? (int) numeric : peer.address();
    }

    @Override public TcpStream.Peer namedPeer() { return peer; }

    public static InetSocketAddress createUnresolved(String host, int port) {
        return new InetSocketAddress(host, port, true);
    }

    public boolean isUnresolved() { return unresolved; }
    public String getHostString() { return host; }
    public int getPort() { return port; }

    @Override public boolean equals(Object other) {
        return other instanceof InetSocketAddress endpoint && port == endpoint.port
            && unresolved == endpoint.unresolved
            && (unresolved ? host.equalsIgnoreCase(endpoint.host) : address == endpoint.address);
    }

    @Override public int hashCode() {
        return (unresolved ? host.toLowerCase(Locale.ROOT).hashCode() : address) + port;
    }

    @Override public String toString() {
        if (unresolved) return host + "/<unresolved>:" + port;
        if (peer == null) return "/" + host + ":" + port;
        return host + "/" + (address >>> 24) + "." + ((address >>> 16) & 255) + "."
            + ((address >>> 8) & 255) + "." + (address & 255) + ":" + port;
    }
}
