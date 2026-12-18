package dev.latent.guest.runtime;

import java.util.Objects;
import org.teavm.interop.Import;
import org.teavm.runtime.reflect.ClassInfo;

/** Binary-name lookup in the class table linked into this component. */
public final class LinkedClasses {
    private LinkedClasses() {}

    @Import(name = "lsf_java_linked_class_count")
    private static native int count();

    @Import(name = "lsf_java_linked_class_at")
    private static native ClassInfo at(int index);

    public static Class<?> forName(String name, boolean initialize, ClassLoader loader)
            throws ClassNotFoundException {
        Class<?> type = lookup(loader == null ? ClassLoader.getSystemClassLoader() : loader, name);
        if (initialize) throw new UnsupportedOperationException("dynamic class initialization");
        return type;
    }

    public static Class<?> forName(String name) throws ClassNotFoundException {
        return forName(name, true, ClassLoader.getSystemClassLoader());
    }

    public static java.lang.reflect.Method getMethod(Class<?> type, String name, Class<?>[] parameters) {
        Objects.requireNonNull(type);
        throw new UnsupportedOperationException("dynamic method lookup");
    }

    public static java.lang.reflect.Constructor<?> getConstructor(Class<?> type, Class<?>[] parameters) {
        Objects.requireNonNull(type);
        throw new UnsupportedOperationException("dynamic constructor lookup");
    }

    public static Object invoke(java.lang.reflect.Method method, Object target, Object[] arguments) {
        Objects.requireNonNull(method);
        throw new UnsupportedOperationException("dynamic method invocation");
    }

    public static Object newInstance(java.lang.reflect.Constructor<?> constructor, Object[] arguments) {
        Objects.requireNonNull(constructor);
        throw new UnsupportedOperationException("dynamic constructor invocation");
    }

    public static Class<?> lookup(ClassLoader loader, String name) throws ClassNotFoundException {
        Objects.requireNonNull(loader);
        Objects.requireNonNull(name);
        if (loader != ClassLoader.getSystemClassLoader()) {
            throw new UnsupportedOperationException("class lookup requires the captured system class loader");
        }
        // Class.forName also accepts array descriptors. ClassLoader.loadClass takes a binary name.
        if (name.startsWith("[")) throw new ClassNotFoundException(name);
        // A per-call index lets fibers interleave without sharing an enumeration cursor.
        int limit = count();
        for (int i = 0; i < limit; i++) {
            ClassInfo entry = at(i);
            var binaryName = entry.name();
            if (binaryName != null && name.equals(binaryName.getStringObject())) {
                Class<?> type = entry.classObject();
                if (!type.isPrimitive()) return type;
                break;
            }
        }
        throw new ClassNotFoundException(name);
    }
}
