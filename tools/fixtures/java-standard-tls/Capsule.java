package dev.latent.app;

import dev.latent.generated.Bindings;
import dev.latent.guest.Result;
import example.tls.ClientExchange;
import java.io.IOException;

public final class Capsule implements Bindings.Exports {
    public Result<String, String> greet(String argument) {
        int first = argument.indexOf('|');
        int second = argument.indexOf('|', first + 1);
        int third = argument.indexOf('|', second + 1);
        if (first < 1 || second <= first || third <= second) return Result.err("Expected mode, destination, peer and port");
        try {
            return Result.ok(ClientExchange.run(argument.substring(0, first), argument.substring(first + 1, second),
                argument.substring(second + 1, third), Integer.parseInt(argument.substring(third + 1))));
        } catch (IOException error) {
            return Result.err(error.getClass().getName() + ": " + error.getMessage());
        }
    }
}
