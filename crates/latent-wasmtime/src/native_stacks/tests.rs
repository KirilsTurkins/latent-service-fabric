#![cfg(all(target_os = "linux", target_arch = "x86_64"))]
use super::*;
use latent_core::activation_runtime::{RuntimeLimits, RuntimePhase};
use latent_core::{BudgetProfile, ClockSample, EffectiveActivationBudget, ResourceBudget};
use wasmtime::{Engine, Linker, Module, StackCreator, Store};

#[cfg(feature = "development-rust-http-combined")]
mod combined;

#[cfg(feature = "development-stack-custody-witness")]
pub(super) mod residency;

#[cfg(all(
    feature = "development-stack-custody-witness",
    not(feature = "development-go-timer-overlap")
))]
mod stack_custody_allocation;

struct Signal;
impl latent_core::BudgetCancellationProbe for Signal {
    fn is_cancelled(&self) -> bool {
        false
    }
    fn cancelled(&self) -> latent_core::BoxFuture<'_, ()> {
        Box::pin(std::future::pending())
    }
    fn mark_terminal(&self) {}
}

fn owners(native: u32, memory: u64) -> (ActivationBudget, ActivationRuntime) {
    let limit = ResourceBudget {
        cpu_fuel: 10_000_000,
        memory_bytes: memory,
        wall_time_limit_millis: Some(5000),
        child_calls: 0,
        outbound_requests: 0,
        state_read_bytes: 0,
        state_write_bytes: 0,
        blob_read_bytes: 0,
        blob_write_bytes: 0,
        log_bytes: 0,
        effect_count: 0,
    };
    let grant = EffectiveActivationBudget::admit_profile_at(
        BudgetProfile::Phase3,
        &limit,
        &limit,
        &limit,
        None,
        ClockSample::system_now(),
    )
    .unwrap();
    let budget = ActivationBudget::with_profile(grant, BudgetProfile::Phase3).unwrap();
    budget
        .enable_descendants(latent_core::DelegationLimits::default(), Arc::new(Signal))
        .unwrap();
    let runtime = ActivationRuntime::new(
        budget.clone(),
        RuntimeLimits {
            tasks: 2,
            executors: 1,
            queued_work: 1,
            waits: 2,
            timers: 2,
            results: 1,
            native_owners: native,
        },
    )
    .unwrap();
    (budget, runtime)
}

fn module(engine: &Engine) -> Module {
    use wasm_encoder::*;
    let mut module = wasm_encoder::Module::new();
    let mut types = TypeSection::new();
    types.ty().function([], []);
    types.ty().function([], [ValType::I32]);
    module.section(&types);
    let mut imports = ImportSection::new();
    imports.import("host", "wait", EntityType::Function(0));
    module.section(&imports);
    let mut functions = FunctionSection::new();
    functions.function(1);
    module.section(&functions);
    let mut exports = ExportSection::new();
    exports.export("answer", ExportKind::Func, 1);
    module.section(&exports);
    let mut body = Function::new([]);
    body.instruction(&Instruction::Call(0))
        .instruction(&Instruction::I32Const(42))
        .instruction(&Instruction::End);
    let mut code = CodeSection::new();
    code.function(&body);
    module.section(&code);
    wasmtime::Module::new(engine, module.finish()).unwrap()
}

#[test]
fn original_native_and_memory_limits_reject_before_mapping_and_roll_back_unstarted_permits() {
    let (budget, runtime) = owners(1, 1024 * 1024);
    let context = StackContext::new(budget.clone(), runtime.clone(), 64 * 1024).unwrap();
    let before = budget.host_memory_bytes();
    assert!(StackContext::new(budget.clone(), runtime.clone(), 64 * 1024).is_err());
    assert_eq!(budget.host_memory_bytes(), before);
    assert_eq!(runtime.snapshot().owners[6], 1);
    context.cancel_unstarted();
    assert!(context.physically_retired());
    assert_eq!(runtime.snapshot().owners[6], 0);
    drop(context);
    runtime.retire().unwrap();
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
    assert_eq!(budget.outstanding_reservations(), 0);

    let (budget, runtime) = owners(1, 32 * 1024);
    assert!(StackContext::new(budget.clone(), runtime.clone(), 64 * 1024).is_err());
    assert_eq!(runtime.snapshot().owners[6], 0);
    runtime.retire().unwrap();
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
}

