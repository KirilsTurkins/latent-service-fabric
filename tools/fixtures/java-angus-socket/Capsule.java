package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String name) {
        try {
            int split = name.indexOf('/');
            String mode = name.substring("mail-".length(), split);
            int port = Integer.parseInt(name.substring(split + 1));
            return Result.ok(PublishedMailSocket.run(mode, "127.0.0.1", port));
        } catch (Exception failure) {
            return Result.err(failure.getClass().getName() + "/" + failure.getMessage());
        }
    }
}
