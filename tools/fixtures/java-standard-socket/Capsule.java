package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;
import java.io.IOException;
import java.net.Socket;
import java.net.SocketException;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String name) {
        try {
            Socket socket = new Socket("127.0.0.1", Integer.parseInt(name));
            try (socket) {
                socket.setSoTimeout(1000);
                if (!socket.isConnected() || socket.isClosed() || socket.getSoTimeout() != 1000)
                    return Result.err("unexpected socket state");
                var output = socket.getOutputStream();
                output.write(new byte[]{1, 42, 2}, 1, 1);
                socket.shutdownOutput();
                var input = socket.getInputStream();
                byte[] bytes = {71, 0, 72};
                if (!socket.isOutputShutdown() || input.read(bytes, 1, 1) != 1 ||
                        bytes[0] != 71 || bytes[1] != 43 || bytes[2] != 72 || input.read() != -1)
                    return Result.err("unexpected TCP reply");
            }
            return socket.isClosed() ? Result.ok("socket reply 43") : Result.err("socket still open");
        } catch (SocketException error) {
            return Result.err("socket " + error.getMessage());
        } catch (IOException error) {
            return Result.err("I/O " + error.getMessage());
        }
    }
}
