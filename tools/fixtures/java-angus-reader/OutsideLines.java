package dev.latent.app;

import java.io.ByteArrayInputStream;
import org.eclipse.angus.mail.util.LineInputStream;

@SuppressWarnings("deprecation")
public final class OutsideLines {
    private OutsideLines() {}

    @SuppressWarnings("removal")
    private static String manager() {
        if (System.getSecurityManager() != null) throw new AssertionError("unexpected installed manager");
        var manager = new SecurityManager();
        int installs = 0;
        for (SecurityManager value : new SecurityManager[] {null, manager}) {
            try {
                System.setSecurityManager(value);
                throw new AssertionError("manager installation succeeded");
            } catch (UnsupportedOperationException expected) {
                if (!"Setting a Security Manager is not supported".equals(expected.getMessage())) throw expected;
                installs++;
            }
        }
        int denials = 0;
        for (String name : new String[] {"java.lang", "outside.example", null}) {
            try {
                manager.checkPackageAccess(name);
                throw new AssertionError("legacy package check succeeded");
            } catch (SecurityException expected) {
                denials++;
            }
        }
        if (System.getSecurityManager() != null) throw new AssertionError("manager retained after refusal");
        return "absent/installs-refused=" + installs + "/checks-denied=" + denials;
    }

    public static String check(String mode) throws Exception {
        if (mode.equals("manager")) return manager();
        if (mode.startsWith("resource-")) return OutsideProviders.check(mode);
        byte[] bytes = {0, (byte) 128, (byte) 255};
        if (mode.equals("table")) {
            var original = System.getProperties();
            if (original != System.getProperties() || original.get("java.io.tmpdir") == null)
                throw new AssertionError("initial property table identity");
            original.put("outside.reader.key", "first");
            if (!"first".equals(System.getProperty("outside.reader.key")))
                throw new AssertionError("live property mutation");
            var replacement = new java.util.Properties();
            replacement.put("outside.reader.key", "second");
            System.setProperties(replacement);
            if (replacement != System.getProperties() || !"second".equals(System.getProperty("outside.reader.key"))
                    || System.getProperty("java.io.tmpdir") != null)
                throw new AssertionError("property replacement");
            System.setProperties(null);
            if (System.getProperties() == replacement || System.getProperties().get("java.io.tmpdir") == null
                    || System.getProperty("outside.reader.key") != null)
                throw new AssertionError("property reset");
            return "live=true;replacement=true;reset=true";
        }
        if (mode.equals("properties")) {
            return "temp=" + System.getProperty("java.io.tmpdir") + ";home=" + System.getProperty("user.home")
                + ";missing=" + System.getProperty("outside.angus.reader.unconfigured", "default");
        }
        if (mode.equals("reader")) {
            byte[] replies = {0, (byte) 128, (byte) 255, 13, 10, 'x', 10, 'y', 13, 'z', 10};
            try (var reader = new LineInputStream(new ByteArrayInputStream(replies), false)) {
                String first = reader.readLine();
                if (first.length() != 3 || first.charAt(0) != 0 || first.charAt(1) != 128
                        || first.charAt(2) != 255 || !"x".equals(reader.readLine())
                        || !"y".equals(reader.readLine()) || !"z".equals(reader.readLine())
                        || reader.readLine() != null) {
                    throw new AssertionError("published line decoding");
                }
            }
            return "lines=4;octets=0,128,255;eof=true";
        }
        if (mode.equals("slice")) {
            String slice = new String(bytes, 0x123, 1, 2);
            String all = new String(bytes, -1);
            bytes[1] = 0;
            if (slice.length() != 2 || slice.charAt(0) != 0x2380 || slice.charAt(1) != 0x23ff
                    || all.charAt(0) != 0xff00 || all.charAt(1) != 0xff80 || all.charAt(2) != 0xffff
                    || !new String(bytes, 256, bytes.length, 0).isEmpty()) {
                throw new AssertionError("whole and sliced high bytes");
            }
            return "whole=ff00,ff80,ffff;slice=2380,23ff;independent=true";
        }
        if (mode.equals("bounds")) {
            for (int[] range : new int[][] {{-1, 1}, {0, -1}, {4, 0}, {1, Integer.MAX_VALUE}}) {
                try {
                    new String(bytes, 8, range[0], range[1]);
                    throw new AssertionError("accepted invalid slice");
                } catch (StringIndexOutOfBoundsException expected) {
                    // The pinned JDK distinguishes invalid slices from null input.
                }
            }
            try {
                new String((byte[]) null, 0, -1, -1);
                throw new AssertionError("accepted null input");
            } catch (NullPointerException expected) {
                return "ranges=4;null-first=true";
            }
        }
        throw new IllegalArgumentException(mode);
    }

    public static void main(String[] args) throws Exception {
        System.out.println(check(args[0]));
    }
}
