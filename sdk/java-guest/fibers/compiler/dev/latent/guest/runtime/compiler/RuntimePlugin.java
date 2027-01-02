package dev.latent.guest.runtime.compiler;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;
import org.teavm.common.LoopGraph;
import org.teavm.model.AccessLevel;
import org.teavm.model.ClassHolder;
import org.teavm.model.ClassHolderTransformerContext;
import org.teavm.model.ElementModifier;
import org.teavm.model.FieldReference;
import org.teavm.model.Instruction;
import org.teavm.model.MethodDescriptor;
import org.teavm.model.MethodHolder;
import org.teavm.model.MethodReference;
import org.teavm.model.Program;
import org.teavm.model.ReferenceCache;
import org.teavm.model.ValueType;
import org.teavm.model.Variable;
import org.teavm.model.emit.ProgramEmitter;
import org.teavm.model.instructions.AssignInstruction;
import org.teavm.model.instructions.BinaryInstruction;
import org.teavm.model.instructions.BinaryOperation;
import org.teavm.model.instructions.ExitInstruction;
import org.teavm.model.instructions.GetFieldInstruction;
import org.teavm.model.instructions.InvocationType;
import org.teavm.model.instructions.InvokeInstruction;
import org.teavm.model.instructions.NumericOperandType;
import org.teavm.model.util.ProgramUtils;
import org.teavm.parsing.ClassRefsRenamer;
import org.teavm.platform.plugin.PlatformPlugin;
import org.teavm.vm.spi.Before;
import org.teavm.vm.spi.TeaVMHost;
import org.teavm.vm.spi.TeaVMPlugin;

/** SDK-owned compiler extension. The closure index is emitted from actual class
 * files, not a package allowlist or an application-executed compiler plugin. */
@Before(PlatformPlugin.class)
public final class RuntimePlugin implements TeaVMPlugin {
    private static final String RUNTIME = "dev.latent.guest.runtime.Activation";
    private final Set<String> applicationClasses = new HashSet<>();
    private ManagedInitialization managed;

