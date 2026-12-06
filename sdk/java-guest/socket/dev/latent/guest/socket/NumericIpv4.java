package dev.latent.guest.socket;

/** Exact dotted-decimal addresses accepted by the outbound network profile. */
public final class NumericIpv4 {
    private NumericIpv4() {}

    public static long parse(String host) {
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

    public static String text(int value) {
        return (value >>> 24) + "." + ((value >>> 16) & 255) + "."
                + ((value >>> 8) & 255) + "." + (value & 255);
    }
}
