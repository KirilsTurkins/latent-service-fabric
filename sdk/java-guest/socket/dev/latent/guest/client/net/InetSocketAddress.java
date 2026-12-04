package dev.latent.guest.client.net;

import java.util.Locale;

/** Address values for two-stage TCP clients. Construction performs no network I/O. */
public final class InetSocketAddress extends SocketAddress {
    private final String host;
    private final int port;
    private final boolean unresolved;
    private final int address;

    public InetSocketAddress(String host, int port) { this(host, port, false); }

    private InetSocketAddress(String host, int port, boolean unresolved) {
        if (host == null) throw new IllegalArgumentException("hostname can't be null");
        if (port < 0 || port > 65535) throw new IllegalArgumentException("port out of range");
        this.host = host;
        this.port = port;
        this.unresolved = unresolved;
        address = unresolved ? 0 : numericAddress(host);
    }

    private static int numericAddress(String host) {
        if (host.length() >= 7 && host.length() <= 15) {
            int address = 0, octet = 0, digits = 0, parts = 0;
            for (int i = 0; i <= host.length(); i++) {
                char ch = i == host.length() ? '.' : host.charAt(i);
                if (ch == '.') {
                    if (digits == 0 || parts == 4) break;
                    address = (address << 8) | octet;
                    parts++;
                    if (i == host.length() && parts == 4) return address;
                    octet = digits = 0;
                } else {
                    if (ch < '0' || ch > '9' || digits == 3 || (digits > 0 && octet == 0)) break;
                    octet = octet * 10 + ch - '0';
                    if (octet > 255) break;
                    digits++;
                }
            }
        }
        throw new UnsupportedOperationException("Java socket addresses require a canonical IPv4 literal");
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
        return (unresolved ? host + "/<unresolved>" : "/" + host) + ":" + port;
    }
}
