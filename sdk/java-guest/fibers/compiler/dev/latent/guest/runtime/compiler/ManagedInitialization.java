package dev.latent.guest.runtime.compiler;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.teavm.model.*;
import org.teavm.model.instructions.*;
import org.teavm.model.util.ProgramUtils;

/** Give captured library initialization a managed entry point.
 * JVM active uses still enter the gate before the operation that triggered them. */
final class ManagedInitialization {
    private static final String DONOR = "dev.latent.guest.runtime.Initialization";
    private static final MethodDescriptor INITIALIZE = new MethodDescriptor("<clinit>", ValueType.VOID);
    private static final MethodDescriptor ENTRY = new MethodDescriptor("$lsf$initialize", ValueType.VOID);
    private static final MethodDescriptor BODY = new MethodDescriptor("$lsf$body", ValueType.VOID);
    private static final MethodDescriptor TEMPLATE = new MethodDescriptor("initialize", ValueType.VOID);
    private static final MethodReference HOOK = new MethodReference(DONOR, "body", ValueType.VOID);
    private final Map<String, List<String>> selected = new HashMap<>();

    ManagedInitialization() {
        // The pinned timezone rules derive their horizon through Calendar, which can
        // invoke managed methods. Run the original computation on the same gate.
        selected.put("org.teavm.classlib.impl.tz.DateTimeZoneBuilder$RuleSet", List.of());
        var stream = getClass().getClassLoader().getResourceAsStream("META-INF/latent/service-initializers");
        if (stream == null) throw new IllegalStateException("missing managed initializer index");
        try (var in = new java.io.BufferedReader(new java.io.InputStreamReader(stream, java.nio.charset.StandardCharsets.UTF_8))) {
            for (String line; (line = in.readLine()) != null;) {
                var row = List.of(line.split("\t", -1));
                if (row.contains("") || row.size() > 257
                        || selected.putIfAbsent(row.get(0), row.subList(1, row.size())) != null || selected.size() > 4096) {
                    throw new IllegalStateException("invalid managed initializer index");
                }
            }
        } catch (java.io.IOException error) {
            throw new IllegalStateException(error);
        }
    }

    private static InvokeInstruction enter(String name) {
        var call = new InvokeInstruction();
        call.setType(InvocationType.SPECIAL);
        call.setMethod(new MethodReference(name, ENTRY));
        return call;
    }

    private static String owner(Instruction ins) {
        if (ins instanceof GetFieldInstruction read && read.getInstance() == null) return read.getField().getClassName();
        if (ins instanceof PutFieldInstruction write && write.getInstance() == null) return write.getField().getClassName();
        if (ins instanceof ConstructInstruction allocation) return allocation.getType();
        if (ins instanceof InitClassInstruction init) return init.getClassName();
        return null;
    }

    private static MethodHolder method(MethodDescriptor descriptor, Program body) {
        var method = new MethodHolder(descriptor);
        method.setLevel(AccessLevel.PUBLIC);
        method.getModifiers().add(ElementModifier.STATIC);
        method.setProgram(body);
        return method;
    }

    void transform(ClassHolder cls, ClassHolderTransformerContext context) {
        if (selected.isEmpty() || cls.getName().equals(DONOR)) return;
        String name = cls.getName();
        boolean managed = selected.containsKey(name);
        for (var method : cls.getMethods()) {
            var program = method.getProgram();
            if (program == null) continue;
            for (var block : program.getBasicBlocks()) {
                for (var ins : block) {
                    String target = owner(ins);
                    if (target == null || target.equals(name) || !selected.containsKey(target)) continue;
                    var call = enter(target);
                    call.setLocation(ins.getLocation());
                    ins.insertPrevious(call);
                }
            }
            // Use the declaring implementation, even for inherited static calls. Also cover
            // service-loader construction synthesized by the backend after this transformation.
            if (managed && !method.getDescriptor().equals(INITIALIZE)
                    && (method.hasModifier(ElementModifier.STATIC) || method.getName().equals("<init>"))) {
                program.basicBlockAt(0).getFirstInstruction().insertPrevious(enter(name));
            }
        }
        if (!managed) return;
        var initializer = cls.getMethod(INITIALIZE);
        if ((initializer != null && initializer.getProgram() == null) || cls.getMethod(ENTRY) != null
                || cls.getMethod(BODY) != null) throw new IllegalStateException("invalid dependency initializer");
        var source = context.getHierarchy().getClassSource().get(DONOR);
        var wrapper = ProgramUtils.copy(source.getMethod(TEMPLATE).getProgram());
        int literals = 0, calls = 0;
        for (var block : wrapper.getBasicBlocks()) {
            for (var ins : block) {
                if (ins instanceof ClassConstantInstruction constant && constant.getConstant().equals(ValueType.object(DONOR))) {
                    constant.setConstant(ValueType.object(name));
                    literals++;
                }
                if (ins instanceof InvokeInstruction call && call.getMethod().equals(HOOK)) {
                    for (String parent : selected.get(name)) call.insertPrevious(enter(parent));
                    call.setMethod(new MethodReference(name, BODY));
                    calls++;
                }
            }
        }
        if (literals != 1 || calls != 1) throw new IllegalStateException("unexpected initialization template");
        Program body;
        if (initializer == null) {
            body = new Program();
            body.createVariable();
            body.createBasicBlock().add(new ExitInstruction());
        } else {
            body = initializer.getProgram();
            cls.removeMethod(initializer);
        }
        cls.addMethod(method(BODY, body));
        cls.addMethod(method(ENTRY, wrapper));
    }
}
