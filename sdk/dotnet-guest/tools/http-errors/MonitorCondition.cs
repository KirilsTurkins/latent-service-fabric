using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Reflection.PortableExecutable;
using System.Security.Cryptography;

// Keep the condition's own wait queue, signal selection, recursive lock release
// and reacquisition finally. Only the waiter's physical event and wait edge vary.
internal static class MonitorCondition
{
    private static void Check(bool condition)
    {
        if (!condition) throw new InvalidDataException("monitor-condition-original-shape");
    }

    private static void InsertBefore(ILProcessor il, Instruction anchor, params Instruction[] additions)
    {
        foreach (var instruction in additions) il.InsertBefore(anchor, instruction);
    }

    private static void SelectEvent(MethodDefinition method, MethodReference original,
        FieldDefinition native, FieldDefinition managed, MethodDefinition operation)
    {
        var call = method.Body.Instructions.Single(instruction => instruction.OpCode == OpCodes.Callvirt
            && instruction.Operand is MethodReference member && member.FullName == original.FullName);
        var field = call.Previous;
        while (field.OpCode != OpCodes.Ldfld || field.Operand is not FieldReference candidate
            || candidate.FullName != native.FullName)
        {
            field = field.Previous ?? throw new InvalidDataException("monitor-condition-event-receiver");
        }
        var il = method.Body.GetILProcessor();
        // Both arms start with the actual waiter. Preserve the native event and
        // all of its original arguments if this waiter has no managed signal.
        InsertBefore(il, field, il.Create(OpCodes.Dup), il.Create(OpCodes.Ldfld, managed),
            il.Create(OpCodes.Brfalse, field));
        if (original.Name == "WaitOneNoCheck")
        {
            Check(method.Name == "Wait" && operation.Name == "LsfWaitForMonitor"
                && call.Next.OpCode == OpCodes.Stloc_3);
            // The preserved condition performs timeout/lock validation before
            // queueing. The existing context-aware pump owns the real interval.
            InsertBefore(il, field, il.Create(OpCodes.Ldarg_1),
                il.Create(OpCodes.Call, operation), il.Create(OpCodes.Br, call.Next));
        }
        else
        {
            Check(operation.Name == original.Name && call.Next.OpCode == OpCodes.Pop);
            InsertBefore(il, field, il.Create(OpCodes.Ldfld, managed), il.Create(OpCodes.Callvirt, operation),
                il.Create(OpCodes.Br, call.Next.Next));
        }
    }

    private static MethodDefinition BuildWait(ModuleDefinition module, TypeDefinition waiter, FieldDefinition gate,
        MethodDefinition aggregate, MethodDefinition eventContext)
    {
        var runtime = module.GetType("Lsf.CompilerOwned.ManagedWorkRuntime");
        var context = module.GetType("System.Threading.ExecutionContext");
        var callback = module.GetType("System.Threading.ContextCallback");
        var token = module.GetType("System.Threading.CancellationToken");
        var requested = new FieldDefinition("LsfMonitorTimeout", FieldAttributes.Assembly, module.TypeSystem.Int32);
        var outcome = new FieldDefinition("LsfMonitorObserved", FieldAttributes.Assembly, module.TypeSystem.Boolean);
        waiter.Fields.Add(requested);
        waiter.Fields.Add(outcome);

        // A nested dispatcher has its own waiter. Its timeout and observed result
        // stay on that waiter until RunInternal restores the suspended caller.
        var dispatch = new MethodDefinition("LsfDispatchMonitorWait", MethodAttributes.Private |
            MethodAttributes.Static | MethodAttributes.HideBySig, module.TypeSystem.Void);
        dispatch.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        runtime.Methods.Add(dispatch);
        var code = dispatch.Body.GetILProcessor();
        code.Emit(OpCodes.Ldarg_0);
        code.Emit(OpCodes.Castclass, waiter);
        code.Emit(OpCodes.Dup);
        code.Emit(OpCodes.Ldfld, gate);
        code.Emit(OpCodes.Ldarg_0);
        code.Emit(OpCodes.Castclass, waiter);
        code.Emit(OpCodes.Ldfld, requested);
        code.Emit(OpCodes.Call, token.Methods.Single(method => method.Name == "get_None"));
        code.Emit(OpCodes.Call, aggregate);
        code.Emit(OpCodes.Stfld, outcome);
        code.Emit(OpCodes.Ret);

        var wait = new MethodDefinition("LsfWaitForMonitor", MethodAttributes.Assembly |
            MethodAttributes.Static | MethodAttributes.HideBySig, module.TypeSystem.Boolean);
        wait.Parameters.Add(new ParameterDefinition(waiter));
        wait.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        runtime.Methods.Add(wait);
        code = wait.Body.GetILProcessor();
        var pending = code.Create(OpCodes.Ldarg_0);
        code.Emit(OpCodes.Ldarg_1);
        code.Emit(OpCodes.Brtrue, pending);
        code.Emit(OpCodes.Ldarg_0);
        code.Emit(OpCodes.Ldfld, gate);
        code.Emit(OpCodes.Callvirt, aggregate.DeclaringType.Methods.Single(method => method.Name == "get_IsSet"));
        code.Emit(OpCodes.Ret);
        code.Append(pending);
        code.Emit(OpCodes.Ldarg_1);
        code.Emit(OpCodes.Stfld, requested);
        code.Emit(OpCodes.Call, context.Methods.Single(method => method.Name == "CaptureForRestore"));
        code.Emit(OpCodes.Ldsfld, runtime.Fields.Single(field => field.Name == "current"));
        code.Emit(OpCodes.Call, eventContext);
        code.Emit(OpCodes.Ldnull);
        code.Emit(OpCodes.Ldftn, dispatch);
        code.Emit(OpCodes.Newobj, callback.Methods.Single(method => method.IsConstructor && !method.IsStatic));
        code.Emit(OpCodes.Ldarg_0);
        code.Emit(OpCodes.Call, context.Methods.Single(method => method.Name == "RunInternal"));
        code.Emit(OpCodes.Ldarg_0);
        code.Emit(OpCodes.Ldfld, outcome);
        code.Emit(OpCodes.Ret);
        return wait;
    }