#[test]
fn allocator_requires_poll_scoped_owner_and_never_reuses_a_consumed_prestart_permit() {
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    let (budget, runtime) = owners(2, 1024 * 1024);
    let context = StackContext::new(budget.clone(), runtime.clone(), 64 * 1024).unwrap();
    let guard = PollGuard::enter(&context);
    let stack = Creator.new_stack(64 * 1024, true).unwrap();
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    let range = stack.range();
    let guard_range = stack.guard_range();
    assert_eq!(range.start, guard_range.end as usize);
    assert_eq!(range.end, stack.top() as usize);
    assert_eq!(range.end - range.start, 64 * 1024);
    assert_eq!(runtime.snapshot().owners[6], 1);
    drop(guard);
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    runtime.begin_drain();
    context.finish_logical().unwrap();
    assert!(!context.physically_retired());
    drop(stack);
    assert!(context.physically_retired());
    assert_eq!(runtime.snapshot().phase, RuntimePhase::Retired);
    drop(context);
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
}

#[test]
fn logical_finalization_cannot_hide_a_guest_owned_native_or_task_record() {
    for kind in [OwnerKind::Native, OwnerKind::Task] {
        let (budget, runtime) = owners(2, 1024 * 1024);
        let context = StackContext::new(budget.clone(), runtime.clone(), 64 * 1024).unwrap();
        let extra = runtime.register(kind, None).unwrap();
        runtime.begin_drain();
        let failure = context.finish_logical().unwrap_err();
        let observed = latent_core::diagnostic::ActivationDiagnostic::from_error(&failure);
        assert_eq!(
            observed,
            Some(
                latent_core::diagnostic::ActivationDiagnostic::runtime_owners_at_refusal(
                    if kind == OwnerKind::Task {
                        [1, 0, 0, 0, 0, 0, 0]
                    } else {
                        [0, 0, 0, 0, 0, 0, 1]
                    }
                )
            )
        );
        drop(extra);
        context.finish_logical().unwrap();
        drop(context);
        drop(runtime);
        assert_eq!(budget.host_memory_bytes(), 0);
    }
}

#[tokio::test]
async fn actual_wasmtime_pending_stack_keeps_original_lease_until_native_drop() {
    pending_stack(false).await;
}

#[tokio::test]
async fn cancelling_actual_pending_call_keeps_original_lease_until_native_drop() {
    pending_stack(true).await;
}

async fn pending_stack(cancel: bool) {
    #[cfg(feature = "development-stack-custody-witness")]
    let sampling = residency::Capture::start();
    let (budget, runtime) = owners(1, 4 * 1024 * 1024);
    let context = StackContext::new(budget.clone(), runtime.clone(), 64 * 1024).unwrap();
    let mut config = wasmtime::Config::new();
    config
        .async_stack_size(64 * 1024)
        .max_wasm_stack(32 * 1024)
        .with_host_stack(Arc::new(Creator));
    let engine = Engine::new(&config).unwrap();
    let (send, receive) = tokio::sync::oneshot::channel::<()>();
    let receive = Arc::new(Mutex::new(Some(receive)));
    let mut linker = Linker::new(&engine);
    linker
        .func_wrap_async("host", "wait", move |_, (): ()| {
            let receive = receive.lock().unwrap().take().unwrap();
            Box::new(async move {
                receive.await.unwrap();
                Ok(())
            })
        })
        .unwrap();
    let mut store = Store::new(&engine, ());
    let code = module(&engine);
    let call = async {
        let instance = linker.instantiate_async(&mut store, &code).await.unwrap();
        instance
            .get_typed_func::<(), i32>(&mut store, "answer")
            .unwrap()
            .call_async(&mut store, ())
            .await
            .unwrap()
    };
    let mut call = Box::pin(scoped(context.clone(), call).unwrap());
    std::future::poll_fn(|cx| {
        assert!(call.as_mut().poll(cx).is_pending());
        Poll::Ready(())
    })
    .await;
    assert_eq!(context.active.load(Ordering::Acquire), 1);
    assert_eq!(runtime.snapshot().owners[6], 1);
    assert!(budget.host_memory_bytes() > 64 * 1024);
    if cancel {
        drop(call);
        drop(send);
    } else {
        send.send(()).unwrap();
        assert_eq!(call.await, 42);
    }
    runtime.begin_drain();
    context.finish_logical().unwrap();
    drop(store);
    assert!(context.physically_retired());
    assert_eq!(runtime.snapshot().owners[6], 0);
    #[cfg(feature = "development-stack-custody-witness")]
    sampling.finish(if cancel { "cancel" } else { "resume" }, 1);
    drop(context);
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
    assert_eq!(budget.outstanding_reservations(), 0);
}

