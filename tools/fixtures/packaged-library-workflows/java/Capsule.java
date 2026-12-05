package dev.latent.app;
import dev.latent.generated.Bindings;
import dev.latent.guest.Result;
import com.eclipsesource.json.Json;
import com.eclipsesource.json.ParseException;
public final class Capsule implements Bindings.Exports {
    public Result<String,String> greet(String name) {
        try {
            var value = Json.parse(name);
            if (value.isArray() && value.asArray().size() == 1 && value.asArray().get(0).isString())
                return Result.ok(value.asArray().get(0).asString());
        } catch (ParseException malformed) { }
        return Result.err("Provide one JSON string.");
    }
}
