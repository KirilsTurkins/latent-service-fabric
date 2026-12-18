package dev.latent.guest.runtime.compiler;

import org.teavm.model.ClassHolder;
import org.teavm.model.ClassHolderTransformerContext;
import org.teavm.model.MethodDescriptor;
import org.teavm.model.ValueType;
import org.teavm.model.emit.ProgramEmitter;

/** Emit the pinned classlib's two fixed RFC 4648 tables as literals.
 * No general exemption for class initializers or array traversals. */
final class Base64Tables {
    private static final String OWNER = "org.teavm.classlib.impl.Base64Impl";
    private static final String COMMON = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";

    private Base64Tables() {}

    static void initialize(ClassHolder cls, ClassHolderTransformerContext context) {
        if (!OWNER.equals(cls.getName())) return;
        var initializer = cls.getMethod(new MethodDescriptor("<clinit>", ValueType.VOID));
        if (initializer == null || cls.getFields().size() != 4) {
            throw new IllegalStateException("unexpected Base64 class layout");
        }
        var emitter = ProgramEmitter.create(initializer, context.getHierarchy());
        emit(emitter, "alphabet", "reverse", COMMON + "+/");
        emit(emitter, "urlAlphabet", "urlReverse", COMMON + "-_");
        emitter.exit();
    }

    private static void emit(ProgramEmitter emitter, String alphabet, String reverse, String chars) {
        var forward = emitter.constructArray(byte.class, 64);
        var inverse = emitter.constructArray(int.class, 256);
        for (int i = 0; i < 64; i++) forward.setElement(i, emitter.constant(chars.charAt(i)).cast(byte.class));
        for (int i = 0; i < 256; i++) inverse.setElement(i, emitter.constant(chars.indexOf(i)));
        emitter.setField(OWNER, alphabet, forward);
        emitter.setField(OWNER, reverse, inverse);
    }
}
