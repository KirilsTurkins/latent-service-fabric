package dev.latent.app;
import dev.latent.generated.Bindings;
import dev.latent.guest.Result;
import java.io.IOException;
public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String name) {
        int slash = name.indexOf('/');
        try {
            return Result.ok(FutureDeadlines.run(name.substring(0, slash), Integer.parseInt(name.substring(slash + 1))));
        } catch (IOException error) {
            return Result.err(error.toString());
        }
    }
}
