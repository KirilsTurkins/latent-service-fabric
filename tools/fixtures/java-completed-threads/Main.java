import dev.latent.app.Capsule;

public final class Main {
    public static void main(String[] args) {
        var result = new Capsule().greet(args[0]);
        if (result.isError()) throw new AssertionError(result.error());
        System.out.println(result.value());
    }
}
