package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String port) {
        try {
            return Result.ok(OutsideMail.submit(Integer.parseInt(port)));
        } catch (Exception failure) {
            return Result.err(failure.getClass().getName() + "/" + failure.getMessage());
        }
    }
}
