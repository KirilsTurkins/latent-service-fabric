using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Security.Cryptography;
using System.Text.Json;

internal static class StandardSocket
{
    private const string Original = "6229c25341bef165bcb0123e4f6c9c46dd3694e875959a34459de993ac62c3b8";

    // WASI's normal libc can park these synchronous stream operations on the
    // canonical async stack. The original framework check equates blocking
    // support with OS threads. Every other socket API retains that check.
    private static readonly string[] Names = [
        "System.Net.Sockets.TcpClient::Connect(System.String,System.Int32)",
        "System.Net.Sockets.TcpClient::Connect(System.Net.IPAddress[],System.Int32)",
        "System.Net.Sockets.TcpClient::Connect(System.Net.IPAddress,System.Int32)",
        "System.Net.Sockets.TcpClient::Connect(System.Net.IPEndPoint)",
        "System.Net.Sockets.Socket::Connect(System.String,System.Int32)",
        "System.Net.Sockets.Socket::Connect(System.Net.IPAddress[],System.Int32)",
        "System.Net.Sockets.Socket::Connect(System.Net.IPAddress,System.Int32)",
        "System.Net.Sockets.Socket::Connect(System.Net.EndPoint)",
        "System.Net.Sockets.SocketAsyncContext::Connect(System.Memory`1<System.Byte>)",
        "System.Net.Sockets.SocketAsyncContext::PerformSyncOperation(System.Net.Sockets.SocketAsyncContext/OperationQueue`1<TOperation>&,TOperation,System.Int32,System.Int32)",
        "System.Net.Sockets.NetworkStream::Read(System.Byte[],System.Int32,System.Int32)",
        "System.Net.Sockets.NetworkStream::Write(System.Byte[],System.Int32,System.Int32)",
        "System.Net.Sockets.NetworkStream::Read(System.Span`1<System.Byte>)",
        "System.Net.Sockets.NetworkStream::ReadByte()",
        "System.Net.Sockets.NetworkStream::Write(System.ReadOnlySpan`1<System.Byte>)",
        "System.Net.Sockets.Socket::Receive(System.Span`1<System.Byte>,System.Net.Sockets.SocketFlags)",
        "System.Net.Sockets.Socket::Receive(System.Span`1<System.Byte>,System.Net.Sockets.SocketFlags,System.Net.Sockets.SocketError&)",
        "System.Net.Sockets.Socket::Send(System.ReadOnlySpan`1<System.Byte>,System.Net.Sockets.SocketFlags)",
        "System.Net.Sockets.Socket::Send(System.ReadOnlySpan`1<System.Byte>,System.Net.Sockets.SocketFlags,System.Net.Sockets.SocketError&)",
        "System.Net.Sockets.SocketAsyncContext::ReceiveFrom(System.Span`1<System.Byte>,System.Net.Sockets.SocketFlags&,System.Memory`1<System.Byte>,System.Int32&,System.Int32,System.Int32&)",
        "System.Net.Sockets.SocketAsyncContext::SendTo(System.ReadOnlySpan`1<System.Byte>,System.Net.Sockets.SocketFlags,System.Memory`1<System.Byte>,System.Int32,System.Int32&)",
    ];

    private static readonly string[] ManagedNames = [
        "System.Net.Sockets.Socket::Poll(System.Int32,System.Net.Sockets.SelectMode)",
        "System.Net.Sockets.Socket::Send(System.Byte[],System.Int32,System.Int32,System.Net.Sockets.SocketFlags)",
        "System.Net.Sockets.Socket::Send(System.Byte[],System.Int32,System.Int32,System.Net.Sockets.SocketFlags,System.Net.Sockets.SocketError&)",
        "System.Net.Sockets.Socket::Receive(System.Byte[],System.Int32,System.Int32,System.Net.Sockets.SocketFlags)",
        "System.Net.Sockets.Socket::Receive(System.Byte[],System.Int32,System.Int32,System.Net.Sockets.SocketFlags,System.Net.Sockets.SocketError&)",
    ];

