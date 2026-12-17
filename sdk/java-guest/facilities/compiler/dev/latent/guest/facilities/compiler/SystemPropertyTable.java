package dev.latent.guest.facilities.compiler;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.teavm.model.*;
import org.teavm.model.instructions.*;

/** Keep the original lazy WASI property defaults in Java's mutable, per-Store System table. */
final class SystemPropertyTable {
    private static final String SYSTEM = "java.lang.System";
    private static final String PROPERTIES = "java.util.Properties";
    private static final ValueType TABLE = ValueType.object(PROPERTIES);
    private static final ValueType OBJECT = ValueType.object("java.lang.Object");
    private static final FieldReference FIELD = new FieldReference(SYSTEM, "properties");
    private static final MethodReference INIT = new MethodReference(SYSTEM, "initPropertiesIfNeeded", ValueType.VOID);
    private static final MethodReference COPY = new MethodReference(SYSTEM, "copyProperties", TABLE, TABLE, ValueType.VOID);
    private static final MethodReference EMPTY = new MethodReference(PROPERTIES, "<init>", ValueType.VOID);
    private static final MethodReference DEFAULTS = new MethodReference(PROPERTIES, "<init>", TABLE, ValueType.VOID);
    private static final MethodReference PUT = new MethodReference(PROPERTIES, "put", OBJECT, OBJECT, OBJECT);

    private SystemPropertyTable() {}

    static void transform(ClassHolder cls) {
        var field = cls.getField(FIELD.getFieldName());
        var getter = cls.getMethod(new MethodDescriptor("getProperties", TABLE));
        var setter = cls.getMethod(new MethodDescriptor("setProperties", TABLE, ValueType.VOID));
        var init = cls.getMethod(INIT.getDescriptor());
        if (field == null || !field.getType().equals(TABLE) || !field.getModifiers().contains(ElementModifier.STATIC)
                || init == null || init.getProgram() == null) throw changed();
        authenticateAccessor(getter, true);
        authenticateAccessor(setter, false);
        publishInitialEntries(init.getProgram());
        getter.setProgram(accessor(true));
        setter.setProgram(accessor(false));
    }

    private static void authenticateAccessor(MethodHolder method, boolean get) {
        if (method == null || method.getLevel() != AccessLevel.PUBLIC || method.getProgram() == null
                || !method.getModifiers().contains(ElementModifier.STATIC)) throw changed();
        var calls = new ArrayList<>(get ? List.of(INIT, EMPTY, COPY) : List.of(INIT, COPY));
        int reads = 0;
        for (var block : method.getProgram().getBasicBlocks()) for (var instruction : block) {
            if (instruction instanceof InvokeInstruction call && !calls.remove(call.getMethod())) throw changed();
            if (instruction instanceof GetFieldInstruction read) {
                if (!read.getField().equals(FIELD) || read.getInstance() != null) throw changed();
                reads++;
            }
        }
        if (!calls.isEmpty() || reads != 1) throw changed();
    }

    private static Variable origin(Variable variable, Map<Variable, Variable> aliases) {
        for (int i = 0; i <= aliases.size(); i++) {
            var previous = aliases.get(variable);
            if (previous == null) return variable;
            variable = previous;
        }
        throw changed();
    }

    private static void publishInitialEntries(Program init) {
        var aliases = new HashMap<Variable, Variable>();
        var objects = new HashMap<Variable, ConstructInstruction>();
        var entries = new ArrayList<Variable>();
        InvokeInstruction empty = null;
        InvokeInstruction wrapper = null;
        PutFieldInstruction publication = null;
        for (var block : init.getBasicBlocks()) for (var instruction : block) {
            if (instruction instanceof AssignInstruction move) {
                if (aliases.put(move.getReceiver(), move.getAssignee()) != null) throw changed();
            } else if (instruction instanceof ConstructInstruction object && object.getType().equals(PROPERTIES)) {
                objects.put(object.getReceiver(), object);
            } else if (instruction instanceof InvokeInstruction call) {
                if (call.getMethod().equals(PUT)) entries.add(call.getInstance());
                if (call.getMethod().equals(EMPTY)) {
                    if (empty != null) throw changed();
                    empty = call;
                }
                if (call.getMethod().equals(DEFAULTS)) {
                    if (wrapper != null) throw changed();
                    wrapper = call;
                }
            } else if (instruction instanceof PutFieldInstruction put && put.getField().equals(FIELD)) {
                if (publication != null || put.getInstance() != null) throw changed();
                publication = put;
            }
        }
        if (objects.size() != 2 || entries.size() != 8 || empty == null || wrapper == null || publication == null)
            throw changed();
        var populated = origin(empty.getInstance(), aliases);
        var wrapped = origin(wrapper.getInstance(), aliases);
        if (populated == wrapped || !objects.containsKey(populated) || !objects.containsKey(wrapped)
                || origin(wrapper.getArguments().get(0), aliases) != populated
                || origin(publication.getValue(), aliases) != wrapped
                || entries.stream().anyMatch(receiver -> origin(receiver, aliases) != populated)) throw changed();
        // Keep the original eight assignments. Publish their table directly so
        // get(), remove() and iteration see the same entries as getProperty().
        var publish = new AssignInstruction();
        publish.setAssignee(populated);
        publish.setReceiver(wrapped);
        objects.get(wrapped).replace(publish);
        wrapper.delete();
    }

    private static Program accessor(boolean get) {
        var body = new Program();
        body.createVariable();
        var block = body.createBasicBlock();
        if (!get) {
            var write = new PutFieldInstruction();
            write.setField(FIELD);
            write.setFieldType(TABLE);
            write.setValue(body.createVariable());
            block.add(write);
        }
        var initialize = new InvokeInstruction();
        initialize.setType(InvocationType.SPECIAL);
        initialize.setMethod(INIT);
        block.add(initialize);
        var exit = new ExitInstruction();
        if (get) {
            var read = new GetFieldInstruction();
            read.setField(FIELD);
            read.setFieldType(TABLE);
            read.setReceiver(body.createVariable());
            block.add(read);
            exit.setValueToReturn(read.getReceiver());
        }
        block.add(exit);
        return body;
    }

    private static IllegalStateException changed() {
        return new IllegalStateException("unexpected-maintained-system-properties-layout");
    }
}