    internal static (MethodDefinition[] Changed, object Receipt) Install(ModuleDefinition module,
        PEReader pe, MethodDefinition aggregate, MethodDefinition eventContext)
    {
        var condition = module.GetType("System.Threading.Condition");
        var waiter = condition.NestedTypes.Single(type => type.Name == "Waiter");
        var slim = module.GetType("System.Threading.ManualResetEventSlim");
        var wasi = module.GetType("System.OperatingSystem").Methods.Single(method => method.Name == "IsWasi");
        var get = condition.Methods.Single(method => method.Name == "GetWaiterForCurrentThread");
        var ctor = waiter.Methods.Single(method => method.IsConstructor && !method.IsStatic);
        var wait = condition.Methods.Single(method => method.Name == "Wait");
        var pulse = condition.Methods.Single(method => method.Name == "SignalOne");
        var natives = new[] {
            (Method: get, Size: 28, Digest: "ceea793be05815d685d768a551baaeae72f8b7b297b0bfb8459718f46b353ba6"),
            (Method: ctor, Size: 19, Digest: "0e0f0c75839e25267fa2a4c24a45bfd5158bd301bbc5eeeb43a74fe6f0fba631"),
            (Method: wait, Size: 158, Digest: "df50a90102cc8dc7607d7ca40489b6882373061e0d39495f45d6ab215aa760b4"),
            (Method: pulse, Size: 56, Digest: "d30fd3016e67686684930010dc18e09d519ca36f517043abcf71f4244c2e02fd"),
        };
        foreach (var (method, size, hash) in natives)
        {
            var bytes = System.Reflection.Metadata.PEReaderExtensions.GetMethodBody(pe, (int)method.RVA).GetILBytes();
            Check(bytes != null && bytes.Length == size && Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant() == hash);
        }

        var native = waiter.Fields.Single(field => field.Name == "ev"
            && field.FieldType.FullName == "System.Threading.AutoResetEvent");
        Check(waiter.Fields.All(field => field.Name != "LsfMonitorSignal"));
        var gate = new FieldDefinition("LsfMonitorSignal", FieldAttributes.Assembly | FieldAttributes.InitOnly, slim);
        waiter.Fields.Add(gate);

        // Physical managed threads are reused during nested dispatch. A single
        // cached waiter would splice two logical waits into the same queue node.
        var il = get.Body.GetILProcessor();
        var entry = get.Body.Instructions[0];
        InsertBefore(il, entry, il.Create(OpCodes.Call, wasi), il.Create(OpCodes.Brfalse, entry),
            il.Create(OpCodes.Newobj, ctor), il.Create(OpCodes.Ret));

        il = ctor.Body.GetILProcessor();
        entry = ctor.Body.Instructions[0];
        var baseCall = ctor.Body.Instructions.Single(instruction => instruction.OpCode == OpCodes.Call
            && instruction.Operand is MethodReference method && method.DeclaringType.FullName == "System.Object");
        Check(baseCall.Previous.OpCode == OpCodes.Ldarg_0);
        var slimCtor = slim.Methods.Single(method => method.IsConstructor && method.Parameters.Count == 1
            && method.Parameters[0].ParameterType.MetadataType == MetadataType.Boolean);
        InsertBefore(il, entry, il.Create(OpCodes.Call, wasi), il.Create(OpCodes.Brfalse, entry),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldc_I4_0), il.Create(OpCodes.Newobj, slimCtor),
            il.Create(OpCodes.Stfld, gate), il.Create(OpCodes.Br, baseCall.Previous));
        MethodReference Original(MethodDefinition owner, string name) =>
            owner.Body.Instructions.Where(instruction => instruction.OpCode == OpCodes.Callvirt)
                .Select(instruction => (MethodReference)instruction.Operand).Single(method => method.Name == name);
        var eventWait = BuildWait(module, waiter, gate, aggregate, eventContext);
        SelectEvent(wait, Original(wait, "WaitOneNoCheck"), native, gate, eventWait);
        foreach (var (owner, name) in new[] { (wait, "Reset"), (pulse, "Set") })
        {
            var operation = slim.Methods.Single(method => method.Name == name && method.Parameters.Count == 0);
            SelectEvent(owner, Original(owner, name), native, gate, operation);
        }
        var methods = natives.Select(item => item.Method).ToArray();
        return (methods, new {
            originalMethods = natives.Select(item => new { method = item.Method.FullName,
                ilBytes = item.Size, ilSha256 = "sha256:" + item.Digest }).ToArray(),
            rewrittenBodies = methods.ToDictionary(method => method.FullName, method => TaskWait.BodyIdentity(method)),
            signalField = gate.FullName, wait = eventWait.FullName,
            waitBody = TaskWait.BodyIdentity(eventWait),
            dispatchBody = TaskWait.BodyIdentity(eventWait.DeclaringType.Methods.Single(method => method.Name == "LsfDispatchMonitorWait")),
        });
    }
}
