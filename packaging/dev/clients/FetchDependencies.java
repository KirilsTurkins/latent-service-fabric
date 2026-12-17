// Run from the Java client directory with JDK 25. Never load a compiler plugin.
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;

final class FetchDependencies {
    private static final String CENTRAL = "https://repo.maven.apache.org/maven2/";

    public static void main(String[] args) throws Exception {
        if (args.length != 1 || !(args[0].equals("--download") || args[0].startsWith("--from="))) {
            throw new IllegalArgumentException("Select --download or --from=/absolute/jar-cache");
        }
        Path cache = args[0].equals("--download") ? null : Path.of(args[0].substring(7));
        if (cache != null && (!cache.isAbsolute() || !Files.isDirectory(cache, LinkOption.NOFOLLOW_LINKS))) {
            throw new IllegalArgumentException("Choose a local dependency directory");
        }
        Path output = Path.of("deps");
        if (!Files.exists(output, LinkOption.NOFOLLOW_LINKS)) Files.createDirectory(output);
        if (!Files.isDirectory(output, LinkOption.NOFOLLOW_LINKS)) throw new IllegalArgumentException("Invalid deps directory");
        var entries = Files.readAllLines(Path.of("runtime.lock"));
        if (entries.isEmpty() || entries.size() > 64) throw new IllegalArgumentException("Unexpected dependency count");
        long deadline = System.nanoTime() + Duration.ofMinutes(5).toNanos();
        for (String line : entries) {
            String[] parts = line.split(" ", -1);
            if (parts.length != 3 || !parts[0].matches("[a-f0-9]{64}") ||
                    !parts[2].matches("[a-zA-Z0-9._/-]+[.]jar") || parts[2].contains("..") || parts[2].startsWith("/")) {
                throw new IllegalArgumentException("Invalid dependency pin");
            }
            long size = Long.parseLong(parts[1]);
            if (size <= 0 || size > 64 * 1024 * 1024) throw new IllegalArgumentException("Invalid jar size");
            Path jar = output.resolve(Path.of(parts[2]).getFileName());
            boolean present = Files.exists(jar, LinkOption.NOFOLLOW_LINKS);
            Path source = present ? jar : cache == null ? null : cache.resolve(jar.getFileName());
            if (source != null && !Files.isRegularFile(source, LinkOption.NOFOLLOW_LINKS)) {
                throw new IllegalArgumentException("Expected a regular jar");
            }
            Path stage = present ? null : Files.createTempFile(output, ".incoming-", ".part");
            try {
                var hash = MessageDigest.getInstance("SHA-256");
                long bytes = 0;
                try (var in = source == null ? download(parts[2]) : Files.newInputStream(source, LinkOption.NOFOLLOW_LINKS);
                     var out = present ? OutputStream.nullOutputStream() : Files.newOutputStream(stage, LinkOption.NOFOLLOW_LINKS)) {
                    byte[] buffer = new byte[65536];
                    for (int count; (count = in.read(buffer)) != -1;) {
                        bytes += count;
                        if (bytes > size || System.nanoTime() >= deadline) throw new IllegalStateException("Dependency transfer limit");
                        hash.update(buffer, 0, count);
                        out.write(buffer, 0, count);
                    }
                }
                if (bytes != size || !HexFormat.of().formatHex(hash.digest()).equals(parts[0])) {
                    throw new IllegalStateException("Unexpected bytes for " + jar.getFileName());
                }
                if (!present) Files.move(stage, jar);
            } finally {
                if (stage != null) Files.deleteIfExists(stage);
            }
        }
        System.out.println("Verified " + entries.size() + " Java client dependencies");
    }

    private static InputStream download(String path) throws Exception {
        var connection = (java.net.HttpURLConnection) URI.create(CENTRAL + path).toURL().openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(15000);
        connection.setReadTimeout(30000);
        if (connection.getResponseCode() != 200) throw new IllegalStateException("Maven Central request failed");
        return connection.getInputStream();
    }
}
