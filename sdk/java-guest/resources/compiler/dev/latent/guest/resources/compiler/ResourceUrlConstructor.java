package dev.latent.guest.resources.compiler;

import java.util.IdentityHashMap;
import org.teavm.model.AccessLevel;
import org.teavm.model.ClassHolder;
import org.teavm.model.MethodDescriptor;
import org.teavm.model.MethodHolder;
import org.teavm.model.MethodReference;
import org.teavm.model.ValueType;
import org.teavm.model.Variable;
import org.teavm.model.instructions.AssignInstruction;
import org.teavm.model.instructions.InvokeInstruction;
import org.teavm.model.instructions.PutFieldInstruction;
import org.teavm.model.util.ModelUtils;

/** Retain URL's pinned five-argument constructor for a known resource handler.
 * TeaVM's C dependency analysis otherwise reaches the browser XHR implementation
 * through the unused null-handler branch of the general URL constructor.
 */
final class ResourceUrlConstructor {
    private static final String URL = "java.net.URL";
    private static final String LOOKUP = "dev.latent.guest.resources.ImmutableResourceUrls";
    private static final ValueType STRING = ValueType.object("java.lang.String");
    private static final MethodDescriptor STANDARD = constructor("java.net.URLStreamHandler");
    private static final MethodDescriptor RESOURCE = constructor(LOOKUP + "$Handler");
    private static final MethodReference DEFAULT_HANDLER = new MethodReference(URL, "setupStreamHandler", ValueType.VOID);

    private ResourceUrlConstructor() {}

    private static MethodDescriptor constructor(String handler) {
        return new MethodDescriptor("<init>", STRING, STRING, ValueType.INTEGER, STRING,
            ValueType.object(handler), ValueType.VOID);
    }

    static void transform(ClassHolder cls) {
        if (cls.getName().equals(URL)) {
            var original = cls.getMethod(STANDARD);
            if (original == null || original.getProgram() == null || cls.getMethod(RESOURCE) != null) throw changed();
            var program = ModelUtils.copyMethod(original).getProgram();
            var copies = new IdentityHashMap<Variable, Variable>();
            for (var block : program.getBasicBlocks()) for (var instruction : block) {
                if (instruction instanceof AssignInstruction copy) copies.put(copy.getReceiver(), copy.getAssignee());
            }
            InvokeInstruction fallback = null;
            boolean suppliedHandler = false;
            for (var block : program.getBasicBlocks()) for (var instruction : block) {
                if (instruction instanceof InvokeInstruction call && call.getMethod().equals(DEFAULT_HANDLER)) {
                    if (fallback != null || copies.getOrDefault(call.getInstance(), call.getInstance()) != program.variableAt(0)) throw changed();
                    fallback = call;
                }
                if (instruction instanceof PutFieldInstruction field && field.getField().getClassName().equals(URL)
                        && field.getField().getFieldName().equals("strmHandler")
                        && copies.getOrDefault(field.getInstance(), field.getInstance()) == program.variableAt(0)
                        && copies.getOrDefault(field.getValue(), field.getValue()) == program.variableAt(5)) suppliedHandler = true;
            }
            if (fallback == null || !suppliedHandler) throw changed();
            // The original null branch still checks the absent handler and throws MalformedURLException.
            fallback.delete();
            var selected = new MethodHolder(RESOURCE);
            selected.setLevel(AccessLevel.PUBLIC);
            selected.setProgram(program);
            cls.addMethod(selected);
        } else if (cls.getName().equals(LOOKUP)) {
            var lookup = cls.getMethod(new MethodDescriptor("lookup", ValueType.object("java.lang.ClassLoader"),
                STRING, ValueType.object("java.util.Enumeration")));
            if (lookup == null || lookup.getProgram() == null) throw changed();
            int found = 0;
            for (var block : lookup.getProgram().getBasicBlocks()) for (var instruction : block) {
                if (instruction instanceof InvokeInstruction call && call.getMethod().getClassName().equals(URL)
                        && call.getMethod().getDescriptor().equals(STANDARD)) {
                    call.setMethod(new MethodReference(URL, RESOURCE));
                    found++;
                }
            }
            if (found != 1) throw changed();
        }
    }

    private static IllegalStateException changed() {
        return new IllegalStateException("unexpected-maintained-resource-URL-constructor");
    }
}
