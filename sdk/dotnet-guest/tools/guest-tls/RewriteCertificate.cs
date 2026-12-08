using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Text.Json;

internal static partial class Rewrite
{
    private const string OriginalCertificate = "7264a768f8e344533902eb61582fef1f737699bd5f11305b7f752193c809b8b4";

    private static MethodDefinition BytesConstructor(TypeDefinition type) => type.Methods.Single(m =>
        m.IsConstructor && !m.IsStatic && m.Parameters.Count == 1 && m.Parameters[0].ParameterType.FullName == "System.Byte[]");

    private static void HashNames(ModuleDefinition module, ICollection<string> changes)
    {
        var name = module.GetType("System.Security.Cryptography.HashAlgorithmName");
        Require(name.IsValueType && name.Fields.Count == 2);
        // Keep the published WASI value type's reference slot and layout.
        var slot = name.Fields.Single(f => f.Name == "_dummy" && f.FieldType.FullName == "System.Object");
        var ctor = name.Methods.Single(m => m.IsConstructor && !m.IsStatic &&
            m.Parameters.Single().ParameterType.FullName == "System.String");
        var il = Replace(ctor, changes);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Initobj, name);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Stfld, slot); il.Emit(OpCodes.Ret);
        il = Replace(name.Methods.Single(m => m.Name == "get_Name"), changes);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldfld, slot); il.Emit(OpCodes.Castclass, module.TypeSystem.String);
        il.Emit(OpCodes.Ret);
        foreach (var algorithm in new[] { "SHA256", "SHA384" }) {
            il = Replace(name.Methods.Single(m => m.Name == "get_" + algorithm), changes);
            il.Emit(OpCodes.Ldstr, algorithm); il.Emit(OpCodes.Newobj, ctor); il.Emit(OpCodes.Ret);
        }
    }

    private static int RewriteCertificate(string[] args)
    {
        var (original, selected, digest, helperFile, output, receipt) = (args[0], args[1], args[2], args[3], args[4], args[5]);
        Require(Hash(original) == OriginalCertificate && "sha256:" + Hash(selected) == digest && !File.Exists(output));
        using var module = ModuleDefinition.ReadModule(selected, new ReaderParameters { InMemory = true });
        Require(module.Assembly.Name.FullName == "System.Security.Cryptography, Version=10.0.0.0, Culture=neutral, PublicKeyToken=b03f5f7f11d50a3a");
        using var library = ModuleDefinition.ReadModule(helperFile);
        var helper = library.GetType("Lsf.GuestTls.CertificateData");
        const string prefix = "System.Security.Cryptography.X509Certificates.";
        var cert = module.GetType(prefix + "X509Certificate");
        var cert2 = module.GetType(prefix + "X509Certificate2");
        var loader = module.GetType(prefix + "X509CertificateLoader");
        Require(cert.BaseType.FullName == "System.Object" && cert2.BaseType.FullName == cert.FullName);

        var changes = new List<string>();
        HashNames(module, changes);
        var data = new FieldDefinition("_lsfPublicCertificate", FieldAttributes.FamANDAssem, module.ImportReference(helper));
        cert.Fields.Add(data);
        var baseCtor = BytesConstructor(cert);
        var il = Replace(baseCtor, changes);
        var objectCtor = new MethodReference(".ctor", module.TypeSystem.Void, cert.BaseType) { HasThis = true };
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Call, objectCtor);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Newobj, module.ImportReference(BytesConstructor(helper)));
        il.Emit(OpCodes.Stfld, data); il.Emit(OpCodes.Ret);

        var derivedCtor = BytesConstructor(cert2);
        il = Replace(derivedCtor, changes);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Call, baseCtor); il.Emit(OpCodes.Ret);
        foreach (var method in loader.Methods.Where(m => m.Name == "LoadCertificate")) {
            il = Replace(method, changes);
            il.Emit(OpCodes.Ldarg_0);
            if (method.Parameters.Single().ParameterType.FullName == "System.Byte[]")
                il.Emit(OpCodes.Newobj, derivedCtor);
            else {
                var loadSpan = helper.Methods.Single(m => m.Name == "Load");
                Require(method.Parameters[0].ParameterType.FullName == loadSpan.Parameters.Single().ParameterType.FullName);
                il.Emit(OpCodes.Call, module.ImportReference(loadSpan));
            }
            il.Emit(OpCodes.Ret);
        }

        var requireData = module.ImportReference(helper.Methods.Single(m => m.Name == "Require"));
        foreach (var body in helper.Methods.Where(m => m.IsPublic && !m.IsStatic && !m.IsConstructor)) {
            var methods = cert.Methods.Concat(cert2.Methods).Where(m => m.Name == body.Name &&
                m.ReturnType.FullName == body.ReturnType.FullName &&
                m.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(
                body.Parameters.Select(p => p.ParameterType.FullName))).ToArray();
            Require(methods.Length > 0);
            foreach (var method in methods) {
                il = Replace(method, changes);
                il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldfld, data); il.Emit(OpCodes.Call, requireData);
                Arguments(il, method);
                il.Emit(OpCodes.Callvirt, module.ImportReference(body)); il.Emit(OpCodes.Ret);
            }
        }

        foreach (var method in cert.Methods.Concat(cert2.Methods).Where(m => m.Name is "Reset" or "Dispose")) {
            Require(method.HasBody && (method.Body.Instructions.Any(i => i.OpCode == OpCodes.Throw) ||
                (method.Body.Instructions.Count == 1 && method.Body.Instructions[0].OpCode == OpCodes.Ret)));
            changes.Add(method.FullName);
            method.Body = new Mono.Cecil.Cil.MethodBody(method);
            il = method.Body.GetILProcessor();
            if (method.Name == "Dispose" && method.Parameters.Count == 0) {
                var dispose = cert.Methods.Single(m => m.Name == "Dispose" && m.Parameters.Count == 1);
                il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Callvirt, dispose);
            } else {
                il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldnull); il.Emit(OpCodes.Stfld, data);
            }
            il.Emit(OpCodes.Ret);
        }
        module.Write(output);
        File.WriteAllText(receipt, JsonSerializer.Serialize(new {
            original = "sha256:" + OriginalCertificate, composedFrom = digest, derived = "sha256:" + Hash(output),
            helper = "sha256:" + Hash(helperFile), methods = changes
        }));
        return 0;
    }
}
