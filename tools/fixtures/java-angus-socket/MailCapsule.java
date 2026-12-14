package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String port) {
        try {
            return Result.ok(OutsideMail.submit(Integer.parseInt(port)));
        } catch (Exception failure) {
            // Angus wraps a failed default Socket.connect in a MessagingException.
            Throwable cause = failure;
            for (int i = 0; i < 8 && cause != null; i++, cause = cause.getCause()) {
                if (cause instanceof java.net.SocketException && cause.getMessage() != null
                        && cause.getMessage().contains("Denied")) {
                    return Result.err("permission-denied");
                }
            }
            return Result.err(failure.getClass().getName() + "/" + failure.getMessage());
        }
    }
}
