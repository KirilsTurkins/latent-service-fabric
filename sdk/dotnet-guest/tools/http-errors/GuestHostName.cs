using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

internal static class GuestHostName
{
    private const string Properties = "sha256:015bd083cd416be157b544210a3a03d891fc819debd1cc81fdf4ed54becf6df7";
    private const string Resolution = "sha256:f22a81156e6d1388c15d43f6248422f56a810082341e8a5f6adb67c7d7dede1e";
    private const MethodAttributes Constructor = MethodAttributes.HideBySig | MethodAttributes.SpecialName |
                                                 MethodAttributes.RTSpecialName;

    private static void Require(bool condition)
    {
        if (!condition) throw new InvalidDataException("dotnet-guest-host-name-framework-shape");
    }

    private static string Digest(string path) =>
        "sha256:" + Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();

    private static Dictionary<string, string> Bodies(ModuleDefinition module) =>
        module.GetTypes().SelectMany(type => type.Methods).ToDictionary(method => method.FullName,
            method => TaskWait.BodyIdentity(method), StringComparer.Ordinal);

    private static MethodDefinition SelectDns(ModuleDefinition module, string name)
    {
        // Keep Dns.GetHostName's public telemetry, exception handling and return path.
        var pal = module.GetType("System.Net.NameResolutionPal").Methods.Single(m => m.Name == "GetHostName");
        var body = pal.Body.Instructions;
        Require(pal.IsStatic && pal.Parameters.Count == 0 && pal.ReturnType.FullName == "System.String" &&
                body.Count == 2 && body[0].OpCode == OpCodes.Call &&
                body[0].Operand is MethodReference original && original.FullName == "System.String Interop/Sys::GetHostName()" &&
                body[1].OpCode == OpCodes.Ret);
        body[0].OpCode = OpCodes.Ldstr;
        body[0].Operand = name;
        return pal;
    }

    private static MethodDefinition SelectProperties(ModuleDefinition module, string name)
    {
        var type = module.GetType("System.Net.NetworkInformation.IPGlobalProperties");
        var factory = type.Methods.Single(m => m.Name == "GetIPGlobalProperties" && m.IsStatic);
        var originalConstructor = type.Methods.Single(m => m.IsConstructor && !m.IsStatic);
        var failure = factory.Body.Instructions;
        var initialization = originalConstructor.Body.Instructions;
        Require(type.IsAbstract && type.BaseType.FullName == "System.Object" && factory.Parameters.Count == 0 &&
                factory.ReturnType == type && failure.Count == 3 && failure[0].OpCode == OpCodes.Call &&
                failure[0].Operand is MethodReference reason && reason.DeclaringType.FullName == "System.SR" &&
                failure[1].OpCode == OpCodes.Newobj && failure[1].Operand is MethodReference exception &&
                exception.FullName == "System.Void System.PlatformNotSupportedException::.ctor(System.String)" &&
                failure[2].OpCode == OpCodes.Throw && initialization.Count == 5 &&
                initialization[1].Operand is MethodReference baseConstructor &&
                baseConstructor.FullName == "System.Void System.Object::.ctor()");
        var getReason = (MethodReference)failure[0].Operand;
        var unsupported = (MethodReference)failure[1].Operand;
        var objectConstructor = (MethodReference)initialization[1].Operand;

        // Only this sealed implementation can use the private construction path.
        // Leave the original protected constructor and third-party subclasses intact.
        var implementation = new TypeDefinition("", "ConfiguredGuestProperties",
            TypeAttributes.NestedPrivate | TypeAttributes.Sealed | TypeAttributes.BeforeFieldInit, type);
        type.NestedTypes.Add(implementation);
        var initialize = new MethodDefinition(".ctor", MethodAttributes.Private | Constructor, module.TypeSystem.Void);
        initialize.Parameters.Add(new ParameterDefinition(implementation));
        type.Methods.Add(initialize);
        var init = initialize.Body.GetILProcessor();
        init.Emit(OpCodes.Ldarg_0);
        init.Emit(OpCodes.Call, objectConstructor);
        init.Emit(OpCodes.Ret);

        var constructor = new MethodDefinition(".ctor", MethodAttributes.Assembly | Constructor, module.TypeSystem.Void);
        implementation.Methods.Add(constructor);
        var build = constructor.Body.GetILProcessor();
        build.Emit(OpCodes.Ldarg_0);
        build.Emit(OpCodes.Ldnull);
        build.Emit(OpCodes.Call, initialize);
        build.Emit(OpCodes.Ret);

        var slots = type.Methods.Where(m => m.IsAbstract).ToArray();
        Require(slots.Count(m => m.Name == "get_HostName" && m.ReturnType.FullName == "System.String") == 1);
        foreach (var slot in slots) {
            Require(!slot.HasGenericParameters && slot.IsPublic && slot.IsVirtual && !slot.IsStatic);
            var attributes = MethodAttributes.Public | MethodAttributes.Virtual | MethodAttributes.Final |
                             MethodAttributes.HideBySig;
            if (slot.IsSpecialName) attributes |= MethodAttributes.SpecialName;
            var method = new MethodDefinition(slot.Name, attributes, slot.ReturnType);
            foreach (var parameter in slot.Parameters)
                method.Parameters.Add(new ParameterDefinition(parameter.Name, parameter.Attributes, parameter.ParameterType));
            method.Overrides.Add(slot);
            implementation.Methods.Add(method);
            var il = method.Body.GetILProcessor();
            if (slot.Name == "get_HostName") {
                il.Emit(OpCodes.Ldstr, name);
                il.Emit(OpCodes.Ret);
            } else {
                il.Emit(OpCodes.Call, getReason);
                il.Emit(OpCodes.Newobj, unsupported);
                il.Emit(OpCodes.Throw);
            }
        }
        factory.Body.Instructions.Clear();
        var select = factory.Body.GetILProcessor();
        select.Emit(OpCodes.Newobj, constructor);
        select.Emit(OpCodes.Ret);
        return factory;
    }

