//! One canonical guest borrows the same stream handles across both interfaces.
use super::component::{self, instructions, mem};
use latent_capabilities::broker::network::nonblocking::INTERFACE;
use wasm_encoder::{Instruction::*, *};
#[path = "../../../latent-packaging/tests/fixtures/host.rs"]
mod host;

pub const WORLD: &str = "package tests:outbound-streams@1.0.0; interface api { run: async func(which: u32) -> u32; } world service { import latent:network/streams@0.1.0; import latent:network-nonblocking/streams@0.2.0; export api; }";
const OPS: [&str; 9] = [
    "begin-connect",
    "get-connect-status",
    "finish-connect",
    "cancel-connect",
    "try-read",
    "try-write",
    "observe",
    "chunk-bytes",
    "close",
];
const WAIT: u32 = 16;
const RESULT: i32 = 512;

pub fn bytes(port: u16) -> Vec<u8> {
    let mut c = Component::new();
    let original = component::CAP;
    let v1 = latent_core::PHASE3_HOST_ABI_V5
        .interface(original)
        .unwrap()
        .wit;
    let v2 = latent_core::PHASE3_HOST_ABI_V8
        .interface(INTERFACE)
        .unwrap()
        .wit;
    let owners = [
        "connection",
        "chunk",
        "connect-request",
        "stream-error",
        "transport",
        "error-code",
    ];
    let mut types = ComponentTypeSection::new();
    types.instance(&host::interface(v1, original, None));
    c.section(&types);
    let mut imports = ComponentImportSection::new();
    imports.import(original, ComponentTypeRef::Instance(0));
    c.section(&imports);
    let mut aliases = ComponentAliasSection::new();
    for name in owners {
        aliases.alias(Alias::InstanceExport {
            instance: 0,
            kind: ComponentExportKind::Type,
            name,
        });
    }
    c.section(&aliases);
    let owner_aliases: Vec<_> = owners
        .into_iter()
        .enumerate()
        .map(|(i, name)| (original, name, u32::try_from(i + 1).unwrap()))
        .collect();
    let companion_type = u32::try_from(owners.len() + 1).unwrap();
    let mut types = ComponentTypeSection::new();
    types.instance(&host::interface_with_type_aliases(
        &[("original.wit", v1), ("companion.wit", v2)],
        INTERFACE,
        None,
        &owner_aliases,
    ));
    types
        .function()
        .async_(true)
        .params([("which", PrimitiveValType::U32)])
        .result(Some(PrimitiveValType::U32.into()));
    c.section(&types);
    let mut imports = ComponentImportSection::new();
    imports.import(INTERFACE, ComponentTypeRef::Instance(companion_type));
    c.section(&imports);
    let mut aliases = ComponentAliasSection::new();
    for name in OPS {
        let instance = u32::from(!matches!(name, "chunk-bytes" | "close"));
        aliases.alias(Alias::InstanceExport {
            instance,
            kind: ComponentExportKind::Func,
            name,
        });
    }
    c.section(&aliases);
    c.section(&ModuleSection(&component::memory(port)));
    let mut instances = InstanceSection::new();
    instances.instantiate(0, [] as [(&str, ModuleArg); 0]);
    c.section(&instances);
    let mut aliases = ComponentAliasSection::new();
    aliases.alias(Alias::CoreInstanceExport {
        instance: 0,
        kind: ExportKind::Memory,
        name: "memory",
    });
    aliases.alias(Alias::CoreInstanceExport {
        instance: 0,
        kind: ExportKind::Func,
        name: "realloc",
    });
    c.section(&aliases);
    let mut canonical = CanonicalFunctionSection::new();
    for i in 0..9 {
        canonical.lower(
            i,
            [
                CanonicalOption::Memory(0),
                CanonicalOption::Realloc(0),
                CanonicalOption::Async,
            ],
        );
    }
    canonical.resource_drop(2); // Original chunk was the second outer alias.
    canonical.waitable_set_new();
    canonical.waitable_join();
    canonical.waitable_set_wait(0);
    canonical.subtask_drop();
    canonical.waitable_set_drop();
    c.section(&canonical);
    c.section(&ModuleSection(&caller()));
    let mut instances = InstanceSection::new();
    let functions: Vec<_> = OPS
        .into_iter()
        .chain([
            "drop-chunk",
            "new",
            "join",
            "wait",
            "subtask-drop",
            "set-drop",
        ])
        .enumerate()
        .map(|(i, n)| (n, ExportKind::Func, u32::try_from(i + 1).unwrap()))
        .collect();
    instances.export_items(functions);
    instances.instantiate(
        1,
        [
            ("io", ModuleArg::Instance(1)),
            ("memory", ModuleArg::Instance(0)),
        ],
    );
    c.section(&instances);
    let mut aliases = ComponentAliasSection::new();
    aliases.alias(Alias::CoreInstanceExport {
        instance: 2,
        kind: ExportKind::Func,
        name: "run",
    });
    c.section(&aliases);
    let mut canonical = CanonicalFunctionSection::new();
    canonical.lift(16, companion_type + 1, []);
    c.section(&canonical);
    let mut inst = ComponentInstanceSection::new();
    inst.export_items([("run", ComponentExportKind::Func, 9)]);
    c.section(&inst);
    let mut exports = ComponentExportSection::new();
    exports.export(component::CONTRACT, ComponentExportKind::Instance, 2, None);
    c.section(&exports);
    let bytes = c.finish();
    wasmparser::Validator::new_with_features(wasmparser::WasmFeatures::all())
        .validate_all(&bytes)
        .unwrap();
    bytes
}

