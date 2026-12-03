package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String name) {
        try {
            return Result.ok(OutsideLines.check(name));
        } catch (Exception error) {
            return Result.err("published reader failed " + error.getClass().getName());
        }
    }
}
