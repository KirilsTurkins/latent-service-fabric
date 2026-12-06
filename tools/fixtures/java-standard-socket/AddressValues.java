package dev.latent.app;

import java.net.InetAddress;
import java.net.UnknownHostException;

public final class AddressValues {
    private AddressValues() {}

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