fn caller() -> Module {
    let mut module = Module::new();
    let mut types = TypeSection::new();
    for count in 0..=5 {
        types
            .ty()
            .function(vec![ValType::I32; count], [ValType::I32]);
    }
    types.ty().function([ValType::I32], []);
    types.ty().function([ValType::I32; 2], []);
    module.section(&types);
    let mut imports = ImportSection::new();
    for (name, ty) in OPS.into_iter().zip([2, 2, 2, 2, 3, 4, 5, 2, 2]).chain([
        ("drop-chunk", 6),
        ("new", 0),
        ("join", 7),
        ("wait", 2),
        ("subtask-drop", 6),
        ("set-drop", 6),
    ]) {
        imports.import("io", name, EntityType::Function(ty));
    }
    imports.import(
        "memory",
        "memory",
        EntityType::Memory(component::memory_type()),
    );
    module.section(&imports);
    let mut declarations = FunctionSection::new();
    declarations.function(1);
    declarations.function(6);
    module.section(&declarations);
    let mut exports = ExportSection::new();
    exports.export("run", ExportKind::Func, 15);
    module.section(&exports);
    let mut code = CodeSection::new();
    code.function(&programme());
    code.function(&component::wait_for_subtask(10));
    module.section(&code);
    module
}

fn call(f: &mut Function, op: u32, params: impl IntoIterator<Item = Instruction<'static>>) {
    instructions(f, params);
    instructions(f, [I32Const(RESULT), Call(op), Call(WAIT)]);
}
fn must(
    f: &mut Function,
    expr: impl IntoIterator<Item = Instruction<'static>>,
    expected: i32,
    failure: i32,
) {
    instructions(f, expr);
    instructions(
        f,
        [
            I32Const(expected),
            I32Ne,
            If(BlockType::Empty),
            I32Const(failure),
            Return,
            End,
        ],
    );
}
fn tag(offset: u64) -> [Instruction<'static>; 2] {
    [
        I32Const(RESULT),
        I32Load8U(MemArg {
            align: 0,
            ..mem(offset)
        }),
    ]
}
fn require_ok(f: &mut Function, stage: i32) {
    must(f, tag(0), 0, 100 + stage);
}
fn word(offset: u64) -> [Instruction<'static>; 2] {
    [I32Const(RESULT), I32Load(mem(offset))]
}
fn watch(f: &mut Function, address: i32, kind: i32, handle: u32, interest: i32) {
    instructions(
        f,
        [
            I32Const(address),
            I32Const(kind),
            I32Store8(MemArg { align: 0, ..mem(0) }),
            I32Const(address),
            LocalGet(handle),
            I32Store(mem(4)),
            I32Const(address),
            I32Const(interest),
            I32Store8(MemArg { align: 0, ..mem(8) }),
        ],
    );
}
fn programme() -> Function {
    let mut f = Function::new([(3, ValType::I32)]);
    // Scenario 2 requests an undeclared port. The scoped broker must deny it before contact.
    instructions(
        &mut f,
        [
            LocalGet(0),
            I32Const(2),
            I32Eq,
            If(BlockType::Empty),
            I32Const(136),
            I32Const(1),
            I32Store16(MemArg { align: 1, ..mem(0) }),
            End,
        ],
    );
    call(&mut f, 0, [I32Const(128)]);
    instructions(
        &mut f,
        [LocalGet(0), I32Const(2), I32Eq, If(BlockType::Empty)],
    );
    must(&mut f, tag(0), 1, 201);
    must(&mut f, tag(4), 3, 202);
    instructions(&mut f, [I32Const(2), Return, End]);
    require_ok(&mut f, 1);
    instructions(&mut f, word(4));
    instructions(&mut f, [LocalSet(1)]);
    watch(&mut f, 256, 1, 1, 2);
    call(
        &mut f,
        6,
        [I32Const(256), I32Const(1), I32Const(1), I32Const(1200)],
    );
    require_ok(&mut f, 2);
    must(&mut f, tag(4), 0, 203);
    must(&mut f, word(12), 1, 204);
    let mut flags = word(8).to_vec();
    flags.push(I32Load8U(MemArg { align: 0, ..mem(0) }));
    must(&mut f, flags, 32, 205);
    call(&mut f, 1, [LocalGet(1)]);
    require_ok(&mut f, 3);
    must(&mut f, tag(4), 1, 206);
    instructions(
        &mut f,
        [LocalGet(0), I32Const(1), I32Eq, If(BlockType::Empty)],
    );
    call(&mut f, 3, [LocalGet(1)]);
    require_ok(&mut f, 4);
    instructions(&mut f, [I32Const(1), Return, End]);
    call(&mut f, 2, [LocalGet(1)]);
    require_ok(&mut f, 5);
    instructions(&mut f, word(4));
    instructions(&mut f, [LocalSet(2)]);
    call(&mut f, 4, [LocalGet(2), I32Const(4)]);
    require_ok(&mut f, 6);
    must(&mut f, tag(4), 2, 207);
    call(&mut f, 5, [LocalGet(2), I32Const(1040), I32Const(4)]);
    require_ok(&mut f, 7);
    must(&mut f, tag(4), 0, 208);
    must(&mut f, word(8), 4, 209);
    watch(&mut f, 256, 0, 2, 1);
    watch(&mut f, 268, 0, 2, 1);
    call(
        &mut f,
        6,
        [I32Const(256), I32Const(2), I32Const(1), I32Const(1200)],
    );
    require_ok(&mut f, 8);
    must(&mut f, tag(4), 0, 210);
    must(&mut f, word(12), 2, 211);
    for offset in 0..2 {
        let mut mask = word(8).to_vec();
        mask.extend([
            I32Load8U(MemArg {
                align: 0,
                ..mem(offset)
            }),
            I32Const(1),
            I32And,
        ]);
        must(&mut f, mask, 1, 212);
    }
    call(&mut f, 4, [LocalGet(2), I32Const(4)]);
    require_ok(&mut f, 9);
    must(&mut f, tag(4), 0, 213);
    instructions(&mut f, word(8));
    instructions(&mut f, [LocalSet(3)]);
    call(&mut f, 7, [LocalGet(3)]);
    require_ok(&mut f, 10);
    must(&mut f, word(8), 4, 214);
    let mut pong = word(4).to_vec();
    pong.push(I32Load(mem(0)));
    must(&mut f, pong, i32::from_le_bytes(*b"PONG"), 215);
    instructions(&mut f, [LocalGet(3), Call(9)]);
    call(&mut f, 8, [LocalGet(2)]);
    require_ok(&mut f, 11);
    instructions(&mut f, [I32Const(4), End]);
    f
}

