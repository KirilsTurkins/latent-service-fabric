import java.io.IOException;
import java.lang.classfile.Attributes;
import java.lang.classfile.ClassFile;
import java.lang.classfile.ClassModel;
import java.lang.reflect.AccessFlag;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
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

    private record Type(String parent, List<String> interfaces, boolean isInterface,
                        boolean declaresDefault, boolean initializer) {}

    private static void defaults(String name, Map<String, Type> types, Set<String> seen,
                                 Set<String> result, int depth) throws IOException {
        var type = types.get(name);
        if (type == null || !seen.add(name)) return;
        if (depth > 128) throw new IOException("Java interface depth");
        for (String parent : type.interfaces()) defaults(parent, types, seen, result, depth + 1);
        if (type.declaresDefault() && type.initializer()) result.add(name);
    }

    // JLS 12.4.1-2. An active use of a class initializes its superclass and
    // default-bearing interfaces, including those reached through an empty base.
    // Direct use of an interface does not initialize its superinterfaces.
    private static boolean plan(String name, Map<String, Type> types, Map<String, List<String>> index,
                                int depth) throws IOException {
        var type = types.get(name);
        if (type == null) return false;
        if (depth > 128) throw new IOException("Java superclass depth");
        if (index.containsKey(name)) return true;
        var before = new LinkedHashSet<String>();
        if (!type.isInterface()) {
            if (plan(type.parent(), types, index, depth + 1)) before.add(type.parent());
            var seen = new TreeSet<String>();
            for (String iface : type.interfaces()) defaults(iface, types, seen, before, 0);
        }
        if (!type.initializer() && before.isEmpty()) return false;
        if (before.size() > 256 || index.size() >= 4096) throw new IOException("managed initializer count");
        index.put(name, List.copyOf(before));
        return true;
    }

    private static void initializers(List<Path> archives, Path output) throws IOException {
        var types = new TreeMap<String, Type>();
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
                        if (name.equals("module-info")) continue;
                        if (name.chars().anyMatch(Character::isISOControl) || name.length() > 1024
                                || model.methods().stream().anyMatch(m -> m.methodName().stringValue().startsWith("$lsf$"))) {
                            throw new IOException("invalid managed initializer identity");
                        }
                        var type = new Type(model.superclass().map(c -> c.asInternalName()).orElse(""),
                            model.interfaces().stream().map(c -> c.asInternalName()).toList(),
                            model.flags().has(AccessFlag.INTERFACE),
                            model.methods().stream().anyMatch(m -> !m.flags().has(AccessFlag.STATIC)
                                    && !m.flags().has(AccessFlag.ABSTRACT) && !m.flags().has(AccessFlag.PRIVATE)),
                            model.methods().stream().anyMatch(m -> m.methodName().equalsString("<clinit>")));
                        if (types.putIfAbsent(name, type) != null || types.size() > 65536) {
                            throw new IOException("duplicate or excessive Java service classes");
                        }
                    }
                }
            }
        }
        var index = new TreeMap<String, List<String>>();
        for (String name : types.keySet()) plan(name, types, index, 0);
        var text = new StringBuilder();
        for (var entry : index.entrySet()) {
            text.append(entry.getKey());
            for (String parent : entry.getValue()) text.append('\t').append(parent);
            text.append('\n');
            if (text.length() > 1048576) throw new IOException("managed initializer size");
        }
        Files.writeString(output, text.toString().replace('/', '.'));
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