    private static void SelectSocketArray(MethodDefinition method)
    {
        var original = method.Body.Instructions;
        var validate = original.Single(i => i.OpCode == OpCodes.Call && i.Operand is MethodReference m &&
            m.FullName == "System.Void System.Net.Sockets.Socket::ValidateBufferArguments(System.Byte[],System.Int32,System.Int32)");
        Require(validate.Previous.OpCode == OpCodes.Ldarg_3 && original.TakeWhile(i => i != validate).Any(i =>
            i.Operand is MethodReference m && m.Name == "ThrowIfDisposed") && method.Body.ExceptionHandlers.Count == 0);
        var span = "System." + (method.Name == "Send" ? "ReadOnlySpan" : "Span") + "`1<System.Byte>";
        var makeSpan = method.Module.GetMemberReferences().OfType<MethodReference>().Single(m =>
            m.FullName == "System.Void " + span + "::.ctor(!0[],System.Int32,System.Int32)");
        var transfer = method.DeclaringType.Methods.Single(m => m.Name == method.Name && m.Parameters.Count == 3 &&
            m.Parameters[0].ParameterType.FullName == span && m.Parameters[2].ParameterType.FullName ==
                "System.Net.Sockets.SocketError&");
        // Preserve the framework's disposal and buffer checks in their original
        // order. Its existing span overload owns polling, partial transfers,
        // status updates and SocketError translation on this platform.
        var il = method.Body.GetILProcessor();
        while (validate.Next is not null) il.Remove(validate.Next);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Ldarg_2);
        il.Emit(OpCodes.Ldarg_3);
        il.Emit(OpCodes.Newobj, makeSpan);
        il.Emit(OpCodes.Ldarg, method.Parameters[3]);
        il.Emit(OpCodes.Ldarg, method.Parameters[4]);
        il.Emit(OpCodes.Call, transfer);
        il.Emit(OpCodes.Ret);
    }

    // Keep the framework's argument, disposal, access and exception handling.
    // Only the socket call inside its existing try block needs the WASI span path.
    private static void SelectArrayTransfer(MethodDefinition method)
    {
        bool sending = method.Name == "Write";
        string transfer = sending ? "Send" : "Receive";
        string span = "System." + (sending ? "ReadOnlySpan" : "Span") + "`1<System.Byte>";
        var socket = method.Module.GetType("System.Net.Sockets.Socket");
        var target = socket.Methods.Single(m => m.Name == transfer && m.Parameters.Count == 2 &&
            m.Parameters[0].ParameterType.FullName == span &&
            m.Parameters[1].ParameterType.FullName == "System.Net.Sockets.SocketFlags");
        var constructor = method.Module.GetMemberReferences().OfType<MethodReference>().Single(m =>
            m.FullName == "System.Void " + span + "::.ctor(!0[],System.Int32,System.Int32)");
        var call = method.Body.Instructions.Single(i => i.OpCode == OpCodes.Callvirt &&
            i.Operand is MethodReference m && m.FullName == "System.Int32 System.Net.Sockets.Socket::" +
                transfer + "(System.Byte[],System.Int32,System.Int32,System.Net.Sockets.SocketFlags)");
        var flags = call.Previous;
        Require(flags.OpCode == OpCodes.Ldc_I4_0 && flags.Previous.OpCode == OpCodes.Ldarg_3 &&
            flags.Previous.Previous.OpCode == OpCodes.Ldarg_2 &&
            flags.Previous.Previous.Previous.OpCode == OpCodes.Ldarg_1 &&
            method.Body.Instructions.Any(i => i.Operand is MethodReference m &&
                m.FullName == "System.Void System.IO.Stream::ValidateBufferArguments(System.Byte[],System.Int32,System.Int32)"));
        var il = method.Body.GetILProcessor();
        il.InsertBefore(flags, il.Create(OpCodes.Newobj, constructor));
        call.Operand = target;
    }

    private static void Require(bool condition)
    {
        if (!condition) throw new InvalidDataException("dotnet-standard-socket-framework-shape");
    }

    private static string Digest(string path) =>
        "sha256:" + Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();

    private static Dictionary<string, string> Bodies(ModuleDefinition module) =>
        module.GetTypes().SelectMany(t => t.Methods)
            .ToDictionary(m => m.FullName, m => TaskWait.BodyIdentity(m), StringComparer.Ordinal);

    private static void InstallStreamWait(MethodDefinition method)
    {
        // Only these synchronous operations own their original buffer or connect attempt
        // on this canonical stack. Other operation types keep the platform refusal.
        var module = method.Module;
        var context = method.DeclaringType;
        var operation = context.NestedTypes.Single(t => t.Name == "AsyncOperation");
        var handle = context.Fields.Single(f => f.Name == "_socket");
        var status = operation.Fields.Single(f => f.Name == "ErrorCode");
        var complete = operation.Methods.Single(m => m.Name == "TryComplete");
        var sys = module.GetTypes().Single(t => t.FullName == "Interop/Sys");
        var poll = sys.Methods.Single(m => m.Name == "Poll" && m.Parameters[0].ParameterType.FullName ==
            "System.Runtime.InteropServices.SafeHandle" && m.Parameters.Count == 4);
        var mapError = module.GetType("System.Net.Sockets.SocketPal").Methods.Single(m => m.Name == "GetSocketErrorForErrorCode");
        var ticks = module.GetMemberReferences().OfType<MethodReference>().Single(m =>
            m.FullName == "System.Int64 System.Environment::get_TickCount64()");
        var original = method.Body.Instructions;
        Require(method.GenericParameters.Count == 1 && method.Parameters[2].Name == "timeout" &&
            original.Any(i => i.Operand is MethodReference m && m.Name == "ProcessQueuedOperation"));
        var unsupported = (MethodReference)original[2].Operand;
        var body = new MethodBody(method) { InitLocals = true, MaxStackSize = 4 };
        method.Body = body;
        VariableDefinition Local(TypeReference type)
        {
            var local = new VariableDefinition(type);
            body.Variables.Add(local);
            return local;
        }
        var pending = Local(operation);
        var events = Local(poll.Parameters[1].ParameterType);
        var observed = Local(poll.Parameters[1].ParameterType);
        var failure = Local(poll.ReturnType);
        var remaining = Local(module.TypeSystem.Int32);
        var deadline = Local(module.TypeSystem.Int64);
        var timeLeft = Local(module.TypeSystem.Int64);
        var il = body.GetILProcessor();
        var write = il.Create(OpCodes.Ldc_I4_4); // POLLOUT
        var selected = il.Create(OpCodes.Stloc, events);
        var wait = il.Create(OpCodes.Ldarg_0);
        var delivered = il.Create(OpCodes.Ldloc, observed);
        var expired = il.Create(OpCodes.Ldloc, pending);
        var finished = il.Create(OpCodes.Ret);

        il.Emit(OpCodes.Ldarg_2);
        il.Emit(OpCodes.Box, method.GenericParameters[0]);
        il.Emit(OpCodes.Castclass, operation);
        il.Emit(OpCodes.Stloc, pending);
        foreach (var name in new[] { "ConnectOperation", "BufferPtrSendOperation" })
        {
            il.Emit(OpCodes.Ldloc, pending);
            il.Emit(OpCodes.Isinst, context.NestedTypes.Single(t => t.Name == name));
            il.Emit(OpCodes.Brtrue, write);
        }
        il.Emit(OpCodes.Ldloc, pending);
        il.Emit(OpCodes.Isinst, context.NestedTypes.Single(t => t.Name == "BufferPtrReceiveOperation"));
        var read = il.Create(OpCodes.Ldc_I4_1); // POLLIN
        il.Emit(OpCodes.Brtrue, read);
        il.Emit(OpCodes.Newobj, unsupported);
        il.Emit(OpCodes.Throw);
        il.Append(read);
        il.Emit(OpCodes.Br, selected);
        il.Append(write);
        il.Append(selected);

        // A finite timeout is measured once, so a partial send or spurious wake
        // cannot extend the caller's wait. Poll always retains the original handle.
        il.Emit(OpCodes.Ldarg_3);
        il.Emit(OpCodes.Stloc, remaining);
        il.Emit(OpCodes.Ldloc, remaining);
        il.Emit(OpCodes.Ldc_I4_0);
        il.Emit(OpCodes.Blt, wait);
        il.Emit(OpCodes.Call, ticks);
        il.Emit(OpCodes.Ldloc, remaining);
        il.Emit(OpCodes.Conv_I8);
        il.Emit(OpCodes.Add);
        il.Emit(OpCodes.Stloc, deadline);
        il.Append(wait);
        il.Emit(OpCodes.Ldfld, handle);
        il.Emit(OpCodes.Ldloc, events);
        il.Emit(OpCodes.Ldloc, remaining);
        il.Emit(OpCodes.Ldloca, observed);
        il.Emit(OpCodes.Call, poll);
        il.Emit(OpCodes.Stloc, failure);
        il.Emit(OpCodes.Ldloc, failure);
        il.Emit(OpCodes.Brfalse, delivered);
        il.Emit(OpCodes.Ldloc, pending);
        il.Emit(OpCodes.Ldloc, failure);
        il.Emit(OpCodes.Call, mapError);
        il.Emit(OpCodes.Stfld, status);
        il.Emit(OpCodes.Ret);
        il.Append(delivered);
        il.Emit(OpCodes.Brfalse, expired);
        il.Emit(OpCodes.Ldloc, pending);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Callvirt, complete);
        il.Emit(OpCodes.Brtrue, finished); // Completed or cancelled by the original operation.
        il.Emit(OpCodes.Ldarg_3);
        il.Emit(OpCodes.Ldc_I4_0);
        il.Emit(OpCodes.Blt, wait);
        il.Emit(OpCodes.Ldloc, deadline);
        il.Emit(OpCodes.Call, ticks);
        il.Emit(OpCodes.Sub);
        il.Emit(OpCodes.Stloc, timeLeft);
        il.Emit(OpCodes.Ldloc, timeLeft);
        il.Emit(OpCodes.Ldc_I4_0);
        il.Emit(OpCodes.Conv_I8);
        il.Emit(OpCodes.Ble, expired);
        il.Emit(OpCodes.Ldloc, timeLeft);
        il.Emit(OpCodes.Conv_I4);
        il.Emit(OpCodes.Stloc, remaining);
        il.Emit(OpCodes.Br, wait);
        il.Append(expired);
        il.Emit(OpCodes.Ldc_I4, 10060); // SocketError.TimedOut
        il.Emit(OpCodes.Stfld, status);
        il.Append(finished);
    }

    private static void SelectConnectedReceive(MethodDefinition method)
    {
        // With no address, message flags or scatter/gather input this is recv().
        // WASI libc refuses recvmsg() with a non-null name on connected TCP.
        var pal = method.DeclaringType;
        var direct = pal.Methods.Single(m => m.Name == "TryCompleteReceive" && m.Parameters.Count == 5 &&
            m.Parameters[1].ParameterType.FullName == "System.Span`1<System.Byte>");
        var original = method.Body.Instructions[0];
        Require(method.Parameters.Count == 9 && method.Parameters[2].Name == "buffers" &&
            method.Parameters[4].Name == "socketAddress" &&
            method.Parameters[6].Name == "bytesReceived" && method.Parameters[7].Name == "receivedFlags");
        var length = (MethodReference)method.Body.Instructions.First(i =>
            i.Operand is MethodReference called && called.Name == "get_Length" &&
            called.DeclaringType.FullName == "System.Span`1<System.Byte>").Operand;
        var il = method.Body.GetILProcessor();
        void Add(Instruction instruction) => il.InsertBefore(original, instruction);
        Add(il.Create(OpCodes.Ldarg_2));
        Add(il.Create(OpCodes.Brtrue, original));
        Add(il.Create(OpCodes.Ldarg_3));
        Add(il.Create(OpCodes.Brtrue, original));
        Add(il.Create(OpCodes.Ldarga, method.Parameters[4]));
        Add(il.Create(OpCodes.Call, length));
        Add(il.Create(OpCodes.Brtrue, original));
        Add(il.Create(OpCodes.Ldarg, method.Parameters[5]));
        Add(il.Create(OpCodes.Ldc_I4_0));
        Add(il.Create(OpCodes.Stind_I4));
        Add(il.Create(OpCodes.Ldarg, method.Parameters[7]));
        Add(il.Create(OpCodes.Ldc_I4_0));
        Add(il.Create(OpCodes.Stind_I4));
        Add(il.Create(OpCodes.Ldarg_0));
        Add(il.Create(OpCodes.Ldarg_1));
        Add(il.Create(OpCodes.Ldarg_3));
        Add(il.Create(OpCodes.Ldarg, method.Parameters[6]));
        Add(il.Create(OpCodes.Ldarg, method.Parameters[8]));
        Add(il.Create(OpCodes.Call, direct));
        Add(il.Create(OpCodes.Ret));
    }

    private static void SelectStreamTimeouts(ModuleDefinition module, Action<MethodDefinition> record)
    {
        // Several public properties share one framework path. Retain the original
        // validation, disposal, socket option mapping and per-stream timeout cache.
        foreach (var (typeName, properties) in new[] {
            ("Socket", new[] { "ReceiveTimeout", "SendTimeout" }),
            ("NetworkStream", new[] { "ReadTimeout", "WriteTimeout" })
        })
        {
            var type = module.GetType("System.Net.Sockets." + typeName);
            var accessors = properties.SelectMany(name => {
                var property = type.Properties.Single(p => p.Name == name);
                return new[] { property.GetMethod, property.SetMethod };
            }).ToList();
            if (typeName == "NetworkStream")
                accessors.Add(type.Methods.Single(m => m.Name == "SetSocketTimeoutOption"));
            foreach (var method in accessors)
            {
                var body = method.Body.Instructions;
                Require(body.Count >= 5 && body[0].OpCode == OpCodes.Call &&
                    body[0].Operand is MethodReference check && check.FullName == "System.Boolean System.OperatingSystem::IsWasi()" &&
                    body[1].OpCode == OpCodes.Brfalse_S && body[1].Operand == body[4] &&
                    body[2].OpCode == OpCodes.Newobj && body[2].Operand is MethodReference error &&
                    error.FullName == "System.Void System.PlatformNotSupportedException::.ctor()" && body[3].OpCode == OpCodes.Throw);
                record(method);
                body[0].OpCode = OpCodes.Ldc_I4_0;
                body[0].Operand = null;
            }
        }
    }

    private static void SelectLogicalBlocking(Instruction platformCheck)
    {
        Require(platformCheck.OpCode == OpCodes.Call && platformCheck.Operand is MethodReference check &&
            check.FullName == "System.Boolean System.OperatingSystem::IsWasi()");
        platformCheck.OpCode = OpCodes.Ldc_I4_0;
        platformCheck.Operand = null;
    }

    private static void EmitConnectValidation(ILProcessor il, TypeDefinition socket)
    {
        // The IPEndPoint was constructed by the original numeric overload. The
        // remaining synchronous errors precede Task submission on the stock CLR.
        var eventArgs = socket.Methods.Single(m => m.Name == "ConnectAsync" && m.Parameters.Count == 4 &&
            m.Parameters[0].ParameterType.FullName == "System.Net.Sockets.SocketAsyncEventArgs");
        var calls = eventArgs.Body.Instructions.Select(i => i.Operand).OfType<MethodReference>().ToArray();
        MethodReference Original(string name) => calls.First(m => m.FullName == name);
        var connected = il.Create(OpCodes.Ldarg_1);
        var valid = il.Create(OpCodes.Nop);
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Call, Original("System.Void System.Net.Sockets.Socket::ThrowIfDisposed()"));
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Ldfld, socket.Fields.Single(f => f.Name == "_isListening"));
        il.Emit(OpCodes.Brfalse_S, connected);
        il.Emit(OpCodes.Call, Original("System.String System.SR::get_net_sockets_mustnotlisten()"));
        il.Emit(OpCodes.Newobj, Original("System.Void System.InvalidOperationException::.ctor(System.String)"));
        il.Emit(OpCodes.Throw);
        il.Append(connected);
        il.Emit(OpCodes.Call, Original("System.Void System.Net.Sockets.Socket::ThrowIfConnectedStreamSocket()"));
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Call, Original("System.Void System.Net.Sockets.Socket::ValidateForMultiConnect()"));
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Ldarg_2);
        il.Emit(OpCodes.Callvirt, Original("System.Net.Sockets.AddressFamily System.Net.EndPoint::get_AddressFamily()"));
        il.Emit(OpCodes.Call, Original("System.Boolean System.Net.Sockets.Socket::CanTryAddressFamily(System.Net.Sockets.AddressFamily)"));
        il.Emit(OpCodes.Brtrue_S, valid);
        il.Emit(OpCodes.Call, Original("System.String System.SR::get_net_invalidversion()"));
        il.Emit(OpCodes.Newobj, Original("System.Void System.NotSupportedException::.ctor(System.String)"));
        il.Emit(OpCodes.Throw);
        il.Append(valid);
    }

    // A numeric APM connect goes through this Task overload and the CLR's own
    // TaskToAsyncResult callback/state machinery. Queue the existing bounded
    // Connect on a managed worker so the caller can yield at its ordinary wait.
    private static MethodDefinition SelectManagedConnect(ModuleDefinition module, TypeDefinition socket)
    {
        var entry = socket.Methods.Single(m => m.FullName ==
            "System.Threading.Tasks.Task System.Net.Sockets.Socket::ConnectAsync(System.Net.IPAddress,System.Int32)");
        var call = entry.Body.Instructions.Single(i => i.OpCode == OpCodes.Call && i.Operand is MethodReference m &&
            m.FullName == "System.Threading.Tasks.Task System.Net.Sockets.Socket::ConnectAsync(System.Net.EndPoint)");
        Require(call.Previous.OpCode == OpCodes.Newobj && call.Previous.Operand is MethodReference endpointConstructor &&
            endpointConstructor.FullName == "System.Void System.Net.IPEndPoint::.ctor(System.Net.IPAddress,System.Int32)" &&
            call.Next.OpCode == OpCodes.Ret);
        var endpoint = ((MethodReference)call.Operand).Parameters[0].ParameterType;
        var connect = socket.Methods.Single(m => m.Name == "Connect" && m.Parameters.Count == 1 &&
            m.Parameters[0].ParameterType.FullName == endpoint.FullName);
        var work = new TypeDefinition("", "LsfManagedConnect", TypeAttributes.NestedPrivate | TypeAttributes.Sealed |
            TypeAttributes.BeforeFieldInit, module.TypeSystem.Object);
        socket.NestedTypes.Add(work);
        var owner = new FieldDefinition("socket", FieldAttributes.Private | FieldAttributes.InitOnly, socket);
        var remote = new FieldDefinition("endpoint", FieldAttributes.Private | FieldAttributes.InitOnly, endpoint);
        work.Fields.Add(owner);
        work.Fields.Add(remote);
        var constructor = new MethodDefinition(".ctor", MethodAttributes.Assembly | MethodAttributes.HideBySig |
            MethodAttributes.SpecialName | MethodAttributes.RTSpecialName, module.TypeSystem.Void);
        constructor.Parameters.Add(new ParameterDefinition(socket));
        constructor.Parameters.Add(new ParameterDefinition(endpoint));
        work.Methods.Add(constructor);
        var init = constructor.Body.GetILProcessor();
        init.Emit(OpCodes.Ldarg_0);
        init.Emit(OpCodes.Call, new MethodReference(".ctor", module.TypeSystem.Void, module.TypeSystem.Object) { HasThis = true });
        EmitConnectValidation(init, socket);
        init.Emit(OpCodes.Ldarg_0);
        init.Emit(OpCodes.Ldarg_1);
        init.Emit(OpCodes.Stfld, owner);
        init.Emit(OpCodes.Ldarg_0);
        init.Emit(OpCodes.Ldarg_2);
        init.Emit(OpCodes.Stfld, remote);
        init.Emit(OpCodes.Ret);
        var execute = new MethodDefinition("Connect", MethodAttributes.Assembly | MethodAttributes.HideBySig, module.TypeSystem.Void);
        work.Methods.Add(execute);
        var invoke = execute.Body.GetILProcessor();
        invoke.Emit(OpCodes.Ldarg_0);
        invoke.Emit(OpCodes.Ldfld, owner);
        invoke.Emit(OpCodes.Ldarg_0);
        invoke.Emit(OpCodes.Ldfld, remote);
        invoke.Emit(OpCodes.Call, connect);
        invoke.Emit(OpCodes.Ret);

        var action = new TypeReference("System", "Action", module, module.TypeSystem.Object.Scope);
        var makeAction = new MethodReference(".ctor", module.TypeSystem.Void, action) { HasThis = true };
        makeAction.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        makeAction.Parameters.Add(new ParameterDefinition(module.TypeSystem.IntPtr));
        var submit = new MethodReference("Run", entry.ReturnType, entry.ReturnType);
        submit.Parameters.Add(new ParameterDefinition(action));
        var il = entry.Body.GetILProcessor();
        // An explicitly nonblocking socket keeps its original async event path.
        il.InsertBefore(call, il.Create(OpCodes.Ldarg_0));
        il.InsertBefore(call, il.Create(OpCodes.Ldfld, socket.Fields.Single(f => f.Name == "_willBlock")));
        il.InsertBefore(call, il.Create(OpCodes.Brfalse_S, call));
        il.InsertBefore(call, il.Create(OpCodes.Newobj, constructor));
        il.InsertBefore(call, il.Create(OpCodes.Ldftn, execute));
        il.InsertBefore(call, il.Create(OpCodes.Newobj, makeAction));
        il.InsertBefore(call, il.Create(OpCodes.Call, submit));
        il.InsertBefore(call, il.Create(OpCodes.Ret));
        return entry;
    }

    internal static int Run(string[] args, bool managed = false)
    {
        var input = Path.GetFullPath(args[0]);
        var output = Path.GetFullPath(args[1]);
        var receipt = Path.GetFullPath(args[2]);
        var file = new FileInfo(input);
        Require(file.LinkTarget is null && file.Length == 226304 && Digest(input) == "sha256:" + Original);
        Require(output != receipt && !File.Exists(output) && !File.Exists(receipt));
        using var module = ModuleDefinition.ReadModule(input);
        Require(module.Assembly.Name.Name == "System.Net.Sockets" && module.Assembly.Name.Version == new Version(10, 0, 0, 0));
        var methods = module.GetTypes().SelectMany(t => t.Methods).ToArray();
        var before = Bodies(module);
        var selected = new SortedDictionary<string, string>(StringComparer.Ordinal);
        foreach (var signature in managed ? Names.Concat(ManagedNames) : Names)
        {
            var method = methods.Single(m => m.FullName.EndsWith(" " + signature, StringComparison.Ordinal));
            var body = method.Body.Instructions;
            Require(body.Count >= 5 && body[0].OpCode == OpCodes.Call &&
                body[0].Operand is MethodReference check && check.FullName == "System.Boolean System.Net.Sockets.Socket::get_OSSupportsThreads()" &&
                body[1].OpCode == OpCodes.Brtrue_S && body[1].Operand == body[4] &&
                body[2].OpCode == OpCodes.Newobj && body[2].Operand is MethodReference exception &&
                exception.FullName == "System.Void System.PlatformNotSupportedException::.ctor()" && body[3].OpCode == OpCodes.Throw);
            selected.Add(method.FullName, before[method.FullName]);
            if (method.Name == "PerformSyncOperation")
            {
                InstallStreamWait(method);
            }
            else
            {
                body[0].OpCode = OpCodes.Ldc_I4_1;
                body[0].Operand = null;
                if (method.DeclaringType.Name == "NetworkStream" && method.Parameters.Count == 3 &&
                    method.Parameters[0].ParameterType.FullName == "System.Byte[]")
                    SelectArrayTransfer(method);
                if (method.DeclaringType.Name == "Socket" && method.Parameters.Count == 5 &&
                    method.Parameters[0].ParameterType.FullName == "System.Byte[]" && method.Name is "Send" or "Receive")
                    SelectSocketArray(method);
            }
        }
        // Shutdown restores _willBlockInternal onto the SafeSocketHandle. A
        // synchronously constructed stream must stay logically blocking after
        // a send half-close, while libc keeps its physical descriptor nonblocking.
        var socket = module.GetType("System.Net.Sockets.Socket");
        var construct = socket.Methods.Single(m => m.IsConstructor && m.Parameters.Count == 3 &&
            m.Parameters[0].ParameterType.FullName == "System.Net.Sockets.AddressFamily");
        selected.Add(construct.FullName, before[construct.FullName]);
        foreach (var name in new[] { "_willBlock", "_willBlockInternal" })
        {
            var field = construct.Body.Instructions.Single(i => i.OpCode == OpCodes.Stfld &&
                i.Operand is FieldReference f && f.Name == name);
            Require(field.Previous.OpCode == OpCodes.Ceq && field.Previous.Previous.OpCode == OpCodes.Ldc_I4_0);
            SelectLogicalBlocking(field.Previous.Previous.Previous);
        }
        var mode = module.GetType("System.Net.Sockets.SocketPal").Methods.Single(m => m.Name == "SetBlocking");
        var guard = mode.Body.Instructions;
        Require(guard[1].OpCode == OpCodes.Ldarg_1 && guard[2].OpCode == OpCodes.And &&
            guard[3].OpCode == OpCodes.Brfalse_S && guard[4].OpCode == OpCodes.Newobj &&
            guard[5].OpCode == OpCodes.Throw && guard[3].Operand == guard[6]);
        selected.Add(mode.FullName, before[mode.FullName]);
        SelectLogicalBlocking(guard[0]);
        var receive = mode.DeclaringType.Methods.Single(m => m.Name == "TryCompleteReceiveFrom" &&
            m.Parameters.Count == 9 && m.Parameters[1].ParameterType.FullName == "System.Span`1<System.Byte>");
        selected.Add(receive.FullName, before[receive.FullName]);
        SelectConnectedReceive(receive);
        SelectStreamTimeouts(module, method => selected.Add(method.FullName, before[method.FullName]));
        if (managed)
        {
            var connect = SelectManagedConnect(module, socket);
            selected.Add(connect.FullName, before[connect.FullName]);
        }
        var after = Bodies(module);
        var added = after.Where(row => !before.ContainsKey(row.Key)).ToDictionary();
        Require(added.Count == (managed ? 2 : 0));
        Require(selected.Count == Names.Length + 3 + 9 + (managed ? ManagedNames.Length + 1 : 0) && before.All(row =>
            selected.ContainsKey(row.Key) == (after[row.Key] != row.Value)));
        module.Write(output, new WriterParameters { WriteSymbols = false, DeterministicMvid = true });
        using var written = ModuleDefinition.ReadModule(output);
        var writtenBodies = Bodies(written);
        Require(writtenBodies.Count == after.Count && after.All(row => writtenBodies[row.Key] == row.Value));
        Require(Digest(input) == "sha256:" + Original);
        var proof = new Dictionary<string, object> {
            ["original"] = Digest(input), ["derived"] = Digest(output), ["methods"] = selected,
            ["unchangedMethods"] = before.Count - selected.Count,
        };
        if (managed) proof["addedMethods"] = added;
        File.WriteAllText(receipt, JsonSerializer.Serialize(proof));
        return 0;
    }
}