#[test]
fn controlled_profile_rejects_pooling_and_absent_runtime_and_binds_compatibility() {
    use crate::config::{DispatchMode, InstanceAllocator, WasmtimeConfig};
    let mut config = WasmtimeConfig {
        owned_native_stacks: true,
        ..WasmtimeConfig::default()
    };
    assert!(config.validate().is_err());
    config.activation_runtime = Some(RuntimeLimits {
        tasks: 1,
        executors: 1,
        queued_work: 1,
        waits: 1,
        timers: 1,
        results: 1,
        native_owners: 1,
    });
    assert!(config.validate().is_ok());
    let owned = config.configuration_digest(DispatchMode::Generic);
    config.owned_native_stacks = false;
    assert_ne!(owned, config.configuration_digest(DispatchMode::Generic));
    config.owned_native_stacks = true;
    config.instance_allocator = InstanceAllocator::Pooling;
    assert!(config.validate().is_err());
    config.instance_allocator = InstanceAllocator::OnDemand;
    config.owned_native_threads = true;
    assert!(config.validate().is_ok());
    let native = config.profile(DispatchMode::Generic);
    assert_eq!(
        native.configuration["host-abi-profile"],
        latent_core::PHASE3_HOST_ABI_V6.id
    );
    assert_eq!(
        native.configuration["native-thread-profile"],
        crate::host::native::PROFILE
    );
    config.owned_native_threads = false;
    let ordinary = config.profile(DispatchMode::Generic);
    assert_eq!(
        ordinary.configuration["host-abi-profile"],
        latent_core::PHASE3_HOST_ABI_V5.id
    );
    assert_ne!(
        native.configuration["configuration-digest"],
        ordinary.configuration["configuration-digest"]
    );
    config.owned_native_threads = true;
    config.owned_native_stacks = false;
    assert!(config.validate().is_err());
    config.owned_native_stacks = true;
    config.transactional_state = true;
    assert!(config.validate().is_err());
}

#[test]
fn child_total_start_capacity_survives_logical_completion_and_releases_only_after_store_drop() {
    let (budget, runtime) = owners(3, 4 * 1024 * 1024);
    let before_invalid = budget.host_memory_bytes();
    let invalid = StackContext::with_children(budget.clone(), runtime.clone(), 64 * 1024, 8192)
        .err()
        .unwrap();
    assert_eq!(invalid.message, "native-child-table-bound");
    assert_eq!(budget.host_memory_bytes(), before_invalid);
    assert_eq!(runtime.snapshot().owners[6], 0);
    let task = runtime.register(OwnerKind::Task, None).unwrap();
    let second_task = runtime.register(OwnerKind::Task, None).unwrap();
    let context =
        StackContext::with_children(budget.clone(), runtime.clone(), 64 * 1024, 2).unwrap();
    let guard = PollGuard::enter(&context);
    let root_stack = Creator.new_stack(64 * 1024, true).unwrap();
    context.reserve_child(task.token()).unwrap();
    let child_stack = Creator.new_stack(64 * 1024, true).unwrap();
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    context.reserve_child(second_task.token()).unwrap(); // A cached worker need not allocate.
    drop(task);
    let third_task = runtime.register(OwnerKind::Task, None).unwrap();
    let charged = budget.host_memory_bytes();
    let original_refusal = context.reserve_child(third_task.token()).unwrap_err();
    assert_eq!(original_refusal.code, PlatformErrorCode::ResourceExhausted);
    let diagnostic =
        latent_core::diagnostic::ActivationDiagnostic::from_error(&original_refusal).unwrap();
    assert_eq!(
        diagnostic.reason,
        latent_core::diagnostic::DiagnosticReason::NativeThreadStartLimit
    );
    assert_eq!(diagnostic.configured_bound, Some(2));
    assert_eq!(diagnostic.calculated_requirement, Some(3));
    assert_eq!(budget.host_memory_bytes(), charged);
    assert_eq!(runtime.snapshot().owners[6], 3);
    assert!(context.after_store_dropped().is_err()); // Live mappings never refund.
    drop(child_stack);
    assert_eq!(runtime.snapshot().owners[6], 2);
    drop(third_task);
    drop(second_task);
    runtime.begin_drain();
    context.finish_logical().unwrap(); // Native infrastructure remains charged.
    assert_eq!(runtime.snapshot().owners[6], 2);
    context.cancel_unstarted(); // Host-state drop cannot refund accepted cached capacity.
    drop(root_stack);
    assert_eq!(runtime.snapshot().owners[6], 1);
    assert!(!context.physically_retired());
    context.after_store_dropped().unwrap(); // Only the embedder's completed StoreDrop fence.
    assert_eq!(runtime.snapshot().owners[6], 0);
    assert!(context.physically_retired());
    drop(guard);
    drop(context);
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
    assert_eq!(budget.outstanding_reservations(), 0);
}

