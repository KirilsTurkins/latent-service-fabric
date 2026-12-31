package dev.latent.guest.runtime.compiler;

import java.util.HashMap;
import java.util.Map;
import org.teavm.model.*;
import org.teavm.model.emit.ProgramEmitter;
import org.teavm.model.instructions.*;
import org.teavm.model.util.ProgramUtils;

/** Resolve fixed classlib data before code reaches managed service providers. */
final class ServiceClassLibrary {
    private static final String SUPPORT = "dev.latent.guest.runtime.ServiceRuntime";
    private static final MethodDescriptor INITIALIZER = new MethodDescriptor("<clinit>", ValueType.VOID);
    private static final MethodReference RANDOM = new MethodReference(Math.class, "random", double.class);
    private static final MethodReference PATTERN = new MethodReference(
            java.text.SimpleDateFormat.class, "applyPattern", String.class, void.class);
    private static final MethodReference DECIMAL = new MethodReference(Integer.class, "toString", int.class, String.class);
    private static final MethodReference GET = new MethodReference(Map.class, "get", Object.class, Object.class);
    private static final FieldReference TABLE = new FieldReference("java.nio.charset.Charset$Charsets", "value");
    private static final String ZONE = "org.teavm.classlib.impl.tz.DateTimeZone";
    private static final String FIXED = "org.teavm.classlib.impl.tz.FixedDateTimeZone";
    private static final String IANA = "java.util.IANATimeZone";
    private static final MethodReference GENERAL = new MethodReference(IANA, "<init>", ValueType.object(ZONE), ValueType.VOID);
    private static final MethodReference GMT = new MethodReference(IANA, "<init>", ValueType.object(FIXED), ValueType.VOID);

    private ServiceClassLibrary() {}

    static void specialize(ClassHolder cls, ClassHolderTransformerContext context) {
        StringAppends.specialize(cls);
        Base64Tables.initialize(cls, context);
        switch (cls.getName()) {
            case "java.io.File" -> separators(cls, context);
            case "java.util.TimeZone" -> fixedConstructor(cls);
            case IANA -> fixedOffset(cls);
        }
        for (var method : cls.getMethods()) {
            if (method.getProgram() == null) continue;
            for (var block : method.getProgram().getBasicBlocks()) {
                for (var ins : block) {
                    if (!(ins instanceof InvokeInstruction call)) continue;
                    if (cls.getName().equals("java.text.SimpleDateFormat") && method.getName().equals("<init>")
                            && PATTERN.equals(call.getMethod()) && call.getInstance() == method.getProgram().variableAt(0)) {
                        // JDK construction parses the initial pattern internally. A subclass
                        // may prohibit later changes without prohibiting construction.
                        call.setType(InvocationType.SPECIAL);
                    } else if (RANDOM.equals(call.getMethod())) {
                        call.setMethod(new MethodReference(SUPPORT, "random", ValueType.DOUBLE));
                    } else if (cls.getName().equals("java.util.regex.AbstractSet") && DECIMAL.equals(call.getMethod())) {
                        call.setMethod(new MethodReference(SUPPORT, "decimal", ValueType.INTEGER, ValueType.object("java.lang.String")));
                    }
                }
            }
        }
    }

    static void charsets(ClassHolder cls) {
        if (!cls.getName().equals("java.nio.charset.Charset")) return;
        // The six canonical labels in the pinned class library are fixed.
        // Look them up without populating a map during class initialization.
        // Preserve the original checks, normalization and unknown-charset exception.
        for (var method : cls.getMethods()) {
            if (method.getProgram() == null) continue;
            var tables = new HashMap<Variable, GetFieldInstruction>();
            for (var block : method.getProgram().getBasicBlocks()) {
                for (var ins : block) {
                    if (ins instanceof GetFieldInstruction field && field.getField().equals(TABLE)) {
                        tables.put(field.getReceiver(), field);
                    }
                    if (ins instanceof InvokeInstruction call && GET.equals(call.getMethod())
                            && tables.containsKey(call.getInstance())) {
                        tables.remove(call.getInstance()).delete();
                        call.setInstance(null);
                        call.setType(InvocationType.SPECIAL);
                        call.setMethod(new MethodReference(SUPPORT, "charset", GET.getSignature()));
                    }
                }
            }
        }
    }

    private static void separators(ClassHolder cls, ClassHolderTransformerContext context) {
        // The WASI target always uses POSIX syntax. File operations still reach the closed provider.
        var out = ProgramEmitter.create(cls.getMethod(INITIALIZER), context.getHierarchy());
        out.setField("java.io.File", "separator", out.constant("/"));
        out.setField("java.io.File", "pathSeparator", out.constant(":"));
        out.setField("java.io.File", "separatorChar", out.constant('/').cast(char.class));
        out.setField("java.io.File", "pathSeparatorChar", out.constant(':').cast(char.class));
        out.exit();
    }

    private static void fixedConstructor(ClassHolder cls) {
        // Only the pinned static GMT literal has a known, fixed offset.
        int replacements = 0;
        var program = cls.getMethod(INITIALIZER).getProgram();
        for (var block : program.getBasicBlocks()) {
            Variable fixed = null;
            for (var ins : block) {
                if (ins instanceof ConstructInstruction allocation && allocation.getType().equals(FIXED)) {
                    fixed = allocation.getReceiver();
                } else if (ins instanceof InvokeInstruction call && call.getMethod().equals(GENERAL)
                        && fixed != null && call.getArguments().get(0) == fixed) {
                    call.setMethod(GMT);
                    replacements++;
                }
            }
        }
        if (replacements != 1) throw new IllegalStateException("unexpected classlib GMT initializer");
    }

    private static void fixedOffset(ClassHolder cls) {
        var original = cls.getMethod(GENERAL.getDescriptor());
        var clone = new MethodHolder(GMT.getDescriptor());
        clone.setLevel(original.getLevel());
        clone.setProgram(ProgramUtils.copy(original.getProgram()));
        var clock = new MethodReference(System.class, "currentTimeMillis", long.class);
        var offset = new MethodReference(ZONE, "getStandardOffset", ValueType.LONG, ValueType.INTEGER);
        int clocks = 0, offsets = 0;
        for (var block : clone.getProgram().getBasicBlocks()) {
            for (var ins : block) {
                if (!(ins instanceof InvokeInstruction call)) continue;
                if (clock.equals(call.getMethod())) {
                    // A fixed zone has the same offset at the epoch and at the current instant.
                    var epoch = new LongConstantInstruction();
                    epoch.setReceiver(call.getReceiver());
                    epoch.setConstant(0);
                    call.replace(epoch);
                    clocks++;
                } else if (offset.equals(call.getMethod())) {
                    call.setMethod(new MethodReference(FIXED, offset.getDescriptor()));
                    call.setType(InvocationType.SPECIAL);
                    offsets++;
                }
            }
        }
        if (clocks != 1 || offsets != 1) throw new IllegalStateException("unexpected classlib IANA constructor");
        cls.addMethod(clone);
    }
}
