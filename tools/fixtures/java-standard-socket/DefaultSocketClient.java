package dev.latent.app;

import java.io.EOFException;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketException;
import javax.net.ServerSocketFactory;
import javax.net.SocketFactory;

/** The same ordinary client runs on the stock JDK and in the signed component. */
public final class DefaultSocketClient {
    private DefaultSocketClient() { }

    public static String exchange(String mode, int port) throws IOException {
        SocketFactory factory = SocketFactory.getDefault();
        if (factory != SocketFactory.getDefault() || ServerSocketFactory.getDefault() != ServerSocketFactory.getDefault())
            throw new IllegalStateException("default factory identity");
        InetAddress address = InetAddress.getByAddress("peer.sdk.test", new byte[] {127, 0, 0, 1});
        if (mode.equals("factory-options")) return socketOptions(factory);
        if (mode.equals("factory-listener")) {
            try (java.io.Closeable listener = ServerSocketFactory.getDefault().createServerSocket(0)) {
                throw new IOException("unexpected listening socket");
            }
        }
        Socket socket = switch (mode) {
            case "factory-staged" -> factory.createSocket();
            case "factory-address", "factory-denied" -> factory.createSocket(address, port);
            case "factory-host" -> factory.createSocket("127.0.0.1", port, null, 0);
            case "factory-host-only" -> factory.createSocket("127.0.0.1", port);
            case "factory-wildcard" -> factory.createSocket(address, port, InetAddress.getByAddress(new byte[4]), 0);
            case "factory-local-address" -> factory.createSocket(address, port, address, 0);
            default -> throw new IllegalArgumentException("unknown factory case");
        };
        try (socket) {
            if (mode.equals("factory-staged")) {
                if (socket.isConnected() || socket.isBound()) throw new IllegalStateException("premature connection");
                if (socket.getInetAddress() != null || socket.getRemoteSocketAddress() != null)
                    throw new IllegalStateException("premature peer");
                var endpoint = new InetSocketAddress(address, port);
                if (endpoint.getAddress() != address || !endpoint.getHostName().equals("peer.sdk.test")
                        || !endpoint.getHostString().equals("peer.sdk.test")) throw new IllegalStateException("lost address");
                socket.connect(endpoint, 750);
            }
            if (!socket.getInetAddress().equals(address)
                    || !(socket.getRemoteSocketAddress() instanceof InetSocketAddress peer)
                    || peer.getPort() != port || !peer.getAddress().equals(address))
                throw new IllegalStateException("wrong peer");
            socket.getOutputStream().write(42);
            socket.shutdownOutput();
            var input = socket.getInputStream();
            if (input.read() != 43 || input.read() != -1) throw new EOFException("incomplete factory exchange");
            return "socket reply 43";
        }
    }

    private static String socketOptions(SocketFactory factory) throws IOException {
        try (Socket socket = factory.createSocket()) {
            try { socket.setReceiveBufferSize(0); return "accepted empty receive buffer"; }
            catch (IllegalArgumentException expected) { }
            try { socket.setSendBufferSize(0); return "accepted empty send buffer"; }
            catch (IllegalArgumentException expected) { }
            try { socket.setReceiveBufferSize(4096); return "accepted explicit receive size"; }
            catch (SocketException expected) { }
            try { socket.setSendBufferSize(4096); return "accepted explicit send size"; }
            catch (SocketException expected) { }
            try { socket.bind(null); return "accepted explicit bind"; }
            catch (SocketException expected) { }
            if (socket.isClosed() || socket.isBound() || socket.isConnected())
                throw new IOException("option refusal changed the socket state");
            return "provider owns local endpoint and buffers";
        }
    }

    public static void main(String[] args) throws IOException {
        System.out.println(exchange(args[0], Integer.parseInt(args[1])));
    }
}
