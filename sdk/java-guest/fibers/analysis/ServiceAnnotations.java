import java.io.IOException;
import java.lang.classfile.Attributes;
import java.lang.classfile.ClassFile;
import java.lang.classfile.ClassModel;
import java.lang.reflect.AccessFlag;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeSet;
import java.util.jar.JarFile;
import javax.lang.model.SourceVersion;

/** Read marker metadata without loading any application or provider class. */
public final class ServiceAnnotations {
    private static final int MAX_CLASS = 4 << 20;
    private static final int MAX_PROVIDERS = 128;

    private static boolean sourceName(String name) {
        return name.length() <= 256 && name.matches("[a-zA-Z0-9_.]+") && SourceVersion.isName(name);
    }

    private static ClassModel find(List<Path> archives, String name) throws IOException {
        for (Path path : archives) {
            try (var jar = new JarFile(path.toFile(), false)) {
                var entry = jar.getJarEntry(name.replace('.', '/') + ".class");
                if (entry == null) continue;
                if (entry.getSize() <= 0 || entry.getSize() > MAX_CLASS || jar.isMultiRelease()
                        && jar.stream().anyMatch(e -> e.getName().startsWith("META-INF/versions/")
                            && e.getName().endsWith("/" + entry.getName()))) return null;
                try (var input = jar.getInputStream(entry)) {
                    byte[] data = input.readNBytes(MAX_CLASS + 1);
                    if (data.length != entry.getSize()) throw new IOException("invalid provider class size");
                    var model = ClassFile.of().parse(data);
                    return model.flags().has(AccessFlag.PUBLIC)
                            && model.thisClass().asSymbol().displayName().equals(name.substring(name.lastIndexOf('.') + 1))
                            && model.thisClass().asInternalName().equals(name.replace('.', '/')) ? model : null;
                }
            }
        }
        return null;
    }

    private static String markers(List<Path> archives, String provider) throws IOException {
        var model = find(archives, provider);
        if (model == null) return null;
        var values = new ArrayList<String>();
        var attribute = model.findAttribute(Attributes.runtimeVisibleAnnotations());
        if (attribute.isEmpty()) return "";
        if (attribute.get().annotations().size() > 8) return null;
        for (var annotation : attribute.get().annotations()) {
            String name = annotation.classSymbol().packageName() + "." + annotation.classSymbol().displayName();
            if (!sourceName(name) || !annotation.elements().isEmpty()) return null;
            var type = find(archives, name);
            if (type == null || !type.flags().has(AccessFlag.ANNOTATION) || !type.methods().isEmpty()) return null;
            values.add("new " + name + "() {"
                    + " public Class<? extends java.lang.annotation.Annotation> annotationType(){return " + name + ".class;}"
                    + " public int hashCode(){return 0;}"
                    + " public boolean equals(Object other){return other instanceof " + name + ";}"
                    + " public String toString(){return \"@" + name + "()\";} }");
        }
        return String.join(", ", values);
    }

    private static void initializers(List<Path> archives, Path output) throws IOException {
        var index = new TreeSet<String>();
        long remaining = 128L << 20;
        for (Path path : archives) {
            try (var jar = new JarFile(path.toFile(), false)) {
                for (var entry : jar.stream().filter(e -> e.getName().endsWith(".class")
                        && !e.getName().startsWith("META-INF/")).toList()) {
                    if (entry.getSize() <= 0 || entry.getSize() > MAX_CLASS || (remaining -= entry.getSize()) < 0) {
                        throw new IOException("managed dependency class size");
                    }
                    try (var input = jar.getInputStream(entry)) {
                        var bytes = input.readNBytes(MAX_CLASS + 1);
                        if (bytes.length != entry.getSize()) throw new IOException("invalid class bytes");
                        var model = ClassFile.of().parse(bytes);
                        String name = model.thisClass().asInternalName();
                        if (!entry.getName().equals(name + ".class")) throw new IOException("class path mismatch");
                        if (model.methods().stream().anyMatch(m -> m.methodName().equalsString("<clinit>"))) {
                            if (!index.add(name.replace('/', '.')) || index.size() > 4096) {
                                throw new IOException("invalid managed initializer index");
                            }
                        }
                    }
                }
            }
        }
        Files.writeString(output, String.join("\n", index));
    }

    public static void main(String[] args) throws IOException {
        List<Path> archives;
        try (var files = Files.list(Path.of(args[0]))) {
            archives = files.filter(p -> p.getFileName().toString().endsWith(".jar")).sorted().toList();
        }
        initializers(archives, Path.of(args[3]));
        var providers = new TreeSet<String>();
        try (var descriptors = Files.list(Path.of(args[1]))) {
            for (var file : descriptors.filter(Files::isRegularFile).sorted().toList()) {
                for (String line : Files.readAllLines(file)) {
                    String name = line.split("#", 2)[0].trim();
                    if (sourceName(name)) providers.add(name);
                    if (providers.size() > MAX_PROVIDERS) throw new IOException("service provider count limit");
                }
            }
        }
        var text = new StringBuilder("""
                package dev.latent.guest.runtime;
                public final class ServiceMarkers {
                    public static java.lang.annotation.Annotation[] declared(Class<?> type) {
                        java.util.Objects.requireNonNull(type);
                """);
        for (String name : providers) {
            String items = markers(archives, name);
            if (items == null) continue;
            text.append("        if (type == ").append(name).append(".class) return new java.lang.annotation.Annotation[]{")
                    .append(items).append("};\n");
        }
        text.append("""
                        throw new UnsupportedOperationException("only public captured service markers are available");
                    }
                }
                """);
        Files.writeString(Path.of(args[2]), text);
    }
}
