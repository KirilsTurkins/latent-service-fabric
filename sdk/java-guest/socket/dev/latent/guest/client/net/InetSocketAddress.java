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
        long numeric = unresolved ? -1 : numericAddress(host);
        peer = !unresolved && numeric < 0 ? HostnameLookup.resolve(host, port) : null;
        this.unresolved = numeric < 0 && peer == null;
        address = peer == null ? (int) numeric : peer.address();
    }

    @Override public TcpStream.Peer namedPeer() { return peer; }

    private static long numericAddress(String host) {
        if (host.length() >= 7 && host.length() <= 15) {
            int address = 0, octet = 0, digits = 0, parts = 0;
            for (int i = 0; i <= host.length(); i++) {
                char ch = i == host.length() ? '.' : host.charAt(i);
                if (ch == '.') {
                    if (digits == 0 || parts == 4) break;
                    address = (address << 8) | octet;
                    parts++;
                    if (i == host.length() && parts == 4) return address & 0xffffffffL;
                    octet = digits = 0;
                } else {
                    if (ch < '0' || ch > '9' || digits == 3 || (digits > 0 && octet == 0)) break;
                    octet = octet * 10 + ch - '0';
                    if (octet > 255) break;
                    digits++;
                }
            }
        }
        return -1;
    }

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
