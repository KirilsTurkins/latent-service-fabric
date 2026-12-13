use super::{caller_module, host, memory, memory_type, CALLEE, CALLER};
use wasm_encoder::*;

const TOKEN: i32 = 2304;
const UNIT: i32 = 2336;

fn interface(builder: &mut ComponentBuilder, name: &str) -> u32 {
    let spec = latent_core::PHASE3_HOST_ABI_CURRENT
        .interface(name)
        .unwrap();
    let ty = builder.type_instance(None, &host::interface(spec.wit, spec.interface, None));
    builder.import(spec.interface, ComponentTypeRef::Instance(ty))
}

fn service_call(builder: &mut ComponentBuilder, service: u32, storage: u32, mem: u32) -> u32 {
    let realloc = builder.core_alias_export(None, storage, "realloc", ExportKind::Func);
    let invoke = builder.alias_export(service, "call", ComponentExportKind::Func);
    let call = builder.lower_func(
        None,
        invoke,
        [
            CanonicalOption::Async,
            CanonicalOption::Memory(mem),
            CanonicalOption::Realloc(realloc),
        ],
    );
    let io = [
        ("call", ExportKind::Func, call),
        ("new", ExportKind::Func, builder.waitable_set_new()),
        ("join", ExportKind::Func, builder.waitable_join()),
        ("wait", ExportKind::Func, builder.waitable_set_wait(mem)),
        ("subtask-drop", ExportKind::Func, builder.subtask_drop()),
        ("set-drop", ExportKind::Func, builder.waitable_set_drop()),
    ];
    let imports = builder.core_instantiate_exports(None, io);
    let module = builder.core_module(None, &caller_module());
    builder.core_instantiate(
        None,
        module,
        [
            ("io", ModuleArg::Instance(imports)),
            ("memory", ModuleArg::Instance(storage)),
        ],
    )
}

pub(crate) fn bytes(parent: bool, kind: i32) -> Vec<u8> {
    let mut builder = ComponentBuilder::default();
    let service = parent.then(|| {
        interface(
            &mut builder,
            latent_capabilities::broker::SERVICE_INVOCATION_CAPABILITY,
        )
    });
    let runtime = interface(&mut builder, super::super::packages::ACTIVATION);
    let memory_module = builder.core_module(None, &memory(None));
    let storage = builder.core_instantiate(None, memory_module, []);
    let mem = builder.core_alias_export(None, storage, "memory", ExportKind::Memory);
    let operations = ["register", "settle"].map(|name| {
        let op = builder.alias_export(runtime, name, ComponentExportKind::Func);
        let lowered = builder.lower_func(None, op, [CanonicalOption::Memory(mem)]);
        (name, ExportKind::Func, lowered)
    });
    let runtime_imports = builder.core_instantiate_exports(None, operations);
    let mut args = vec![
        ("memory", ModuleArg::Instance(storage)),
        ("runtime", ModuleArg::Instance(runtime_imports)),
    ];
    if let Some(id) = service {
        args.push((
            "child",
            ModuleArg::Instance(service_call(&mut builder, id, storage, mem)),
        ));
    }
    let module = builder.core_module(None, &wrapper(parent, kind));
    let instance = builder.core_instantiate(None, module, args);
    let (contract, name) = if parent {
        (CALLER, "run")
    } else {
        (CALLEE, "answer")
    };
    let core = builder.core_alias_export(None, instance, name, ExportKind::Func);
    let (ty, mut function) = builder.type_function(None);
    let params = parent.then_some(("which", PrimitiveValType::U32));
    function
        .async_(parent)
        .params(params)
        .result(Some(PrimitiveValType::U32.into()));
    let lifted = builder.lift_func(None, core, ty, []);
    let api = builder.instantiate_exports(None, [(name, ComponentExportKind::Func, lifted)]);
    builder.export(contract, ComponentExportKind::Instance, api, None);
    builder.finish()
}

fn wrapper(parent: bool, kind: i32) -> Module {
    use ValType::{I32, I64};
    let mut module = Module::new();
    let mut types = TypeSection::new();
    types.ty().function([I32, I32, I64, I64, I32], []);
    types.ty().function([I64, I64, I32], []);
    types.ty().function([I32], [I32]);
    types.ty().function([], [I32]);
    module.section(&types);
    let mut imports = ImportSection::new();
    imports.import("memory", "memory", EntityType::Memory(memory_type()));
    imports.import("runtime", "register", EntityType::Function(0));
    imports.import("runtime", "settle", EntityType::Function(1));
    if parent {
        imports.import("child", "run", EntityType::Function(2));
    }
    module.section(&imports);
    let mut functions = FunctionSection::new();
    functions.function(if parent { 2 } else { 3 });
    module.section(&functions);
    let mut exports = ExportSection::new();
    exports.export(
        if parent { "run" } else { "answer" },
        ExportKind::Func,
        if parent { 3 } else { 2 },
    );
    module.section(&exports);
    let mut code = CodeSection::new();
    code.function(&entry(parent, kind));
    module.section(&code);
    module
}

fn entry(parent: bool, kind: i32) -> Function {
    use Instruction::{
        Call, End, I32Const, I32Eqz, I32Load8U, I32Ne, I64Const, I64Load, If, LocalGet, Return,
        Unreachable,
    };
    let byte = MemArg {
        align: 0,
        ..super::mem(0)
    };
    let word = MemArg { align: 3, ..byte };
    let mut body = Function::new([]);
    let mut emit = |op| {
        body.instruction(&op);
    };
    for op in [
        I32Const(kind),
        I32Const(0),
        I64Const(0),
        I64Const(0),
        I32Const(TOKEN),
        Call(0),
        I32Const(TOKEN),
        I32Load8U(byte),
        If(BlockType::Empty),
    ] {
        emit(op);
    }
    if !parent {
        for op in [
            I32Const(TOKEN + 8),
            I32Load8U(byte),
            I32Const(2),
            I32Ne,
            If(BlockType::Empty),
            Unreachable,
            End,
            I32Const(41),
            Return,
        ] {
            emit(op);
        }
    }
    emit(Unreachable);
    emit(End);
    let settle = || {
        [
            I32Const(TOKEN + 8),
            I64Load(word),
            I32Const(TOKEN + 16),
            I64Load(word),
            I32Const(UNIT),
            Call(1),
            I32Const(UNIT),
            I32Load8U(byte),
            If(BlockType::Empty),
            Unreachable,
            End,
        ]
    };
    if parent {
        emit(LocalGet(0));
        emit(I32Eqz);
        emit(If(BlockType::Empty));
        for op in settle() {
            emit(op);
        }
        emit(End);
        emit(I32Const(0));
        emit(Call(2));
        emit(LocalGet(0));
        emit(If(BlockType::Empty));
    }
    for op in settle() {
        emit(op);
    }
    if parent {
        emit(End);
    } else {
        emit(I32Const(42));
    }
    emit(End);
    body
}