#[test]
fn copied_task_token_cannot_start_another_child_even_after_its_first_mapping_retires() {
    let (budget, runtime) = owners(3, 4 * 1024 * 1024);
    let task = runtime.register(OwnerKind::Task, None).unwrap();
    let token = task.token();
    let context =
        StackContext::with_children(budget.clone(), runtime.clone(), 64 * 1024, 2).unwrap();
    let guard = PollGuard::enter(&context);
    let root_stack = Creator.new_stack(64 * 1024, true).unwrap();
    context.reserve_child(token).unwrap();
    let child_stack = Creator.new_stack(64 * 1024, true).unwrap();
    let charged = budget.host_memory_bytes();
    let native = runtime.snapshot().owners[6];
    assert_eq!(
        context.reserve_child(token).unwrap_err().code,
        PlatformErrorCode::InvalidArgument,
    );
    assert_eq!(budget.host_memory_bytes(), charged);
    assert_eq!(runtime.snapshot().owners[6], native);
    drop(child_stack);
    let charged = budget.host_memory_bytes();
    assert_eq!(
        context.reserve_child(token).unwrap_err().code,
        PlatformErrorCode::InvalidArgument,
    );
    assert_eq!(budget.host_memory_bytes(), charged);
    assert_eq!(runtime.snapshot().owners[6], 1);
    drop(task);
    let next = runtime.register(OwnerKind::Task, None).unwrap();
    assert_ne!(token, next.token());
    context.reserve_child(next.token()).unwrap();
    drop(next);
    runtime.begin_drain();
    context.finish_logical().unwrap();
    drop(root_stack);
    context.after_store_dropped().unwrap();
    drop(guard);
    drop(context);
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
    assert_eq!(budget.outstanding_reservations(), 0);
}

#[test]
fn async_workers_share_original_native_and_memory_limits_and_retire_after_unmap() {
    let (budget, runtime) = owners(3, 2 * 1024 * 1024);
    let context =
        StackContext::with_async_workers(budget.clone(), runtime.clone(), 64 * 1024, 3).unwrap();
    let guard = PollGuard::enter(&context);
    let root = Creator.new_stack(64 * 1024, true).unwrap();
    let first = Creator.new_stack(64 * 1024, true).unwrap();
    let second = Creator.new_stack(64 * 1024, true).unwrap();
    assert_eq!(runtime.snapshot().owners[6], 3);
    let charged = budget.host_memory_bytes();
    assert!(charged > 3 * 64 * 1024 + 2 * CHILD_METADATA_ESCROW as u64);
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    assert_eq!(budget.host_memory_bytes(), charged);
    drop(root);
    assert_eq!(runtime.snapshot().owners[6], 2);
    // The original root token is gone. A remaining actual stack owns this
    // continuation during Closing; a stale saved root token cannot authorize it.
    runtime.begin_drain();
    let replacement = Creator.new_stack(64 * 1024, true).unwrap();
    assert_eq!(runtime.snapshot().owners[6], 3);
    context.finish_logical().unwrap();
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    drop(first);
    drop(second);
    assert!(!context.physically_retired());
    drop(replacement);
    assert!(context.physically_retired());
    assert_eq!(runtime.snapshot().phase, RuntimePhase::Retired);
    drop(guard);
    drop(context);
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
    assert_eq!(budget.outstanding_reservations(), 0);
}

