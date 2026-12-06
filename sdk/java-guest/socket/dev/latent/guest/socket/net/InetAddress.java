package dev.latent.guest.socket.net;

import dev.latent.guest.socket.NumericIpv4;
import java.net.UnknownHostException;

/** Numeric IPv4 value. The guest has no ambient machine name or reverse DNS. */
public final class InetAddress {
    private final int value;
    private final String label;

    private InetAddress(int value, String label) {
        this.value = value;
        this.label = label;
    }

    public static InetAddress getLocalHost() throws UnknownHostException {
        throw new UnknownHostException("Guest host identity is unavailable");
    }

    public static InetAddress getLoopbackAddress() {
        return new InetAddress(0x7f000001, "localhost");
    }

    public static InetAddress getByName(String name) throws UnknownHostException {
        if (name == null || name.isEmpty()) return getLoopbackAddress();
        long value = NumericIpv4.parse(name);
        if (value < 0) throw new UnknownHostException(name);
        return new InetAddress((int) value, null);
    }

    public static InetAddress getByAddress(String label, byte[] bytes) throws UnknownHostException {
        if (bytes == null || bytes.length != 4) throw new UnknownHostException("IPv4 address requires four bytes");
        int value = ((bytes[0] & 255) << 24) | ((bytes[1] & 255) << 16)
                | ((bytes[2] & 255) << 8) | (bytes[3] & 255);
        return new InetAddress(value, label);
    }

    public static InetAddress getByAddress(byte[] bytes) throws UnknownHostException {
        return getByAddress(null, bytes);
    }

    public byte[] getAddress() {
        return new byte[] {(byte)(value >>> 24), (byte)(value >>> 16), (byte)(value >>> 8), (byte)value};
    }
    public String getHostAddress() { return NumericIpv4.text(value); }
    public String getHostName() { return label == null ? getHostAddress() : label; }
    public String getCanonicalHostName() { return getHostAddress(); }
    public boolean isAnyLocalAddress() { return value == 0; }
    public boolean isLoopbackAddress() { return (value >>> 24) == 127; }
    @Override public int hashCode() { return value; }
    @Override public boolean equals(Object other) { return other instanceof InetAddress addr && addr.value == value; }
    @Override public String toString() { return (label == null ? "" : label) + "/" + getHostAddress(); }
}
