package dev.latent.guest.facilities.compiler;

import org.teavm.model.AccessLevel;
import org.teavm.model.ClassHolder;
import org.teavm.model.ClassHolderTransformer;
import org.teavm.model.ClassHolderTransformerContext;
import org.teavm.model.ElementModifier;
import org.teavm.model.MethodDescriptor;
import org.teavm.model.MethodHolder;
import org.teavm.model.MethodReference;
import org.teavm.model.ValueType;
import org.teavm.model.instructions.ConstructInstruction;
import org.teavm.model.instructions.InvokeInstruction;
import org.teavm.model.util.ModelUtils;
import org.teavm.vm.spi.TeaVMHost;
import org.teavm.vm.spi.TeaVMPlugin;

/** Replace the pinned class library's empty manager with the Java 25 API contract. */
public final class Java25SecurityManagerPlugin implements TeaVMPlugin, ClassHolderTransformer {
    private static final String MANAGER = "java.lang.SecurityManager";
    private static final String TEMPLATE = "dev.latent.guest.facilities.Java25SecurityManager";
    private static final ValueType MANAGER_TYPE = ValueType.object(MANAGER);
    private static final MethodDescriptor GET = new MethodDescriptor("getSecurityManager", MANAGER_TYPE);
    private static final MethodDescriptor SET = new MethodDescriptor("setSecurityManager", MANAGER_TYPE, ValueType.VOID);
    private static final MethodDescriptor CHECK = new MethodDescriptor("checkPackageAccess",
        ValueType.object("java.lang.String"), ValueType.VOID);
    private static final MethodDescriptor FACTORY = new MethodDescriptor("checkSetFactory", ValueType.VOID);
    private static final MethodDescriptor INIT = new MethodDescriptor("<init>", ValueType.VOID);

    @Override public void install(TeaVMHost host) { host.add(this); }

    @Override public void transformClass(ClassHolder cls, ClassHolderTransformerContext context) {
        if (cls.getName().equals(MANAGER)) {
            if (!"java.lang.Object".equals(cls.getParent()) || !cls.getFields().isEmpty()
                    || cls.getMethods().size() != 1 || cls.getMethod(INIT) == null) throw changed();
            for (var descriptor : new MethodDescriptor[] { CHECK, FACTORY }) {
                var check = copy(context, descriptor);
                check.getModifiers().remove(ElementModifier.STATIC);
                cls.addMethod(check);
            }
        } else if (cls.getName().equals("java.lang.System")) {
            var getter = cls.getMethod(GET);
            if (getter == null || getter.getLevel() != AccessLevel.PUBLIC || getter.getProgram() == null
                    || !getter.getModifiers().contains(ElementModifier.STATIC) || cls.getMethod(SET) != null)
                throw changed();
            int allocations = 0;
            int constructors = 0;
            for (var block : getter.getProgram().getBasicBlocks()) for (var instruction : block) {
                if (instruction instanceof ConstructInstruction allocation) {
                    if (!MANAGER.equals(allocation.getType())) throw changed();
                    allocations++;
                } else if (instruction instanceof InvokeInstruction call) {
                    if (!new MethodReference(MANAGER, INIT).equals(call.getMethod())) throw changed();
                    constructors++;
                }
            }
            if (allocations != 1 || constructors != 1) throw changed();
            getter.setProgram(copy(context, GET).getProgram());
            cls.addMethod(copy(context, SET));
        }
    }

    private static MethodHolder copy(ClassHolderTransformerContext context, MethodDescriptor descriptor) {
        var template = context.getHierarchy().getClassSource().get(TEMPLATE);
        if (template == null) throw changed();
        var method = template.getMethod(descriptor);
        if (method == null || method.getProgram() == null
                || !method.hasModifier(ElementModifier.STATIC)) throw changed();
        var copy = ModelUtils.copyMethod(method);
        copy.setLevel(AccessLevel.PUBLIC);
        return copy;
    }

    private static IllegalStateException changed() {
        return new IllegalStateException("unreviewed-java25-security-manager-layout");
    }
}
