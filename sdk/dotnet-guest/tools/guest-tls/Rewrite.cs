using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Security.Cryptography;
using System.Text.Json;

internal static partial class Rewrite
{
    private const string Expected = "cc7c586ae911b6955f59066c0232e15d37be642f0989b3a0bd85716e68417dca";
    private static string Hash(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
    private static void Require(bool ok) { if (!ok) throw new InvalidDataException("guest-tls-framework-preimage"); }

    private static FieldDefinition Field(TypeDefinition type, string name, TypeReference fieldType)
    {
        var field = new FieldDefinition("_lsf" + name, FieldAttributes.Private, fieldType);
        type.Fields.Add(field);
        return field;
    }

    private static ILProcessor Replace(MethodDefinition method, ICollection<string> changed)
    {
        Require(method.HasBody && (method.Body.Instructions.Any(i => i.OpCode == OpCodes.Throw) ||
            (method.Name == "Dispose" && method.Parameters.Count == 1 &&
             method.Body.Instructions.Count == 1 && method.Body.Instructions[0].OpCode == OpCodes.Ret)));
        changed.Add(method.FullName);
        method.Body = new Mono.Cecil.Cil.MethodBody(method);
        return method.Body.GetILProcessor();
    }

    private static void Arguments(ILProcessor il, MethodDefinition method)
    {
        foreach (var parameter in method.Parameters) il.Emit(OpCodes.Ldarg, parameter);
    }

    private static void Optional(ILProcessor il, MethodDefinition method, int index, OpCode fallback)
    {
        if (index < method.Parameters.Count) il.Emit(OpCodes.Ldarg, method.Parameters[index]);
        else il.Emit(fallback);
    }

    private static void AuthenticationErrors(ModuleDefinition module, ICollection<string> changed)
    {
        var type = module.GetType("System.Security.Authentication.AuthenticationException");
        Require(type.BaseType.FullName == "System.SystemException");
        var constructors = type.Methods.Where(m => m.IsConstructor && !m.IsStatic && m.IsPublic).ToArray();
        Require(constructors.Length == 3);
        foreach (var method in constructors) {
            var parameters = method.Parameters;
            Require(parameters.Count <= 2 && (parameters.Count == 0 || parameters[0].ParameterType.FullName == "System.String") &&
                    (parameters.Count < 2 || parameters[1].ParameterType.FullName == "System.Exception"));
            var parent = new MethodReference(".ctor", module.TypeSystem.Void, type.BaseType) { HasThis = true };
            foreach (var parameter in parameters)
                parent.Parameters.Add(new ParameterDefinition(parameter.ParameterType));
            var il = Replace(method, changed);
            il.Emit(OpCodes.Ldarg_0);
            Arguments(il, method);
            il.Emit(OpCodes.Call, parent);
            il.Emit(OpCodes.Ret);
        }
    }

    private static void Options(TypeDefinition options, ICollection<string> changed)
    {
        var ctor = options.Methods.Single(m => m.IsConstructor && !m.IsStatic);
        var parent = (MethodReference)ctor.Body.Instructions.First(i => i.OpCode == OpCodes.Call).Operand;
        var init = Replace(ctor, changed);
        init.Emit(OpCodes.Ldarg_0); init.Emit(OpCodes.Call, parent);
        foreach (var property in options.Properties) {
            var field = Field(options, property.Name, property.PropertyType);
            var get = Replace(property.GetMethod, changed);
            get.Emit(OpCodes.Ldarg_0); get.Emit(OpCodes.Ldfld, field); get.Emit(OpCodes.Ret);
            var set = Replace(property.SetMethod, changed);
            set.Emit(OpCodes.Ldarg_0); set.Emit(OpCodes.Ldarg_1); set.Emit(OpCodes.Stfld, field); set.Emit(OpCodes.Ret);
            if (property.Name is "AllowRenegotiation" or "AllowTlsResume") {
                init.Emit(OpCodes.Ldarg_0); init.Emit(OpCodes.Ldc_I4_1); init.Emit(OpCodes.Stfld, field);
            }
        }
        init.Emit(OpCodes.Ret);
    }

    private static MethodDefinition BaseStream(ModuleDefinition module, TypeDefinition type, TypeDefinition helper,
                                               ICollection<string> changed)
    {
        var ctor = type.Methods.Single(m => m.IsConstructor && !m.IsStatic);
        var parent = (MethodReference)ctor.Body.Instructions.First(i => i.OpCode == OpCodes.Call).Operand;
        var stream = Field(type, "InnerStream", ctor.Parameters[0].ParameterType);
        var open = Field(type, "LeaveOpen", module.TypeSystem.Boolean);
        var il = Replace(ctor, changed);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Call, parent);
        il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Call, module.ImportReference(helper.Methods.Single(m => m.Name == "ValidateInner")));
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Stfld, stream);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_2); il.Emit(OpCodes.Stfld, open); il.Emit(OpCodes.Ret);
        foreach (var item in new[] { ("get_InnerStream", stream), ("get_LeaveInnerStreamOpen", open) }) {
            il = Replace(type.Methods.Single(m => m.Name == item.Item1), changed);
            il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldfld, item.Item2); il.Emit(OpCodes.Ret);
        }
        foreach (var method in type.Methods.Where(m => m.Name is "Dispose" or "DisposeAsync")) {
            bool sync = method.Name == "Dispose";
            il = Replace(method, changed);
            il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldfld, stream);
            il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldfld, open);
            if (sync) il.Emit(OpCodes.Ldarg_1);
            il.Emit(OpCodes.Call, module.ImportReference(helper.Methods.Single(m => m.Name == (sync ? "CloseInner" : "CloseInnerAsync"))));
            il.Emit(OpCodes.Ret);
        }
        return ctor;
    }

    private static void SecureStream(ModuleDefinition module, TypeDefinition ssl, TypeDefinition helper,
                                     MethodDefinition baseCtor, ICollection<string> changed)
    {
        var client = Field(ssl, "Client", module.ImportReference(helper));
        var constructor = module.ImportReference(helper.Methods.Single(m => m.IsConstructor && !m.IsStatic));
        foreach (var method in ssl.Methods.Where(m => m.IsConstructor && !m.IsStatic)) {
            var il = Replace(method, changed);
            il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1); Optional(il, method, 1, OpCodes.Ldc_I4_0);
            il.Emit(OpCodes.Call, baseCtor);
            il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1);
            Optional(il, method, 1, OpCodes.Ldc_I4_0); Optional(il, method, 2, OpCodes.Ldnull);
            Optional(il, method, 3, OpCodes.Ldnull); Optional(il, method, 4, OpCodes.Ldc_I4_0);
            il.Emit(OpCodes.Newobj, constructor); il.Emit(OpCodes.Stfld, client); il.Emit(OpCodes.Ret);
        }
        foreach (var implementation in helper.Methods.Where(m => m.IsPublic && !m.IsStatic && !m.IsConstructor)) {
            var matches = ssl.Methods.Where(m => m.Name == implementation.Name &&
                m.ReturnType.FullName == implementation.ReturnType.FullName &&
                m.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(
                    implementation.Parameters.Select(p => p.ParameterType.FullName))).ToArray();
            Require(matches.Length == 1);
            var method = matches[0];
            var il = Replace(method, changed);
            il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldfld, client); Arguments(il, method);
            il.Emit(OpCodes.Callvirt, module.ImportReference(implementation)); il.Emit(OpCodes.Ret);
        }
    }

    public static int Main(string[] args)
    {
        if (args.Length == 7 && args[0] == "certificate") return RewriteCertificate(args[1..]);
        if (args.Length != 4) return 2;
        var (original, helperFile, output, receipt) = (args[0], args[1], args[2], args[3]);
        Require(Hash(original) == Expected && !File.Exists(output));
        using var module = ModuleDefinition.ReadModule(original, new ReaderParameters { InMemory = true });
        using var library = ModuleDefinition.ReadModule(helperFile);
        var helper = library.GetType("Lsf.GuestTls.Client");
        var changed = new List<string>();
        AuthenticationErrors(module, changed);
        Options(module.GetType("System.Net.Security.SslClientAuthenticationOptions"), changed);
        var parent = BaseStream(module, module.GetType("System.Net.Security.AuthenticatedStream"), helper, changed);
        SecureStream(module, module.GetType("System.Net.Security.SslStream"), helper, parent, changed);
        module.Write(output);
        File.WriteAllText(receipt, JsonSerializer.Serialize(new {
            original = "sha256:" + Expected, derived = "sha256:" + Hash(output),
            helper = "sha256:" + Hash(helperFile), methods = changed
        }));
        return 0;
    }
}
