package dev.latent.app;

import java.io.InputStream;
import java.net.URL;
import java.util.Enumeration;
import java.util.NoSuchElementException;

final class OutsideProviders {
    private OutsideProviders() {}

    static String check(String mode) throws Exception {
        ClassLoader loader = OutsideProviders.class.getClassLoader();
        if (mode.equals("resource-null")) {
            try {
                loader.getResources(null);
                throw new AssertionError("null lookup returned");
            } catch (NullPointerException expected) {
                return "null-pointer";
            }
        }
        String name = switch (mode) {
            case "resource-providers" -> "META-INF/javamail.providers";
            case "resource-service" -> "META-INF/services/jakarta.mail.Provider";
            case "resource-stream" -> "META-INF/services/jakarta.mail.util.StreamProvider";
            case "resource-missing" -> "META-INF/services/outside.missing.Provider";
            default -> throw new IllegalArgumentException(mode);
        };
        Enumeration<URL> instance = loader.getResources(name);
        Enumeration<URL> system = ClassLoader.getSystemResources(name);
        if (!instance.hasMoreElements()) {
            if (system.hasMoreElements()) throw new AssertionError("system lookup disagreed");
            try {
                instance.nextElement();
                throw new AssertionError("empty enumeration returned");
            } catch (NoSuchElementException expected) {
                return "empty";
            }
        }
        URL entry = instance.nextElement();
        var connection = entry.openConnection();
        connection.setUseCaches(false);
        try (InputStream first = connection.getInputStream(); InputStream independent = system.nextElement().openStream()) {
            if (instance.hasMoreElements() || system.hasMoreElements()) throw new AssertionError("duplicate resource");
            int count = 0, hash = 1, value;
            while ((value = first.read()) != -1) {
                if (++count > 4096) throw new AssertionError("resource bound");
                hash = 31 * hash + value;
            }
            return count + "/" + hash + "/" + independent.read();
        }
    }
}
