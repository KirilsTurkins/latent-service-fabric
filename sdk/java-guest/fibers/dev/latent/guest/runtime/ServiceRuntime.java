package dev.latent.guest.runtime;

import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;

/** Small operations used by the managed-services class library. */
public final class ServiceRuntime {
    private ServiceRuntime() {}

    // Stay on the grant-backed path. Never import the host C library PRNG.
    public static double random() {
        return new SecureRandom().nextDouble();
    }

    // The pinned Charset class validates the label and passes its upper-case form.
    public static Object charset(Object label) {
        return switch ((String) label) {
            case "UTF-8" -> StandardCharsets.UTF_8;
            case "US-ASCII" -> StandardCharsets.US_ASCII;
            case "ISO-8859-1" -> StandardCharsets.ISO_8859_1;
            case "UTF-16" -> StandardCharsets.UTF_16;
            case "UTF-16BE" -> StandardCharsets.UTF_16BE;
            case "UTF-16LE" -> StandardCharsets.UTF_16LE;
            default -> null;
        };
    }

    // Regex node labels are signed 32-bit counters, including Integer.MIN_VALUE.
    public static String decimal(int value) {
        char[] digits = new char[11];
        int first = digits.length;
        int rest = value > 0 ? -value : value;
        for (int i = 0; i < 10; i++) {
            digits[--first] = (char) ('0' - rest % 10);
            rest /= 10;
            if (rest == 0) break;
        }
        if (value < 0) digits[--first] = '-';
        return new String(digits, first, digits.length - first);
    }
}