    internal static int Run(string[] args)
    {
        var input = Path.GetFullPath(args[0]);
        var output = Path.GetFullPath(args[1]);
        var receipt = Path.GetFullPath(args[2]);
        string name = args[3];
        Require(name.Length is > 0 and <= 253 && name.Any(c => c is >= 'a' and <= 'z') &&
                name.Split('.').All(label => Regex.IsMatch(label, @"\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\z",
                                                          RegexOptions.CultureInvariant | RegexOptions.NonBacktracking)));
        var file = new FileInfo(input);
        Require(file.LinkTarget is null && file.Length is > 0 and < 1024 * 1024 &&
                input != output && input != receipt && output != receipt && !File.Exists(output) && !File.Exists(receipt));
        string original = Digest(input);
        Require(original is Properties or Resolution);
        using var module = ModuleDefinition.ReadModule(input);
        var before = Bodies(module);
        var changed = original == Properties ? SelectProperties(module, name) : SelectDns(module, name);
        var after = Bodies(module);
        Require(before.All(row => row.Key == changed.FullName ? after[row.Key] != row.Value : after[row.Key] == row.Value));
        var added = after.Where(row => !before.ContainsKey(row.Key)).ToDictionary();
        Require(original == Properties ? added.Count > 2 : added.Count == 0);
        module.Write(output, new WriterParameters { DeterministicMvid = true });
        using var written = ModuleDefinition.ReadModule(output);
        var persisted = Bodies(written);
        Require(after.Count == persisted.Count && after.All(row => persisted[row.Key] == row.Value) && Digest(input) == original);
        var methods = new Dictionary<string, object> {
            [changed.FullName] = new { before = before[changed.FullName], after = after[changed.FullName] }
        };
        File.WriteAllText(receipt, JsonSerializer.Serialize(new {
            original, derived = Digest(output), methods, addedMethods = added, unchangedMethods = before.Count - 1,
            guestHostName = name
        }));
        return 0;
    }
}
