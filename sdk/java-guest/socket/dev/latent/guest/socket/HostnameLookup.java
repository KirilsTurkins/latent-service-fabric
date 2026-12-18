package dev.latent.guest.socket;

/** The numeric-only profile cannot resolve a named two-stage endpoint. */
public final class HostnameLookup {
    private HostnameLookup() { }
    public static TcpStream.Peer resolve(String host, int port) {
        throw new UnsupportedOperationException("Java socket addresses require a canonical IPv4 literal");
    }
}