    @Override public void install(TeaVMHost host) {
        try (var input = getClass().getClassLoader().getResourceAsStream("META-INF/latent/runtime-checkpoints.classes")) {
            if (input == null) throw new IllegalStateException("missing-owned-runtime-checkpoint-index");
            try (var reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    if (line.equals("!managed-services-v1") && applicationClasses.isEmpty() && managed == null) {
                        managed = new ManagedInitialization();
                        continue;
                    }
                    if (!applicationClasses.add(line)) throw new IllegalStateException("duplicate-runtime-checkpoint-class");
                }
            }
        } catch (java.io.IOException error) { throw new IllegalStateException(error); }
        host.add(this::transform);
    }

    private static InvokeInstruction call(String name, ValueType... signature) {
        var call = new InvokeInstruction();
        call.setType(InvocationType.SPECIAL);
        call.setMethod(new MethodReference(RUNTIME, name, signature));
        return call;
    }

    private static void addClassLoaderLookup(ClassHolder cls) {
        if (!cls.getName().equals("java.lang.ClassLoader")) return;
        var loaderType = ValueType.object(cls.getName());
        var nameType = ValueType.object("java.lang.String");
        var classType = ValueType.object("java.lang.Class");
        var descriptor = new MethodDescriptor("loadClass", nameType, classType);
        var system = cls.getMethod(new MethodDescriptor("getSystemClassLoader", loaderType));
        var parent = cls.getField("parent");
        if (cls.getMethod(descriptor) != null || system == null || system.getProgram() == null
                || !system.hasModifier(ElementModifier.STATIC)
                || parent == null || !parent.getType().equals(loaderType)) {
            throw new IllegalStateException("unexpected-maintained-classloader-lookup-preimage");
        }
        var method = new MethodHolder(descriptor);
        method.setLevel(AccessLevel.PUBLIC);
        var program = new Program();
        var loader = program.createVariable();
        var name = program.createVariable();
        var result = program.createVariable();
        var block = program.createBasicBlock();
        var lookup = new InvokeInstruction();
        lookup.setType(InvocationType.SPECIAL);
        lookup.setMethod(new MethodReference("dev.latent.guest.runtime.LinkedClasses", "lookup",
                loaderType, nameType, classType));
        lookup.setArguments(loader, name);
        lookup.setReceiver(result);
        block.add(lookup);
        var exit = new ExitInstruction();
        exit.setValueToReturn(result);
        block.add(exit);
        method.setProgram(program);
        cls.addMethod(method);
    }

    private static void addRuntimeHeapLimit(ClassHolder cls, ClassHolderTransformerContext context) {
        if (!cls.getName().equals("java.lang.Runtime")) return;
        var descriptor = new MethodDescriptor("maxMemory", ValueType.LONG);
        if (cls.getMethod(descriptor) != null) {
            throw new IllegalStateException("unexpected-maintained-runtime-max-memory");
        }
        // TeaVM already delegates freeMemory and totalMemory to its low-level collector.
        var maximum = new MethodHolder(descriptor);
        maximum.setLevel(AccessLevel.PUBLIC);
        cls.addMethod(maximum);
        ProgramEmitter.create(maximum, context.getHierarchy())
                .invoke("org.teavm.runtime.GC", "maxAvailableBytes", ValueType.LONG).returnValue();
    }

    private void transform(ClassHolder cls, ClassHolderTransformerContext context) {
        if (applicationClasses.contains(cls.getName())) {
            if (managed != null) ServiceReflection.transform(cls);
            InitializerActions.specialize(cls, context);
        }
        ServiceClassLibrary.charsets(cls);
        if (managed != null) {
            ServiceClassLibrary.specialize(cls, context);
            managed.transform(cls, context);
        }
        addClassLoaderLookup(cls);
        addRuntimeHeapLimit(cls, context);
        StandardTimerMethods.transform(cls, context);
        normalizeOwnedConcurrentReferences(cls);
        normalizeOwnedTimerReferences(cls);
        TimeUnitMethods.transform(cls, context);
        ThrowableInitialization.transform(cls);
        BoundedMathInitialization.transform(cls);
        MonitorContinuations.transform(cls);
        SleepContinuations.transform(cls);
        WaitContinuations.transform(cls);
        EventQueueHeapMethods.transform(cls, context);
        boolean thread = cls.getName().equals("java.lang.Thread");
        lowerThreadLifetime(cls);
        boolean monotonic = thread || cls.getName().equals("java.lang.Object")
            || cls.getName().equals("org.teavm.runtime.EventQueue");
        for (var method : cls.getMethods()) {
            var program = method.getProgram();
            if (program == null || program.basicBlockCount() == 0) continue;
            SynchronizedMethods.lower(cls.getName(), method);
            if (thread) threadMethod(method, program);
            if (monotonic) {
                boolean queuePump = cls.getName().equals("org.teavm.runtime.EventQueue")
                    && method.getDescriptor().equals(new MethodDescriptor("processSingle", ValueType.LONG));
                if (queuePump) verifyQueueClock(program);
                for (var block : program.getBasicBlocks()) for (Instruction instruction : block) {
                    if (instruction instanceof InvokeInstruction invoke
                            && invoke.getMethod().getClassName().equals("java.lang.System")
                            && invoke.getMethod().getName().equals("currentTimeMillis")) {
                        invoke.setMethod(new MethodReference(RUNTIME,
                            queuePump ? "queueMonotonicMillis" : "monotonicMillis", ValueType.LONG));
                    }
                }
            }
            if (!applicationClasses.contains(cls.getName()) || method.getName().equals("<clinit>")
                    || cls.getAnnotations().get("org.teavm.interop.Unmanaged") != null
                    || method.getAnnotations().get("org.teavm.interop.Unmanaged") != null) continue;
            var graph = ProgramUtils.buildControlFlowGraph(program);
            var loops = new LoopGraph(graph);
            var headers = new HashSet<Integer>();
            for (int index = 0; index < loops.size(); index++) {
                var loop = loops.loopAt(index);
                if (loop != null) headers.add(loop.getHead());
                // The pinned LoopGraph omits an edge from a block to itself.
                // Preserve its reachability boundary and deduplicate headers.
                if (loops.indexAt(index) >= 0) {
                    for (int successor : graph.outgoingEdges(index)) {
                        if (successor == index) headers.add(index);
                    }
                }
            }
            for (int index : headers) {
                var first = program.basicBlockAt(index).getFirstInstruction();
                if (first != null) first.insertPrevious(call("checkpoint", ValueType.VOID));
            }
        }
    }

    private static void verifyQueueClock(Program program) {
        var clocks = new java.util.ArrayList<InvokeInstruction>();
        for (var block : program.getBasicBlocks()) for (var instruction : block) {
            if (instruction instanceof InvokeInstruction invoke
                    && invoke.getMethod().equals(new MethodReference("java.lang.System", "currentTimeMillis", ValueType.LONG)))
                clocks.add(invoke);
        }
        if (clocks.size() != 2) throw new IllegalStateException("unreviewed-maintained-queue-clock");
        var first = aliases(program, clocks.get(0).getReceiver());
        var second = aliases(program, clocks.get(1).getReceiver());
        int delays = 0;
        int comparisons = 0;
        for (var block : program.getBasicBlocks()) for (var instruction : block) {
            if (!(instruction instanceof BinaryInstruction binary)
                    || binary.getOperandType() != NumericOperandType.LONG) continue;
            if (binary.getOperation() == BinaryOperation.SUBTRACT && first.contains(binary.getSecondOperand())) delays++;
            if ((binary.getOperation() == BinaryOperation.COMPARE_GREATER || binary.getOperation() == BinaryOperation.COMPARE_LESS)
                    && second.contains(binary.getSecondOperand())) comparisons++;
        }
        if (delays != 2 || comparisons != 1) throw new IllegalStateException("unreviewed-maintained-queue-delay");
    }

    private static Set<Variable> aliases(Program program, Variable original) {
        var values = new HashSet<Variable>();
        values.add(original);
        boolean changed;
        do {
            changed = false;
            for (var block : program.getBasicBlocks()) for (var instruction : block) {
                if (instruction instanceof AssignInstruction assign && values.contains(assign.getAssignee()))
                    changed |= values.add(assign.getReceiver());
            }
        } while (changed);
        return values;
    }

    private static boolean privateConcurrentHelper(String suffix) {
        // Generated callback classes belong to the actual TeaVM caller. Only
        // these declared CompletableFuture helpers retain the SDK identity.
        if (suffix.contains("$lambda$")) return false;
        return suffix.equals("ManagedExecutor") || suffix.startsWith("ManagedExecutor$")
            || suffix.startsWith("ScheduledThreadPoolExecutor$")
            || suffix.startsWith("AbstractExecutorService$") || suffix.startsWith("Executors$")
            || suffix.startsWith("TimeUnit$") || suffix.equals("CompletableFuture$Action")
            || suffix.equals("CompletableFuture$Aggregate") || suffix.equals("CompletableFuture$DefaultExecutor")
            || suffix.equals("CompletableFuture$DeadlineCompletion") || suffix.equals("CompletableFuture$DelayedExecutor")
            || suffix.equals("CompletableFuture$TaskSubmitter");
    }

    private static String concurrentReference(String name) {
        String standard = RuntimeSubstitution.STANDARD;
        String sdk = RuntimeSubstitution.SDK;
        if (name.startsWith(standard)) {
            String suffix = name.substring(standard.length());
            if (privateConcurrentHelper(suffix)) return sdk + suffix;
        } else if (name.startsWith(sdk)) {
            String suffix = name.substring(sdk.length());
            if (RuntimeSubstitution.API.contains(suffix)) return standard + suffix;
        }
        return name;
    }

    private static void normalizeOwnedConcurrentReferences(ClassHolder cls) {
        String name = cls.getName();
        boolean api = name.startsWith(RuntimeSubstitution.STANDARD)
            && RuntimeSubstitution.API.contains(name.substring(RuntimeSubstitution.STANDARD.length()));
        boolean helper = name.startsWith(RuntimeSubstitution.SDK)
            && privateConcurrentHelper(name.substring(RuntimeSubstitution.SDK.length()));
        if (!api && !helper) return;
        // Package substitution can give the same SDK type two class identities.
        // Normalize only trusted API bodies and their private implementation;
        // captured application/library bytecode retains its standard symbols.
        ClassHolder normalized = new ClassRefsRenamer(new ReferenceCache(), RuntimePlugin::concurrentReference).rename(cls);
        if (normalized != cls) throw new IllegalStateException("unexpected-owned-runtime-class-alias");
    }

    private static String timerReference(String name) {
        if (name.equals("java.util.Timer$Entry")) return "dev.latent.guest.runtime.util.Timer$Entry";
        if (name.equals("java.util.Timer$Worker")) return "dev.latent.guest.runtime.util.Timer$Worker";
        for (String api : new String[] {"Timer", "TimerTask"})
            if (name.equals("dev.latent.guest.runtime.util." + api)) return "java.util." + api;
        return name;
    }

    private static void normalizeOwnedTimerReferences(ClassHolder cls) {
        String name = cls.getName();
        if (!name.equals("java.util.Timer") && !name.equals("java.util.TimerTask")
                && !name.equals("dev.latent.guest.runtime.util.Timer$Entry")
                && !name.equals("dev.latent.guest.runtime.util.Timer$Worker")) return;
        ClassHolder normalized = new ClassRefsRenamer(new ReferenceCache(), RuntimePlugin::timerReference).rename(cls);
        if (normalized != cls) throw new IllegalStateException("unexpected-owned-timer-class-alias");
    }

    static void lowerThreadLifetime(ClassHolder cls) {
        if (cls.getName().equals("java.lang.Thread")) {
            var alive = cls.getField("alive");
            if (alive == null || !ValueType.BOOLEAN.equals(alive.getType()))
                throw new IllegalStateException("unreviewed-maintained-thread-lifetime-field");
        }
        if (!cls.getName().equals(RUNTIME)) return;
        var method = cls.getMethod(new MethodDescriptor("unfinishedLifetime",
            ValueType.object("java.lang.Thread"), ValueType.BOOLEAN));
        if (method == null) throw new IllegalStateException("missing-maintained-thread-lifetime-query");

        // TeaVM 0.15 sets alive in its shared constructor and clears it in
        // runThread's finally. A live map entry still prevents two starts.
        var program = new Program();
        program.createVariable(); // Static receiver slot.
        var thread = program.createVariable();
        var result = program.createVariable();
        var block = program.createBasicBlock();
        var get = new GetFieldInstruction();
        get.setField(new FieldReference("java.lang.Thread", "alive"));
        get.setFieldType(ValueType.BOOLEAN);
        get.setInstance(thread);
        get.setReceiver(result);
        block.add(get);
        var exit = new ExitInstruction();
        exit.setValueToReturn(result);
        block.add(exit);
        method.setProgram(program);
    }

    static void threadMethod(MethodHolder method, Program program) {
        if (method.getName().equals("start") && method.parameterCount() == 0) {
            var admission = call("starting", ValueType.object("java.lang.Thread"), ValueType.VOID);
            admission.setArguments(program.variableAt(0));
            program.basicBlockAt(0).getFirstInstruction().insertPrevious(admission);
        } else if (method.getName().equals("runThread") && method.parameterCount() == 0) {
            for (var block : program.getBasicBlocks()) for (Instruction instruction : block) {
                if (instruction instanceof ExitInstruction) {
                    var completion = call("finished", ValueType.object("java.lang.Thread"), ValueType.VOID);
                    completion.setArguments(program.variableAt(0));
                    instruction.insertPrevious(completion);
                }
            }
        } else if (method.getDescriptor().equals(new MethodDescriptor("isAlive", ValueType.BOOLEAN))) {
            var replacement = new Program();
            var self = replacement.createVariable();
            var result = replacement.createVariable();
            var block = replacement.createBasicBlock();
            var alive = call("alive", ValueType.object("java.lang.Thread"), ValueType.BOOLEAN);
            alive.setArguments(self);
            alive.setReceiver(result);
            block.add(alive);
            var exit = new ExitInstruction();
            exit.setValueToReturn(result);
            block.add(exit);
            method.setProgram(replacement);
        } else if (method.getDescriptor().equals(new MethodDescriptor("join", ValueType.LONG, ValueType.INTEGER, ValueType.VOID))) {
            var replacement = new Program();
            var self = replacement.createVariable();
            var millis = replacement.createVariable();
            var nanos = replacement.createVariable();
            var block = ContinuationProgram.body(replacement);
            var join = call("join", ValueType.object("java.lang.Thread"), ValueType.LONG, ValueType.INTEGER, ValueType.VOID);
            join.setArguments(self, millis, nanos);
            block.add(join);
            block.add(new ExitInstruction());
            method.setProgram(replacement);
        }
    }
}
