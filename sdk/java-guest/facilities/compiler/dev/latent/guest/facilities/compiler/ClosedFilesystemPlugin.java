package dev.latent.guest.facilities.compiler;

import java.util.List;
import org.teavm.model.*;
import org.teavm.model.instructions.*;
import org.teavm.vm.spi.TeaVMHost;
import org.teavm.vm.spi.TeaVMPlugin;

/** Closed WASI target metadata and catchable refusal beneath unchanged java.io. */
public final class ClosedFilesystemPlugin implements TeaVMPlugin, ClassHolderTransformer {
    private static final String OWNER = "org.teavm.backend.c.runtime.fs.CFileSystem";
    private static final MethodDescriptor USER = new MethodDescriptor("getUserDir", ValueType.object("java.lang.String"));
    private static final MethodDescriptor FILE = new MethodDescriptor("getFile", ValueType.object("java.lang.String"),
        ValueType.object("org.teavm.runtime.fs.VirtualFile"));
    private static final MethodDescriptor WINDOWS = new MethodDescriptor("isWindows", ValueType.BOOLEAN);

    @Override public void install(TeaVMHost host) { host.add(this); }

    @Override public void transformClass(ClassHolder cls, ClassHolderTransformerContext context) {
        if (cls.getName().equals("java.lang.System")) {
            selectDirectoryProperties(cls);
            return;
        }
        if (!cls.getName().equals(OWNER)) return;
        if (!cls.getParent().equals("java.lang.Object") || cls.getMethods().size() != 34
                || !List.copyOf(cls.getInterfaces()).equals(List.of("org.teavm.runtime.fs.VirtualFileSystem"))
                || cls.getFields().size() != 2 || cls.getField("cache") == null
                || !cls.getField("cache").getType().equals(ValueType.object("java.util.Map"))
                || cls.getField("referenceQueue") == null
                || !cls.getField("referenceQueue").getType().equals(ValueType.object("java.lang.ref.ReferenceQueue")))
            throw changed();
        // Validate every selected original before publishing any new body. The
        // captured compiler lock authenticates the complete original core JAR.
        checked(cls, USER, new MethodReference(OWNER, "workDirectory",
            ValueType.object("org.teavm.interop.Address"), ValueType.INTEGER));
        checked(cls, FILE, new MethodReference(OWNER, "getByPath", ValueType.object("java.lang.String"),
            ValueType.object("org.teavm.backend.c.runtime.fs.CVirtualFile")));
        checked(cls, WINDOWS, new MethodReference(OWNER, "isWindowsNative", ValueType.BOOLEAN));
        cls.getMethod(USER).setProgram(unsupported(0));
        cls.getMethod(FILE).setProgram(unsupported(1));
        var program = new Program();
        program.createVariable();
        var result = program.createVariable();
        var block = program.createBasicBlock();
        var constant = new IntegerConstantInstruction();
        constant.setReceiver(result);
        constant.setConstant(0); // The maintained WASI target has POSIX path syntax.
        block.add(constant);
        var exit = new ExitInstruction();
        exit.setValueToReturn(result);
        block.add(exit);
        cls.getMethod(WINDOWS).setProgram(program);
    }

    // Reading a system property must not consult the host for a home or temporary
    // directory. The pinned classlib already supplies literals for isolated targets.
    private static void selectDirectoryProperties(ClassHolder cls) {
        var temp = directoryGetter(cls, "getTempDir", "tempDirectory", "/tmp");
        var home = directoryGetter(cls, "getHomeDir", "homeDirectory", "/");
        SystemPropertyTable.transform(cls);
        temp.setProgram(literal("/tmp"));
        home.setProgram(literal("/"));
    }

