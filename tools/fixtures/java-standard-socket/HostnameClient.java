package dev.latent.app;

import java.io.EOFException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.UnknownHostException;

public final class HostnameClient {
    public static int exchange(String host, int port) throws IOException {
        try (Socket socket = new Socket(host, port)) {
            return exchange(socket);
        }
    }

    public static int staged(String host, int port, int timeout, boolean unresolved) throws IOException {
        var address = unresolved ? InetSocketAddress.createUnresolved(host, port) : new InetSocketAddress(host, port);
        return connect(address, host, port, timeout);
    }

    /** Exercise both equal address values in one activation using the specified hostname grant. */
    public static int namedOnly(String host, int port) throws IOException {
        var named = new InetSocketAddress(host, port);
        var numeric = new InetSocketAddress("127.0.0.1", port);
        if (!named.equals(numeric)) throw new IOException("unexpected resolved address");
        var copy = new InetSocketAddress(named.getAddress(), port);
        if (!copy.equals(numeric) || !host.equals(copy.getHostString())) throw new IOException("copied endpoint value");
        try (Socket other = new Socket()) {
            try {
                other.connect(copy);
                throw new IOException("numeric address gained hostname authority");
            } catch (java.net.SocketException denied) {
                if (!denied.getMessage().contains("Denied")) throw denied;
            }
        }
        return connect(named, host, port, 0);
    }

    private static int connect(InetSocketAddress address, String host, int port, int timeout) throws IOException {
        try (Socket socket = new Socket()) {
            if (address.isUnresolved()) {
                if (address.getAddress() != null || !host.equals(address.getHostName()))
                    throw new IOException("lost unresolved hostname");
                try { socket.connect(address, timeout); }
                catch (UnknownHostException expected) { return -1; }
                throw new IOException("connected an unresolved address");
            }
            var numeric = new InetSocketAddress("127.0.0.1", port);
            var value = address.getAddress();
            if (value == null || value != address.getAddress() || !host.equals(value.getHostName())
                    || !host.equals(address.getHostName()) || !value.equals(numeric.getAddress()))
                throw new IOException("lost resolved address value");
            if (!address.equals(numeric) || address.hashCode() != numeric.hashCode()
                    || !host.equals(address.getHostString()) || address.getPort() != port
                    || !address.toString().equals(host + "/127.0.0.1:" + port))
                throw new IOException("lost hostname or resolved address identity");
            socket.connect(address, timeout);
            return exchange(socket);
        }
    }

    private static int exchange(Socket socket) throws IOException {
        socket.setSoTimeout(1000);
        socket.getOutputStream().write(42);
        socket.shutdownOutput();
        var response = socket.getInputStream();
        int value = response.read();
        if (value < 0 || response.read() != -1) throw new EOFException("expected one reply byte");
        return value;
    }

    public static void main(String[] args) throws IOException {
        String host = args[0];
        int port = Integer.parseInt(args[1]);
        System.out.println(args.length == 2 ? exchange(host, port)
            : staged(host, port, Integer.parseInt(args[2]), args.length == 4));
    }
}