pub async fn publish(
    root: &std::path::Path,
    package: &latent_packaging::PackageBundle,
) -> super::signing::Publication {
    use latent_artifacts::{
        ArtifactRepository, LifecycleScope, ManagedPublicationUpload, ReleaseActor,
        ReleaseActorKind, ReleaseMutationContext, ReleaseOperationPrecondition,
    };
    let release = package.layout().component_release().unwrap();
    let tenant = latent_core::TenantId("tests".into());
    let signers =
        super::signing::Signers::for_tenant(latent_signing::PROVENANCE_BUILD_TYPE, &tenant);
    let mut observation = super::provenance::observation();
    observation.source.repository = "https://github.com/KirilsTurkins/latent-service-fabric".into();
    observation.component_size = package.blob("component.wasm").unwrap().len() as u64;
    observation.component_digest.clone_from(&release.0);
    let mut source = Vec::new();
    for input in [
        include_bytes!("companion.rs").as_slice(),
        include_bytes!("component.rs"),
        include_bytes!("packages.rs"),
        include_bytes!("../../../latent-packaging/tests/fixtures/host.rs"),
        include_bytes!("../../../../wit/platform/network/package.wit"),
        include_bytes!("../../../../wit/platform/network-nonblocking/package.wit"),
    ] {
        source.extend_from_slice(&(input.len() as u64).to_le_bytes());
        source.extend_from_slice(input);
    }
    observation.source.snapshot_digest =
        latent_artifacts::package::artifact_blob_digest(&source).into_string();
    let material = observation
        .materials
        .iter_mut()
        .find(|m| m.name == "source-snapshot")
        .unwrap();
    material
        .digest
        .clone_from(&observation.source.snapshot_digest);
    material.size = source.len() as u64;
    let upload = signers.upload(package, &observation);
    let mut config = super::support::config();
    config.nonblocking_outbound_streams = true;
    let profile = config.detected_runtime_profile().unwrap();
    let catalog = super::signing::catalog_with_profile(root, signers.policy, profile);
    let receipt = catalog
        .publish_managed(
            ReleaseMutationContext {
                scope: LifecycleScope::Tenant(tenant),
                actor: ReleaseActor {
                    subject: "nonblocking-stream-test".into(),
                    kind: ReleaseActorKind::Host,
                },
                operation: Some(ReleaseOperationPrecondition {
                    operation_id: "publish-companion".into(),
                    expected_generation: 0,
                }),
            },
            ManagedPublicationUpload::Package(upload),
            &mut |_| Ok(()),
        )
        .await
        .unwrap();
    assert!(catalog
        .execution_eligibility_selected(&release, Some(&receipt.publication.id))
        .unwrap()
        .is_some());
    (catalog, release, receipt)
}