    private static MethodHolder directoryGetter(ClassHolder cls, String name, String nativeName, String fallback) {
        var string = ValueType.object("java.lang.String");
        var getter = cls.getMethod(new MethodDescriptor(name, string));
        if (getter == null || !getter.getModifiers().contains(ElementModifier.STATIC)
                || getter.getProgram() == null) throw changed();
        var address = ValueType.object("org.teavm.interop.Address");
        var fs = ValueType.object("org.teavm.runtime.fs.VirtualFileSystem");
        var detector = new MethodReference("org.teavm.classlib.PlatformDetector", "isC", ValueType.BOOLEAN);
        var originalCalls = new java.util.ArrayList<>(List.of(
            new MethodReference("org.teavm.interop.Address", "sizeOf", ValueType.INTEGER),
            new MethodReference("org.teavm.backend.c.runtime.Memory", "malloc", ValueType.INTEGER, address),
            new MethodReference(OWNER, nativeName, address, ValueType.INTEGER),
            new MethodReference("org.teavm.runtime.fs.VirtualFileSystemProvider", "getInstance", fs),
            new MethodReference("java.lang.System", "toJavaString", address, ValueType.INTEGER, string),
            new MethodReference("org.teavm.runtime.fs.VirtualFileSystem", "canonicalize", string, string)));
        boolean testsPlatform = false;
        int targetLiterals = 0;
        for (var block : getter.getProgram().getBasicBlocks()) for (var instruction : block) {
            if (instruction instanceof InvokeInstruction call) {
                if (call.getMethod().equals(detector) && !testsPlatform) testsPlatform = true;
                else if (!originalCalls.remove(call.getMethod())) throw changed();
            } else if (instruction instanceof StringConstantInstruction value) {
                if (!fallback.equals(value.getConstant())) throw changed();
                targetLiterals++;
            }
        }
        // TeaVM's C target folds isC before loading this plugin. The classpath
        // model retains both arms. Both forms contain the same six C operations.
        if (!originalCalls.isEmpty() || targetLiterals != (testsPlatform ? 1 : 0)) throw changed();
        return getter;
    }

    private static Program literal(String value) {
        var program = new Program();
        program.createVariable();
        var result = program.createVariable();
        var block = program.createBasicBlock();
        var constant = new StringConstantInstruction();
        constant.setConstant(value);
        constant.setReceiver(result);
        block.add(constant);
        var exit = new ExitInstruction();
        exit.setValueToReturn(result);
        block.add(exit);
        return program;
    }

    private static void checked(ClassHolder cls, MethodDescriptor descriptor, MethodReference expected) {
        var method = cls.getMethod(descriptor);
        if (method == null || method.getProgram() == null || method.getModifiers().contains(ElementModifier.STATIC)
                || method.getModifiers().contains(ElementModifier.NATIVE)) throw changed();
        int nativeBoundary = 0;
        for (var block : method.getProgram().getBasicBlocks()) for (var instruction : block) {
            if (instruction instanceof InvokeInstruction call && call.getMethod().getClassName().equals(OWNER)) {
                if (!call.getMethod().equals(expected)) throw changed();
                nativeBoundary++;
            }
        }
        if (nativeBoundary != 1) throw changed();
    }

    private static Program unsupported(int parameters) {
        var program = new Program();
        for (int i = 0; i <= parameters; i++) program.createVariable();
        var exception = program.createVariable();
        var block = program.createBasicBlock();
        var create = new ConstructInstruction();
        create.setType("java.lang.UnsupportedOperationException");
        create.setReceiver(exception);
        block.add(create);
        var initialize = new InvokeInstruction();
        initialize.setType(InvocationType.SPECIAL);
        initialize.setMethod(new MethodReference("java.lang.UnsupportedOperationException", "<init>", ValueType.VOID));
        initialize.setInstance(exception);
        block.add(initialize);
        var raise = new RaiseInstruction();
        raise.setException(exception);
        block.add(raise);
        return program;
    }

    private static IllegalStateException changed() {
        return new IllegalStateException("unreviewed-maintained-closed-filesystem-layout");
    }
}
