package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;
import java.io.IOException;
import java.io.InputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String name) {
        try {
            int slash = name.indexOf('/');
            String mode = slash < 0 ? "" : name.substring(0, slash);
            int port = Integer.parseInt(name.substring(slash + 1));
            if (mode.startsWith("factory-")) return Result.ok(DefaultSocketClient.exchange(mode, port));
            if (mode.equals("queued-reads")) return Result.ok(QueuedSocketReads.run(port));
            if (mode.equals("values")) return Result.ok(AddressValues.values());
            if (mode.equals("unopened")) return unopened(port);
            boolean delayed = mode.equals("timeout");
            boolean staged = mode.endsWith("-connect");
            if (mode.startsWith("address-")) {
                String host = mode.equals("address-alias") ? "alias.sdk.test" : "peer.sdk.test";
                int reply = mode.equals("address-scoped") ? HostnameClient.namedOnly(host, port)
                    : HostnameClient.staged(host, port, mode.equals("address-timed") ? 750 : 0,
                    mode.equals("address-unresolved"));
                return Result.ok(reply == -1 ? "unresolved endpoint" : "socket reply " + reply);
            }
            if (mode.startsWith("named") || mode.equals("numeric-alias")) {
                String host = mode.equals("numeric-alias") ? "127.0.0.1" :
                    mode.equals("named-alias") ? "alias.sdk.test" : "peer.sdk.test";
                return Result.ok("socket reply " + HostnameClient.exchange(host, port));
            }
            Socket socket = staged ? new Socket() : new Socket("127.0.0.1", port);
            try (socket) {
                socket.setSoTimeout(1000);
                if (staged) {
                    if (socket.isConnected() || socket.isBound() || socket.isClosed() || socket.getPort() != 0)
                        return Result.err("new socket state");
                    var endpoint = new InetSocketAddress("127.0.0.1", port);
                    try {
                        if (mode.equals("untimed-connect")) socket.connect(endpoint);
                        else socket.connect(endpoint, 750);
                    } catch (IOException failure) {
                        if (!socket.isClosed() || socket.isConnected() || socket.isBound() || socket.getPort() != 0)
                            return Result.err("failed connect retained a bound or usable socket");
                        throw failure;
                    }
                    if (!socket.isBound() || socket.getPort() != port) return Result.err("connected endpoint");
                    try {
                        socket.connect(endpoint);
                        return Result.err("connected twice");
                    } catch (SocketException expected) {
                        if (socket.isClosed()) return Result.err("duplicate connect closed the original socket");
                    }
                }
                if (!socket.isConnected() || socket.isClosed() || socket.getSoTimeout() != 1000)
                    return Result.err("unexpected socket state");
                var output = socket.getOutputStream();
                if (mode.equals("duplex")) return duplex(socket);
                if (delayed) {
                    socket.setSoTimeout(100);
                    output.write(44);
                    try {
                        socket.getInputStream().read();
                        return Result.err("read completed before its requested timeout");
                    } catch (SocketTimeoutException expected) {
                        if (expected.bytesTransferred != 0 || !expected.getMessage().contains("possible effects true"))
                            return Result.err("unexpected timeout prefix or effect certainty: " + expected.getMessage());
                        return Result.ok("read timed out with zero bytes");
                    }
                }
                output.write(new byte[]{1, 42, 2}, 1, 1);
                socket.shutdownOutput();
                var input = socket.getInputStream();
                byte[] bytes = {71, 0, 72};
                if (!socket.isOutputShutdown() || input.read(bytes, 1, 1) != 1 ||
                        bytes[0] != 71 || bytes[1] != 43 || bytes[2] != 72 || input.read() != -1)
                    return Result.err("unexpected TCP reply");
            }
            return socket.isClosed() && socket.isConnected() && socket.isBound() && socket.getPort() == port
                ? Result.ok("socket reply 43") : Result.err("lost connected socket state after close");
        } catch (SocketException error) {
            return Result.err("socket " + error.getMessage());
        } catch (IOException error) {
            return Result.err("I/O " + error.getMessage());
        }
    }

    private static final class Reader implements Runnable {
        final InputStream input;
        boolean started;
        int value;
        IOException failure;

        Reader(InputStream input) { this.input = input; }

        @Override public void run() {
            synchronized (this) {
                started = true;
                notifyAll();
            }
            try { value = input.read(); }
            catch (IOException error) { failure = error; }
        }
    }

    private static Result<String, String> duplex(Socket socket) throws IOException {
        var output = socket.getOutputStream();
        output.write(45);
        var reader = new Reader(socket.getInputStream());
        Thread thread = new Thread(reader);
        thread.start();
        try {
            synchronized (reader) {
                while (!reader.started) reader.wait();
            }
            // The peer cannot reply until it sees 46. Ask for collection
            // before releasing it, while the reader can be suspended in WIT.
            System.gc();
            output.write(46);
            thread.join();
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IOException("Interrupted during socket exchange", interrupted);
        }
        if (reader.failure != null) throw reader.failure;
        return reader.value == 47 ? Result.ok("concurrent read 47 and sibling write 46") : Result.err("duplex reply");
    }

    private static Result<String, String> unopened(int port) throws IOException {
        try (Socket socket = new Socket()) {
            socket.setSoTimeout(61);
            if (socket.getSoTimeout() != 61) return Result.err("preconnect read timeout");
            try { socket.getInputStream(); return Result.err("unconnected input"); }
            catch (SocketException expected) { }
            try { socket.getOutputStream(); return Result.err("unconnected output"); }
            catch (SocketException expected) { }
            try { socket.connect(null); return Result.err("null address"); }
            catch (IllegalArgumentException expected) { }
            var numeric = new InetSocketAddress("127.0.0.1", port);
            try { socket.connect(numeric, -1); return Result.err("negative timeout"); }
            catch (IllegalArgumentException expected) { }
            if (socket.isClosed() || socket.isConnected() || socket.isBound() || socket.getPort() != 0)
                return Result.err("argument failure changed socket state");
            var unresolved = InetSocketAddress.createUnresolved("qualification.invalid", port);
            if (!unresolved.isUnresolved() || unresolved.getPort() != port) return Result.err("unresolved address");
            try { socket.connect(unresolved); return Result.err("unresolved address connected"); }
            catch (UnknownHostException expected) { }
            if (!socket.isClosed() || socket.isConnected()) return Result.err("unresolved connect stayed open");
        }
        try (Socket socket = new Socket()) {
            socket.close();
            try { socket.connect(new InetSocketAddress("127.0.0.1", port)); return Result.err("closed connect"); }
            catch (SocketException expected) { }
        }
        return Result.ok("unopened socket states");
    }
}
