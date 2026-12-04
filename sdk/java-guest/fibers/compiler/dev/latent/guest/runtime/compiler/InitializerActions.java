package dev.latent.guest.runtime.compiler;

import org.teavm.model.AccessLevel;
import org.teavm.model.ClassHierarchy;
import org.teavm.model.ClassHolder;
import org.teavm.model.ClassHolderTransformerContext;
import org.teavm.model.ElementModifier;
import org.teavm.model.MethodDescriptor;
import org.teavm.model.MethodReference;
import org.teavm.model.ValueType;
import org.teavm.model.instructions.ConstructInstruction;
import org.teavm.model.instructions.EmptyInstruction;
import org.teavm.model.instructions.ExitInstruction;
import org.teavm.model.instructions.InvocationType;
import org.teavm.model.instructions.InvokeInstruction;
import org.teavm.model.instructions.JumpInstruction;
import org.teavm.model.util.ProgramUtils;

/** Keep a statically constructed initializer action separate from unrelated managed callbacks. */
final class InitializerActions {
    private static final String CONTROLLER = "java.security.AccessController";
    private static final String ACTION = "java.security.PrivilegedAction";
    private static final MethodDescriptor INITIALIZE = new MethodDescriptor("<clinit>", ValueType.VOID);
    private static final MethodDescriptor CONSTRUCT = new MethodDescriptor("<init>", ValueType.VOID);
    private static final MethodDescriptor RUN = new MethodDescriptor("run", ValueType.object("java.lang.Object"));
    private static final MethodReference WRAPPER = new MethodReference(CONTROLLER, "doPrivileged",
            ValueType.object(ACTION), ValueType.object("java.lang.Object"));

    private InitializerActions() {}

    static void specialize(ClassHolder cls, ClassHolderTransformerContext context) {
        var initializer = cls.getMethod(INITIALIZE);
        if (initializer == null || initializer.getProgram() == null || context == null) return;
        for (var block : initializer.getProgram().getBasicBlocks()) {
            for (var instruction : block) {
                if (!(instruction instanceof ConstructInstruction allocation)) continue;
                if (!(allocation.getNext() instanceof InvokeInstruction init)
                        || init.getType() != InvocationType.SPECIAL || init.getInstance() != allocation.getReceiver()
                        || !init.getArguments().isEmpty()
                        || !init.getMethod().equals(new MethodReference(allocation.getType(), CONSTRUCT))) continue;
                if (!(init.getNext() instanceof InvokeInstruction call) || !WRAPPER.equals(call.getMethod())
                        || call.getType() != InvocationType.SPECIAL || call.getInstance() != null
                        || call.getArguments().size() != 1 || call.getArguments().get(0) != allocation.getReceiver()) continue;

                var hierarchy = context.getHierarchy();
                var source = hierarchy.getClassSource();
                var target = source.resolveImplementation(allocation.getType(), RUN);
                if (target == null || target.getLevel() != AccessLevel.PUBLIC || target.hasModifier(ElementModifier.STATIC)
                        || target.hasModifier(ElementModifier.ABSTRACT) || !hierarchy.isSuperType(ACTION, allocation.getType(), false)
                        || !transparentForwarder(hierarchy)) continue;

                // Allocation, constructor, result, handler edges and source location remain in place.
                // A virtual interface call through the shared wrapper would merge all action families.
                call.setMethod(target.getReference());
                call.setInstance(allocation.getReceiver());
                call.setArguments();
            }
        }
    }

    private static boolean transparentForwarder(ClassHierarchy hierarchy) {
        var owner = hierarchy.getClassSource().get(CONTROLLER);
        if (owner == null || !"java.lang.Object".equals(owner.getParent()) || !owner.getFields().isEmpty()
                || owner.getMethod(INITIALIZE) != null) return false;
        var method = owner.getMethod(WRAPPER.getDescriptor());
        if (method == null || method.getLevel() != AccessLevel.PUBLIC || !method.hasModifier(ElementModifier.STATIC)
                || method.hasModifier(ElementModifier.SYNCHRONIZED)) return false;
        var original = method.getProgram();
        if (original == null || original.basicBlockCount() != 2 || original.variableCount() != 3
                || original.basicBlockAt(0).instructionCount() != 1 || original.basicBlockAt(1).instructionCount() != 3)
            return false;
        for (int index = 0; index < original.basicBlockCount(); index++) {
            var block = original.basicBlockAt(index);
            if (!block.readTryCatchBlocks().isEmpty() || !block.readPhis().isEmpty()
                    || block.getExceptionVariable() != null) return false;
        }
        var body = ProgramUtils.copy(original);
        var entry = body.basicBlockAt(0);
        var action = body.basicBlockAt(1);
        return entry.getFirstInstruction() instanceof JumpInstruction jump && jump.getTarget() == action
                && action.getFirstInstruction() instanceof EmptyInstruction
                && action.getFirstInstruction().getNext() instanceof InvokeInstruction run
                && run.getType() == InvocationType.VIRTUAL && run.getMethod().equals(new MethodReference(ACTION, RUN))
                && run.getInstance() == body.variableAt(1) && run.getArguments().isEmpty() && run.getReceiver() != null
                && action.getLastInstruction() instanceof ExitInstruction exit && exit.getValueToReturn() == run.getReceiver();
    }
}
