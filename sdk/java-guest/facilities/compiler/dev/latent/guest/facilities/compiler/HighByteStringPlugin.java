package dev.latent.guest.facilities.compiler;

import org.teavm.model.AccessLevel;
import org.teavm.model.ClassHolder;
import org.teavm.model.ElementModifier;
import org.teavm.model.MethodDescriptor;
import org.teavm.model.MethodHolder;
import org.teavm.model.MethodReference;
import org.teavm.model.Program;
import org.teavm.model.ValueType;
import org.teavm.model.Variable;
import org.teavm.model.instructions.ExitInstruction;
import org.teavm.model.instructions.InvocationType;
import org.teavm.model.instructions.InvokeInstruction;
import org.teavm.vm.spi.TeaVMHost;
import org.teavm.vm.spi.TeaVMPlugin;

/** Complete the two absent constructors using the maintained String(char[]) owner. */
public final class HighByteStringPlugin implements TeaVMPlugin {
    private static final String STRING = "java.lang.String";
    private static final ValueType CHARS = ValueType.arrayOf(ValueType.CHARACTER);
    private static final ValueType BYTES = ValueType.arrayOf(ValueType.BYTE);
    private static final MethodDescriptor FROM_CHARS = new MethodDescriptor("<init>", CHARS, ValueType.VOID);
    private static final MethodDescriptor WHOLE = new MethodDescriptor("<init>", BYTES, ValueType.INTEGER, ValueType.VOID);
    private static final MethodDescriptor SLICE = new MethodDescriptor("<init>", BYTES, ValueType.INTEGER,
        ValueType.INTEGER, ValueType.INTEGER, ValueType.VOID);

    @Override public void install(TeaVMHost host) {
        host.add((cls, context) -> {
            if (cls.getName().equals(STRING)) transform(cls);
        });
    }

    private static void transform(ClassHolder cls) {
        var original = cls.getMethod(FROM_CHARS);
        if (original == null || original.getLevel() != AccessLevel.PUBLIC || original.getProgram() == null
                || original.getModifiers().contains(ElementModifier.STATIC)
                || cls.getMethod(WHOLE) != null || cls.getMethod(SLICE) != null) {
            throw new IllegalStateException("unexpected-maintained-string-high-byte-layout");
        }
        cls.addMethod(constructor(WHOLE));
        cls.addMethod(constructor(SLICE));
    }

    private static MethodHolder constructor(MethodDescriptor descriptor) {
        var method = new MethodHolder(descriptor);
        method.setLevel(AccessLevel.PUBLIC);
        var body = new Program();
        var instance = body.createVariable();
        var parameters = new Variable[descriptor.parameterCount()];
        for (int i = 0; i < parameters.length; i++) parameters[i] = body.createVariable();
        var characters = body.createVariable();
        var block = body.createBasicBlock();
        var decode = new InvokeInstruction();
        decode.setType(InvocationType.SPECIAL);
        var signature = descriptor.getSignature();
        signature[signature.length - 1] = CHARS;
        decode.setMethod(new MethodReference("dev.latent.guest.facilities.HighByteCharacters", "decode", signature));
        decode.setArguments(parameters);
        decode.setReceiver(characters);
        block.add(decode);
        var initialize = new InvokeInstruction();
        initialize.setType(InvocationType.SPECIAL);
        initialize.setMethod(new MethodReference(STRING, FROM_CHARS));
        initialize.setInstance(instance);
        initialize.setArguments(characters);
        block.add(initialize);
        block.add(new ExitInstruction());
        method.setProgram(body);
        return method;
    }
}
