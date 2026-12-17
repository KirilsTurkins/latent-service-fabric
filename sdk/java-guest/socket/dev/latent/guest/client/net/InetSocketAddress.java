package dev.latent.guest.client.net;

import dev.latent.guest.socket.HostnameLookup;
import dev.latent.guest.socket.NumericIpv4;
import dev.latent.guest.socket.TcpStream;
import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.Locale;

/** A resolved endpoint retains its address value and its original connect authority separately. */
public final class InetSocketAddress extends SocketAddress implements TcpStream.Address {
    private final String host;
    private final InetAddress address;
    private final int port;
    private final TcpStream.Peer peer;

    public InetSocketAddress(int port) { this((InetAddress) null, port); }
    public InetSocketAddress(String host, int port) { this(host, port, false); }

    public InetSocketAddress(InetAddress address, int port) {
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        this.port = port;
        this.address = address == null ? ipv4(null, 0) : address;
        host = address == null ? "0.0.0.0" : address.getHostName();
        peer = null;
    }

    private InetSocketAddress(String host, int port, boolean unresolved) {
        if (host == null) throw new IllegalArgumentException("hostname can't be null");
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        this.host = host;
        this.port = port;
        long numeric = unresolved ? -1 : NumericIpv4.parse(host);
        peer = !unresolved && numeric < 0 ? HostnameLookup.resolve(host, port) : null;
        if (numeric >= 0) address = ipv4(null, (int) numeric);
        else if (peer != null) address = ipv4(host, peer.address());
        else address = null;
    }

    private static InetAddress ipv4(String label, int value) {
        byte[] bytes = {(byte) (value >>> 24), (byte) (value >>> 16), (byte) (value >>> 8), (byte) value};
        try {
            return InetAddress.getByAddress(label, bytes);
        } catch (UnknownHostException impossible) {
            throw new AssertionError(impossible);
        }
    }

    @Override public TcpStream.Peer namedPeer() { return peer; }

    @Override public String connectHost() {
        // Only the original endpoint holds the grant. A supplied InetAddress has numeric authority.
        return peer != null || address == null ? host : address.getHostAddress();
    }

    public static InetSocketAddress createUnresolved(String host, int port) {
        return new InetSocketAddress(host, port, true);
    }

    public boolean isUnresolved() { return address == null; }
    public InetAddress getAddress() { return address; }
    public String getHostName() { return host; }
    public String getHostString() { return host; }
    public int getPort() { return port; }

    @Override public boolean equals(Object other) {
        if (!(other instanceof InetSocketAddress endpoint) || port != endpoint.port) return false;
        return address == null ? endpoint.address == null && host.equalsIgnoreCase(endpoint.host)
                : address.equals(endpoint.address);
    }

    @Override public int hashCode() {
        return (address == null ? host.toLowerCase(Locale.ROOT).hashCode() : address.hashCode()) + port;
    }

    @Override public String toString() {
        return (address == null ? host + "/<unresolved>" : address.toString()) + ":" + port;
    }
}