#[test]
fn async_worker_memory_refusal_rolls_back_native_admission_before_mapping() {
    let (budget, runtime) = owners(16, 100 * 1024);
    let context =
        StackContext::with_async_workers(budget.clone(), runtime.clone(), 64 * 1024, 16).unwrap();
    let guard = PollGuard::enter(&context);
    let root = Creator.new_stack(64 * 1024, true).unwrap();
    let charged = budget.host_memory_bytes();
    assert!(Creator.new_stack(64 * 1024, true).is_err());
    assert_eq!(budget.host_memory_bytes(), charged);
    assert_eq!(runtime.snapshot().owners[6], 1);
    assert_eq!(context.active.load(Ordering::Acquire), 1);
    runtime.begin_drain();
    context.finish_logical().unwrap();
    drop(root);
    drop(guard);
    assert!(context.physically_retired());
    drop(context);
    drop(runtime);
    assert_eq!(budget.host_memory_bytes(), 0);
}

#[tokio::test]
async fn actual_nested_async_import_needs_an_engine_worker_without_a_c_thread_start() {
    for workers in [false, true] {
        #[cfg(feature = "development-stack-custody-witness")]
        let sampling = residency::Capture::start();
        let (budget, runtime) = owners(3, 4 * 1024 * 1024);
        let context = if workers {
            StackContext::with_async_workers(budget.clone(), runtime.clone(), 64 * 1024, 3)
        } else {
            StackContext::new(budget.clone(), runtime.clone(), 64 * 1024)
        }
        .unwrap();
        let mut config = wasmtime::Config::new();
        config
            .async_stack_size(64 * 1024)
            .max_wasm_stack(32 * 1024)
            .with_host_stack(Arc::new(Creator));
        let engine = Engine::new(&config).unwrap();
        let mut linker = Linker::<()>::new(&engine);
        let observed = runtime.clone();
        linker
            .func_wrap_async("host", "wait", move |mut caller, (): ()| {
                let observed = observed.clone();
                Box::new(async move {
                    let leaf = caller
                        .get_export("leaf")
                        .and_then(wasmtime::Extern::into_func)
                        .expect("closed test leaf");
                    assert_eq!(
                        leaf.typed::<(), i32>(&caller)?
                            .call_async(&mut caller, ())
                            .await?,
                        7
                    );
                    assert_eq!(observed.snapshot().owners[6], 2);
                    Ok(())
                })
            })
            .unwrap();
        let code = nested_module(&engine);
        let mut store = Store::new(&engine, ());
        let call = async {
            let instance = linker.instantiate_async(&mut store, &code).await?;
            instance
                .get_typed_func::<(), i32>(&mut store, "answer")?
                .call_async(&mut store, ())
                .await
        };
        let result = scoped(context.clone(), call).unwrap().await;
        if workers {
            assert_eq!(result.unwrap(), 42);
        } else {
            assert!(format!("{:#}", result.unwrap_err())
                .contains("native-stack-prestart-admission-required"));
        }
        runtime.begin_drain();
        context.finish_logical().unwrap();
        drop(store);
        context.after_store_dropped().unwrap();
        assert!(context.physically_retired());
        #[cfg(feature = "development-stack-custody-witness")]
        if workers {
            sampling.finish("nested", 2);
        } else {
            sampling.finish("refused", 1);
        }
        assert_eq!(runtime.snapshot().owners[6], 0);
        // This test's host closure retains a runtime handle to observe real
        // admission. End that separate lifetime before checking all metadata.
        drop(linker);
        drop(code);
        drop(engine);
        drop(context);
        drop(runtime);
        assert_eq!(budget.host_memory_bytes(), 0);
        assert_eq!(budget.outstanding_reservations(), 0);
    }
}

fn nested_module(engine: &Engine) -> Module {
    use wasm_encoder::*;
    let mut code = wasm_encoder::Module::new();
    let mut types = TypeSection::new();
    types.ty().function([], []);
    types.ty().function([], [ValType::I32]);
    code.section(&types);
    let mut imports = ImportSection::new();
    imports.import("host", "wait", EntityType::Function(0));
    code.section(&imports);
    let mut functions = FunctionSection::new();
    functions.function(1).function(1);
    code.section(&functions);
    let mut exports = ExportSection::new();
    exports
        .export("answer", ExportKind::Func, 1)
        .export("leaf", ExportKind::Func, 2);
    code.section(&exports);
    let mut parent = Function::new([]);
    parent
        .instruction(&Instruction::Call(0))
        .instruction(&Instruction::I32Const(42))
        .instruction(&Instruction::End);
    let mut leaf = Function::new([]);
    leaf.instruction(&Instruction::I32Const(7))
        .instruction(&Instruction::End);
    let mut bodies = CodeSection::new();
    bodies.function(&parent).function(&leaf);
    code.section(&bodies);
    wasmtime::Module::new(engine, code.finish()).unwrap()
}
