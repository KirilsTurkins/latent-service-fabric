package dev.latent.guest.runtime.compiler;

import java.util.HashSet;
import org.teavm.model.ClassHolder;
import org.teavm.model.MethodReference;
import org.teavm.model.ValueType;
import org.teavm.model.Variable;
import org.teavm.model.instructions.GetFieldInstruction;
import org.teavm.model.instructions.InvokeInstruction;
import org.teavm.model.instructions.StringConstantInstruction;

/** Keep string-only classlib concatenations out of arbitrary Object.toString callbacks. */
final class StringAppends {
    private static final ValueType STRING = ValueType.object("java.lang.String");
    private static final MethodReference GENERIC = new MethodReference(
            StringBuilder.class, "append", Object.class, StringBuilder.class);
    private static final MethodReference TEXT = new MethodReference(
            StringBuilder.class, "append", String.class, StringBuilder.class);

    private StringAppends() {}

    static void specialize(ClassHolder cls) {
        for (var method : cls.getMethods()) {
            var program = method.getProgram();
            if (program == null) continue;
            // Each SSA value has one definition. Do not infer the contents of
            // Object-typed values, casts, joins or arrays. Both overloads append
            // the four characters "null" for a null String.
            var strings = new HashSet<Variable>();
            for (int i = 0; i < method.parameterCount(); i++) {
                if (STRING.equals(method.parameterType(i))) strings.add(program.variableAt(i + 1));
            }
            for (var block : program.getBasicBlocks()) {
                for (var instruction : block) {
                    if (instruction instanceof StringConstantInstruction literal) {
                        strings.add(literal.getReceiver());
                    } else if (instruction instanceof GetFieldInstruction field && STRING.equals(field.getFieldType())) {
                        strings.add(field.getReceiver());
                    } else if (instruction instanceof InvokeInstruction producer
                            && producer.getReceiver() != null && STRING.equals(producer.getMethod().getReturnType())) {
                        strings.add(producer.getReceiver());
                    }
                }
            }
            for (var block : program.getBasicBlocks()) {
                for (var instruction : block) {
                    if (instruction instanceof InvokeInstruction call && GENERIC.equals(call.getMethod())
                            && strings.contains(call.getArguments().get(0))) {
                        call.setMethod(TEXT);
                    }
                }
            }
        }
    }
}
