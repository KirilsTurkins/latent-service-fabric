package dev.latent.guest.runtime.compiler;

import java.lang.annotation.Annotation;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Set;
import org.teavm.model.ClassHolder;
import org.teavm.model.MethodReference;
import org.teavm.model.ValueType;
import org.teavm.model.Variable;
import org.teavm.model.instructions.InvocationType;
import org.teavm.model.instructions.InvokeInstruction;

/** Restrict service discovery to linked classes and captured provider metadata. */
final class ServiceReflection {
    private static final String LINKED = "dev.latent.guest.runtime.LinkedClasses";
    private static final String MARKERS = "dev.latent.guest.runtime.ServiceMarkers";
    private static final MethodReference DECLARED = new MethodReference(
            Class.class, "getDeclaredAnnotations", Annotation[].class);
    private static final Set<MethodReference> STATIC = Set.of(
            new MethodReference(Class.class, "forName", String.class, Class.class),
            new MethodReference(Class.class, "forName", String.class, boolean.class, ClassLoader.class, Class.class));
    private static final Set<MethodReference> INSTANCE = Set.of(DECLARED,
            new MethodReference(Class.class, "getMethod", String.class, Class[].class, Method.class),
            new MethodReference(Class.class, "getConstructor", Class[].class, Constructor.class),
            new MethodReference(Method.class, "invoke", Object.class, Object[].class, Object.class),
            new MethodReference(Constructor.class, "newInstance", Object[].class, Object.class));

    private ServiceReflection() {}

    static void transform(ClassHolder cls) {
        for (var method : cls.getMethods()) {
            if (method.getProgram() == null) continue;
            for (var block : method.getProgram().getBasicBlocks()) {
                for (var instruction : block) {
                    if (!(instruction instanceof InvokeInstruction call)) continue;
                    var source = call.getMethod();
                    if (STATIC.contains(source)) {
                        call.setMethod(new MethodReference(LINKED, source.getName(), source.getSignature()));
                    } else if (INSTANCE.contains(source)) {
                        // Pass the receiver as a normal argument to preserve its evaluation and null check.
                        var args = new ArrayList<Variable>(call.getArguments());
                        args.add(0, call.getInstance());
                        var old = source.getSignature();
                        var signature = new ValueType[old.length + 1];
                        signature[0] = ValueType.object(source.getClassName());
                        System.arraycopy(old, 0, signature, 1, old.length);
                        call.setMethod(source.equals(DECLARED)
                                ? new MethodReference(MARKERS, "declared", signature)
                                : new MethodReference(LINKED, source.getName(), signature));
                        call.setInstance(null);
                        call.setType(InvocationType.SPECIAL);
                        call.setArguments(args.toArray(Variable[]::new));
                    }
                }
            }
        }
    }
}
