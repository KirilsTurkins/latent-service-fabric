package dev.latent.app;

import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.UnknownHostException;

public final class AddressValues {
    private AddressValues() {}

    private static void scopes(String host, boolean linkLocal, boolean siteLocal, String multicast)
            throws UnknownHostException {
        InetAddress value = InetAddress.getAllByName(host)[0];
        if (!value.getHostAddress().equals(host) || value.isLinkLocalAddress() != linkLocal
                || value.isSiteLocalAddress() != siteLocal || value.isMulticastAddress() == multicast.equals("none")
                || value.isMCNodeLocal() || value.isMCLinkLocal() != multicast.equals("link")
                || value.isMCSiteLocal() != multicast.equals("site") || value.isMCOrgLocal() != multicast.equals("org")
                || value.isMCGlobal() != multicast.equals("global")) throw new IllegalStateException(host);
    }

    @SuppressWarnings("removal")
    public static String values() throws UnknownHostException {
        byte[] bytes = {127, 0, 0, 1};
        InetAddress named = InetAddress.getByAddress("explicit.example", bytes);
        bytes[3] = 2;
        named.getAddress()[3] = 3;
        if (!named.equals(InetAddress.getByName("127.0.0.1")) || !named.isLoopbackAddress()
                || !"explicit.example".equals(named.getHostName()) || !"127.0.0.1".equals(named.getHostAddress())
                || !InetAddress.getByAddress(new byte[4]).isAnyLocalAddress()) {
            throw new IllegalStateException("address identity");
        }
        var endpoint = new InetSocketAddress(named, 25);
        var wildcard = new InetSocketAddress(0);
        var unresolved = InetSocketAddress.createUnresolved("label.example", 25);
        if (endpoint.getAddress() != named || !endpoint.getHostName().equals("explicit.example")
                || !wildcard.getAddress().isAnyLocalAddress() || wildcard.getPort() != 0
                || unresolved.getAddress() != null || !unresolved.getHostName().equals("label.example"))
            throw new IllegalStateException("endpoint values");
        var first = InetAddress.getAllByName("127.0.0.1");
        if (first.length != 1 || !first[0].equals(named)) throw new IllegalStateException("numeric lookup");
        first[0] = null;
        if (!InetAddress.getAllByName("127.0.0.1")[0].equals(named)
                || !InetAddress.getAllByName("")[0].isLoopbackAddress())
            throw new IllegalStateException("address array ownership");

        scopes("10.255.255.254", false, true, "none");
        scopes("172.15.255.255", false, false, "none");
        scopes("172.16.0.1", false, true, "none");
        scopes("172.31.255.255", false, true, "none");
        scopes("172.32.0.0", false, false, "none");
        scopes("192.168.0.1", false, true, "none");
        scopes("169.254.255.255", true, false, "none");
        scopes("169.255.0.0", false, false, "none");
        scopes("224.0.0.255", false, false, "link");
        scopes("224.0.1.0", false, false, "global");
        scopes("238.255.255.255", false, false, "global");
        scopes("239.0.0.0", false, false, "reserved");
        scopes("239.192.0.0", false, false, "org");
        scopes("239.195.255.255", false, false, "org");
        scopes("239.196.0.0", false, false, "reserved");
        scopes("239.255.0.1", false, false, "site");
        scopes("240.0.0.0", false, false, "none");
        try {
            InetAddress.getByAddress(new byte[3]);
            throw new IllegalStateException("invalid address length");
        } catch (UnknownHostException expected) {}
        try {
            new SecurityManager().checkSetFactory();
            throw new IllegalStateException("factory permission");
        } catch (SecurityException expected) {}
        return "numeric addresses and factory permission";
    }

    public static void main(String[] args) throws Exception {
        System.out.println(values());
    }
}
