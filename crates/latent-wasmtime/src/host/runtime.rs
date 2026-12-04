//! Versioned activation-owned runtime bridge. Logical scheduling remains in
//! each maintained language runtime. Store access is bounded and never spans
//! the executor-neutral timer await; no thread sleeps for a guest timer.
use super::HostState;
use latent_capabilities::broker::{AuditProviderOutcome, CapabilityCallCost, ProviderCall};
use latent_component_bindings::host::activation::latent::runtime::activation as wit;
use latent_core::{
    activation_runtime::{
        ActivationRuntime, OwnerKind, RuntimeLimits, RuntimeOwner, RuntimePhase, RuntimeTimer,
        RuntimeToken, TimerWait,
    },
    HostMemoryReservation, PlatformError, PlatformErrorCode,
};
use latent_executor::{GuestInterruptionKind, PreparationReadWait};
use latent_policy::capability::ResourceTarget;
use std::{
    sync::Arc,
    time::{Duration, Instant},
};
use wasmtime::{
    component::{Accessor, InlineConcurrentHost, Linker},
    AsContextMut,
};

mod fixed_result;
pub(super) use fixed_result::Completion;
use fixed_result::FixedValue;
mod positive_timer_observer;
use positive_timer_observer::{Event as TimerEvent, Observer as TimerObserver};
mod owner_storage;

#[cfg(test)]
mod tests;

pub(crate) const CAPABILITY: &str = "latent:runtime/activation@0.1.0";
const STOP_OBSERVATION: Duration = Duration::from_millis(10);
// Per-allocation bookkeeping in the existing native accounting model; this is
// not a measurement or a bound on process RSS.
const BACKING_ALLOCATION_BOOKKEEPING: usize = 64;

fn backing_bytes<T>(count: usize) -> Option<u64> {
    if count == 0 || std::mem::size_of::<T>() == 0 {
        return Some(0);
    }
    std::alloc::Layout::array::<T>(count)
        .ok()?
        .size()
        .checked_add(BACKING_ALLOCATION_BOOKKEEPING)
        .and_then(|bytes| u64::try_from(bytes).ok())
}

/// Guards are held with actual Store-owned logical work. Tokens alone cannot
/// remove an owner, mint another activation, or establish native retirement.
pub(crate) struct Table {
    owners: Vec<RuntimeOwner>,
    owner_limit: usize,
    timers: Vec<RuntimeTimer>,
    runtime: ActivationRuntime,
    pub(crate) native_stacks: Option<crate::native_stacks::StackContextHandle>,
    timer_observer: Option<TimerObserver>,
    #[cfg(feature = "development-go-timer-overlap")]
    overlap: Option<crate::development_go_timer_overlap::Observer>,
    // All actual Vec backings and the other owned fields drop before refund.
    allocation: HostMemoryReservation,
}
impl Table {
    #[cfg(test)]
    fn new(
        budget: latent_core::ActivationBudget,
        limits: RuntimeLimits,
        timer_observer: Option<TimerObserver>,
    ) -> Result<Self, PlatformError> {
        Self::with_clock(budget, limits, timer_observer, None)
    }

    fn with_clock(
        budget: latent_core::ActivationBudget,
        limits: RuntimeLimits,
        timer_observer: Option<TimerObserver>,
        clock: Option<Arc<dyn latent_core::ActivationClock>>,
    ) -> Result<Self, PlatformError> {
        // The owners Vec is lazy; timer storage keeps its existing prepayment.
        // Validated runtime limits cap total owners at 8192.
        let owner_count = limits.total();
        let timer_count = limits.timers as usize;
        let (backings_bytes, bytes) = (|| {
            let timer_bytes = backing_bytes::<RuntimeTimer>(timer_count)?;
            let bytes =
                timer_bytes.checked_add(u64::try_from(std::mem::size_of::<Self>()).ok()?)?;
            Some((timer_bytes, bytes))
        })()
        .ok_or_else(|| {
            failure(
                PlatformErrorCode::ResourceExhausted,
                "runtime-table-allocation",
            )
        })?;
        let mut allocation = budget
            .reserve_host_memory(bytes)
            .map_err(|e| e.to_host_memory_error())?;
        let owners = Vec::new();
        let mut timers = Vec::new();
        timers.try_reserve_exact(timer_count).map_err(|_| {
            failure(
                PlatformErrorCode::ResourceExhausted,
                "runtime-timer-allocation",
            )
        })?;
        allocation.confirm_bytes(backings_bytes);
        // Pinned Global RawVec preserves the requested exact capacities.
        // No owner is published under an unexpected backing-size contract.
        if timers.capacity() != timer_count {
            return Err(failure(
                PlatformErrorCode::ResourceExhausted,
                "runtime-table-capacity",
            ));
        }
        let runtime = ActivationRuntime::with_clock(budget, limits, clock)?;
        let mut table = Self {
            owners,
            owner_limit: owner_count,
            timers,
            runtime,
            native_stacks: None,
            timer_observer,
            #[cfg(feature = "development-go-timer-overlap")]
            overlap: None,
            allocation,
        };
        table.allocation.confirm();
        Ok(table)
    }

    fn prepare_owner_slot(&mut self) -> Result<(), PlatformError> {
        self.prepare_owner_slot_with(owner_storage::allocate)
    }

    fn prepare_owner_slot_with(
        &mut self,
        allocate: impl FnOnce(usize) -> Result<Vec<RuntimeOwner>, ()>,
    ) -> Result<(), PlatformError> {
        if self.owners.len() < self.owners.capacity() {
            return Ok(());
        }
        let old_capacity = self.owners.capacity();
        if old_capacity >= self.owner_limit {
            return Err(failure(
                PlatformErrorCode::ResourceExhausted,
                "runtime-owner-allocation",
            ));
        }
        let capacity = old_capacity.saturating_mul(2).max(1).min(self.owner_limit);
        let old_bytes = backing_bytes::<RuntimeOwner>(old_capacity).ok_or_else(|| {
            failure(
                PlatformErrorCode::ResourceExhausted,
                "runtime-owner-allocation",
            )
        })?;
        let new_bytes = backing_bytes::<RuntimeOwner>(capacity).ok_or_else(|| {
            failure(
                PlatformErrorCode::ResourceExhausted,
                "runtime-owner-allocation",
            )
        })?;
        let previous = self.allocation.bytes();
        // Reserve the full replacement while the old backing remains charged.
        self.allocation
            .grow(new_bytes)
            .map_err(|e| e.to_host_memory_error())?;
        let mut replacement = match allocate(capacity) {
            Ok(replacement) => replacement,
            Err(()) => {
                self.allocation.shrink(previous);
                return Err(failure(
                    PlatformErrorCode::ResourceExhausted,
                    "runtime-owner-allocation",
                ));
            }
        };
        self.allocation.confirm();
        // No owner is dropped or recreated while moving into prepaid storage.
        replacement.append(&mut self.owners);
        let old = std::mem::replace(&mut self.owners, replacement);
        drop(old);
        self.allocation.shrink(previous + new_bytes - old_bytes);
        Ok(())
    }

    fn register_owner(
        &mut self,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
    ) -> Result<RuntimeToken, PlatformError> {
        self.register_owner_with_hook(
            kind,
            continuation,
            #[cfg(test)]
            || {},
        )
    }

    fn register_owner_with_hook(
        &mut self,
        kind: OwnerKind,
        continuation: Option<RuntimeToken>,
        #[cfg(test)] after_preflight: impl FnOnce(),
    ) -> Result<RuntimeToken, PlatformError> {
        if self.owners.len() == self.owners.capacity() {
            // The preflight grants nothing; register below rechecks under the
            // authoritative lock after the physical allocation has completed.
            self.runtime.preflight_registration(kind, continuation)?;
            #[cfg(test)]
            after_preflight();
            if let Err(failure) = self.prepare_owner_slot() {
                return Err(self
                    .runtime
                    .reject_storage_preparation(kind, continuation, failure));
            }
        }
        let owner = self.runtime.register(kind, continuation)?;
        let token = owner.token();
        self.owners.push(owner);
        Ok(token)
    }
    fn settle_owner(&mut self, token: RuntimeToken) -> Result<(), PlatformError> {
        let index = self
            .owners
            .iter()
            .position(|owner| owner.token() == token)
            .ok_or_else(|| failure(PlatformErrorCode::InvalidArgument, "runtime-token"))?;
        let before = self
            .timer_observer
            .as_ref()
            .map(|_| self.runtime.snapshot().owners[0]);
        drop(self.owners.swap_remove(index));
        if let Some(observer) = &self.timer_observer {
            observer.root_settled(token, before, self.runtime.snapshot().owners);
        }
        Ok(())
    }

    /// Existing original ledger, retained without allocating a replacement.
    /// Only the backend's completed physical Store retirement may use this to
    /// prove cleanup after a guest failed to settle its logical owners.
    pub(crate) fn retirement_runtime(&self) -> ActivationRuntime {
        self.runtime.clone()
    }

    pub(crate) fn finalize(&mut self) -> Result<(), PlatformError> {
        self.runtime.begin_drain();
        match &self.native_stacks {
            Some(stacks) => stacks.finish_logical(),
            None => self.runtime.retire(),
        }
    }
    #[cfg(feature = "development-go-timer-overlap")]
    pub(crate) fn development_export_finished(&self) {
        if let Some(observer) = &self.overlap {
            observer.export_finished();
        }
    }
}
impl Drop for Table {
    fn drop(&mut self) {
        if let Some(stacks) = &self.native_stacks {
            stacks.cancel_unstarted();
        }
        self.runtime.cancel();
        #[cfg(feature = "development-go-timer-overlap")]
        if let Some(observer) = &self.overlap {
            observer.report();
        }
    }
}

fn table(state: &mut HostState) -> Result<&mut Table, PlatformError> {
    let limits = state.runtime_limits.ok_or_else(|| {
        failure(
            PlatformErrorCode::Unavailable,
            "runtime-profile-unavailable",
        )
    })?;
    if state.runtime.is_none() {
        let observer = TimerObserver::for_activation(&state.context.activation_id.0);
        let created = Table::with_clock(
            state.accounting.budget().clone(),
            limits,
            observer,
            Some(Arc::clone(&state.clock)),
        )?;
        #[cfg(feature = "development-go-timer-overlap")]
        let created = {
            let mut created = created;
            if let Some(case) = crate::development_go_timer_overlap::Observer::select(
                &state.context.activation_id.0,
            ) {
                created.overlap = Some(crate::development_go_timer_overlap::Observer::new(
                    case,
                    state.accounting.budget(),
                )?);
            }
            created
        };
        state.runtime = Some(created);
    }
    let table = state.runtime.as_mut().expect("initialized table");
    table.runtime.check_live()?;
    Ok(table)
}
pub(super) fn native_context(
    state: &mut HostState,
) -> Result<crate::native_stacks::StackContextHandle, PlatformError> {
    let table = table(state)?;
    let context = table.native_stacks.clone().ok_or_else(|| {
        failure(
            PlatformErrorCode::Unavailable,
            "native-thread-profile-unavailable",
        )
    })?;
    Ok(context)
}
pub(crate) fn prepare_native_stack(
    state: &mut HostState,
    size: usize,
    maximum_children: usize,
    async_workers: bool,
    #[cfg(any(
        feature = "development-rust-http-combined",
        feature = "development-rust-worker-http"
    ))]
    combined: Option<(
        &crate::component_threading::Authentication,
        &latent_executor::PreparedComponent,
    )>,
) -> Result<crate::native_stacks::StackContextHandle, PlatformError> {
    let budget = state.accounting.budget().clone();
    let maximum_native = state.runtime_limits.map(|limits| limits.native_owners);
    let table = table(state)?;
    if table.native_stacks.is_some() {
        return Err(failure(
            PlatformErrorCode::Internal,
            "native-stack-context-already-created",
        ));
    }
    #[cfg(any(
        feature = "development-rust-http-combined",
        feature = "development-rust-worker-http"
    ))]
    if let Some((proof, descriptor)) = combined {
        let maximum = maximum_native.expect("initialized original runtime limits") as usize;
        if async_workers || maximum_children != maximum.saturating_sub(1) {
            return Err(failure(
                PlatformErrorCode::Internal,
                "native-stack-profile-conflict",
            ));
        }
        let context = crate::native_stacks::StackContext::with_combined_http(
            budget,
            table.runtime.clone(),
            size,
            maximum,
            proof,
            descriptor,
        )?;
        table.native_stacks = Some(context.clone());
        return Ok(context);
    }
    let context = if async_workers {
        if maximum_children != 0 {
            return Err(failure(
                PlatformErrorCode::Internal,
                "native-stack-profile-conflict",
            ));
        }
        crate::native_stacks::StackContext::with_async_workers(
            budget,
            table.runtime.clone(),
            size,
            maximum_native.expect("initialized original runtime limits") as usize,
        )?
    } else if maximum_children == 0 {
        crate::native_stacks::StackContext::new(budget, table.runtime.clone(), size)?
    } else {
        crate::native_stacks::StackContext::with_children(
            budget,
            table.runtime.clone(),
            size,
            maximum_children,
        )?
    };
    table.native_stacks = Some(context.clone());
    Ok(context)
}

fn authorize(state: &HostState, operation: &str) -> Result<ProviderCall, PlatformError> {
    authorize_for(state, CAPABILITY, operation, ResourceTarget::Clock)
}

pub(super) fn authorize_for(
    state: &HostState,
    capability: &str,
    operation: &str,
    target: ResourceTarget<'_>,
) -> Result<ProviderCall, PlatformError> {
    check_runtime_stop(state)?;
    // This exact capability/operation requires its own binding and grant.
    // Permission for either clock-read interface does not match this contract.
    // Match the installed activation-owned-v1 profile's mandatory host-call
    // charge before dispatch. Logical runtime work keeps its separate charges
    // on the same original ledger; ownership limits do not fund a host call.
    let cost =
        CapabilityCallCost::new(128).with_charge(latent_core::BudgetDimension::CpuFuel, 100)?;
    state
        .capabilities
        .begin_typed(capability, operation, target, &[], cost)?
        .ok_or_else(|| {
            failure(
                PlatformErrorCode::PermissionDenied,
                "runtime-grant-required",
            )
        })
}

fn check_runtime_stop(state: &HostState) -> Result<(), PlatformError> {
    if let Some(stop) = &state.runtime_stop {
        if let Some(kind) = stop.observe() {
            return Err(failure(
                if kind == GuestInterruptionKind::DeadlineExceeded {
                    PlatformErrorCode::DeadlineExceeded
                } else {
                    PlatformErrorCode::Cancelled
                },
                "runtime-stopped",
            ));
        }
    }
    Ok(())
}

fn synchronous<T>(
    state: &mut HostState,
    operation: &str,
    execute: impl FnOnce(&mut Table) -> Result<T, PlatformError>,
) -> Completion<Result<T, wit::Error>>
where
    Result<T, wit::Error>: FixedValue,
{
    let started = Instant::now();
    let admission = authorize(state, operation);
    finish_synchronous(state, operation, started, admission, execute)
}

fn finish_synchronous<T>(
    state: &mut HostState,
    operation: &str,
    started: Instant,
    admission: Result<ProviderCall, PlatformError>,
    execute: impl FnOnce(&mut Table) -> Result<T, PlatformError>,
) -> Completion<Result<T, wit::Error>>
where
    Result<T, wit::Error>: FixedValue,
{
    let mut call = match admission {
        Ok(call) => call,
        Err(error) => {
            #[cfg(feature = "development-test-host")]
            observe_borrow_registration_refusal(state, operation, &error);
            return Completion::new(Err(convert(error)), None);
        }
    };
    #[cfg(feature = "development-go-lazy-owner-observer")]
    let selected = crate::development_go_lazy_owner_observer::selected(
        &state.context.activation_id.0,
        operation,
    );
    #[cfg(feature = "development-go-lazy-owner-observer")]
    let original_budget = selected.then(|| state.accounting.budget().clone());
    #[cfg(feature = "development-go-lazy-owner-observer")]
    let table_preexisting = state.runtime.is_some();
    #[cfg(feature = "development-go-lazy-owner-observer")]
    let mut owned = None;
    let result = table(state).and_then(|table| {
        #[cfg(feature = "development-go-lazy-owner-observer")]
        let owner_count_before = table.owners.len();
        let result = execute(table);
        #[cfg(feature = "development-go-lazy-owner-observer")]
        if let (Some(budget), Ok(_)) = (&original_budget, &result) {
            let snapshot = table.runtime.snapshot();
            owned = Some(crate::development_go_lazy_owner_observer::Owner {
                before: owner_count_before,
                after: table.owners.len(),
                capacity: table.owners.capacity(),
                tasks: snapshot.owners[0],
                other_owners: snapshot.owners[1..].iter().copied().sum(),
                live_token: table
                    .owners
                    .first()
                    .is_some_and(|owner| owner.token().id != 0),
                same_original_budget: table.allocation.is_from_budget(budget),
            });
        }
        result
    });
    #[cfg(feature = "development-go-lazy-owner-observer")]
    if let (Some(budget), Some(owner)) = (original_budget, owned) {
        crate::development_go_lazy_owner_observer::record(
            crate::development_go_lazy_owner_observer::Snapshot {
                calls: 0,
                table_preexisting,
                granted_bytes: budget.granted().memory_bytes,
                owner,
            },
        );
    }
    if let Err(error) = &result {
        observe_runtime_refusal(state, error);
    }
    #[cfg(feature = "development-test-host")]
    if let Err(error) = &result {
        observe_borrow_registration_refusal(state, operation, error);
    }
    let _ = call.record_provider_outcome(AuditProviderOutcome::HostCompleted);
    state.record_host_call(started);
    Completion::new(result.map_err(convert), Some(call))
}

pub(super) fn observe_runtime_refusal(state: &HostState, error: &PlatformError) {
    if let Some(session) = &state.capabilities.session {
        session.observe_runtime_refusal(error);
    }
}

#[cfg(feature = "development-test-host")]
fn observe_borrow_registration_refusal(
    state: &mut HostState,
    operation: &str,
    error: &PlatformError,
) {
    if operation != "register" || state.development_borrow_admission.is_none() {
        return;
    }
    let runtime = state.runtime.as_ref().map(|table| table.runtime.snapshot());
    let remaining = state.accounting.budget().remaining_at(Instant::now());
    let granted = state.accounting.budget().granted();
    state
        .development_borrow_admission
        .as_mut()
        .expect("selected original HostState")
        .refused(error, runtime, state.runtime_limits, granted, &remaining);
}

#[expect(
    clippy::too_many_lines,
    reason = "register the eleven authoritative operations together, with explicit sync and async ABI shapes"
)]
pub(crate) fn install(linker: &mut Linker<HostState>) -> wasmtime::Result<()> {
    use latent_capabilities::broker::HostTaskTransition;
    macro_rules! sync {
        ($name:literal, $args:pat, $ty:ty, $execute:expr $(, $register_kind:expr)?) => {
            linker
                .instance(CAPABILITY)?
                .func_wrap_ready($name, |mut store, $args: $ty| {
                    super::service::checkpoint(&mut store)?;
                    #[cfg(feature = "development-test-host")]
                    {
                        $(if let Some(observer) = &mut store.data_mut().development_borrow_admission {
                            observer.prepare_register(owner_kind($register_kind));
                        })?
                    }
                    let result = synchronous(store.data_mut(), $name, $execute);
                    super::service::synchronize(&mut store)?;
                    Ok((result,))
                })?;
        };
    }
    sync!(
        "register",
        (kind, continuation),
        (wit::OwnerKind, Option<wit::Token>),
        |table| {
            let kind = owner_kind(kind);
            let parent = continuation.map(token);
            let value = table.register_owner(kind, parent)?;
            if let Some(observer) = &mut table.timer_observer {
                observer.root_admitted(kind, parent, value, table.runtime.snapshot().owners);
            }
            #[cfg(feature = "development-go-timer-overlap")]
            if let Some(observer) = &table.overlap {
                observer.task(kind, value, parent);
            }
            Ok(wit::Token {
                generation: value.generation,
                id: value.id,
            })
        },
        kind
    );
    for transition in [
        HostTaskTransition::Park,
        HostTaskTransition::Wake,
        HostTaskTransition::Settle,
    ] {
        linker.instance(CAPABILITY)?.func_wrap_async(
            transition.operation(),
            move |mut store, (owner,): (wit::Token,)| {
                Box::new(async move {
                    super::service::checkpoint(&mut store)?;
                    let started = Instant::now();
                    let pending = {
                        let state = store.data();
                        state
                            .capabilities
                            .session
                            .as_ref()
                            .zip(state.currentness_read_wait.as_ref())
                            .map(|(session, wait)| {
                                check_runtime_stop(state).map(|()| {
                                    session
                                        .prepare_host_task_transition(transition, Arc::clone(wait))
                                })
                            })
                    };
                    let admission = match pending {
                        Some(Ok(pending)) => pending.await,
                        Some(Err(error)) => Err(error),
                        None => authorize(store.data(), transition.operation()),
                    };
                    let result = finish_synchronous(
                        store.data_mut(),
                        transition.operation(),
                        started,
                        admission,
                        |table| {
                            let owner = token(owner);
                            match transition {
                                HostTaskTransition::Park => {
                                    table.runtime.park(owner)?;
                                    #[cfg(feature = "development-go-timer-overlap")]
                                    if let Some(observer) = &table.overlap {
                                        observer.park(owner, table.runtime.snapshot().owners[3]);
                                    }
                                }
                                HostTaskTransition::Wake => {
                                    if !table.runtime.wake(owner) {
                                        return Err(failure(
                                            PlatformErrorCode::InvalidArgument,
                                            "runtime-token",
                                        ));
                                    }
                                    #[cfg(feature = "development-go-timer-overlap")]
                                    if let Some(observer) = &table.overlap {
                                        observer.wake(owner);
                                    }
                                }
                                HostTaskTransition::Settle => table.settle_owner(owner)?,
                            }
                            Ok(())
                        },
                    );
                    super::service::synchronize(&mut store)?;
                    Ok((result,))
                })
            },
        )?;
    }
    sync!("close", (), (), |table| {
        table.runtime.close();
        if let Some(observer) = &table.timer_observer {
            observer.record(TimerEvent::RootClose, table.runtime.snapshot().owners);
        }
        Ok(())
    });
    sync!("observe", (), (), |table| {
        let snapshot = table.runtime.snapshot();
        #[cfg(feature = "development-go-timer-overlap")]
        if let Some(observer) = &table.overlap {
            observer.fired_probe(snapshot.owners[3], snapshot.owners[4]);
        }
        Ok(wit::Observation {
            phase: phase(snapshot.phase),
            tasks: snapshot.owners[0],
            executors: snapshot.owners[1],
            queued_work: snapshot.owners[2],
            waits: snapshot.owners[3],
            timers: snapshot.owners[4],
            results: snapshot.owners[5],
            native_owners: snapshot.owners[6],
            parked_tasks: snapshot.parked_tasks,
            managed_idle_workers: snapshot.managed_idle_workers,
            native_memory_bytes: snapshot.host_memory_bytes,
            admission_failures: snapshot.admission_failures,
            stale_wakes: snapshot.stale_wakes,
        })
    });
    linker.instance(CAPABILITY)?.func_wrap_ready(
        "timer-start",
        |mut store, (delay, period, continuation): (u64, Option<u64>, Option<wit::Token>)| {
            super::service::checkpoint(&mut store)?;
            let first = store
                .data()
                .clock
                .monotonic_now()
                .checked_add(Duration::from_nanos(delay));
            let result = synchronous(store.data_mut(), "timer-start", |table| {
                let first = first.ok_or_else(|| {
                    failure(PlatformErrorCode::InvalidArgument, "runtime-timer-range")
                })?;
                let parent = continuation.map(token);
                let timer = RuntimeTimer::new(
                    &table.runtime,
                    first,
                    period.map(Duration::from_nanos),
                    parent,
                )?;
                let value = timer.token();
                table.timers.push(timer);
                #[cfg(feature = "development-go-timer-overlap")]
                if let Some(observer) = &table.overlap {
                    observer.timer_start(value, parent, period);
                }
                if let Some(observer) = &table.timer_observer {
                    observer.record(TimerEvent::StartAccepted, table.runtime.snapshot().owners);
                }
                Ok(wit::Token {
                    generation: value.generation,
                    id: value.id,
                })
            });
            super::service::synchronize(&mut store)?;
            Ok((result,))
        },
    )?;
    sync!("timer-stop", (timer,), (wit::Token,), |table| {
        let token = token(timer);
        let index = table
            .timers
            .iter()
            .position(|timer| timer.token() == token)
            .ok_or_else(|| failure(PlatformErrorCode::InvalidArgument, "runtime-timer-token"))?;
        let timer = table.timers.swap_remove(index);
        timer.close();
        #[cfg(feature = "development-go-timer-overlap")]
        if let Some(observer) = &table.overlap {
            observer.timer_stop(token, table.runtime.snapshot().owners[3]);
        }
        drop(timer);
        Ok(())
    });
    linker
        .instance(CAPABILITY)?
        .func_wrap_concurrent_inline("timer-next", TimerNext)?;
    for operation in ["wait-for", "wait-until"] {
        linker
            .instance(CAPABILITY)?
            .func_wrap_concurrent_inline(operation, RuntimeWait { operation })?;
    }
    Ok(())
}

struct TimerNext;
impl InlineConcurrentHost<HostState, (wit::Token,), (Completion<Result<u64, wit::Error>>,)>
    for TimerNext
{
    async fn invoke<'a>(
        &'a self,
        access: &'a Accessor<HostState>,
        (timer,): (wit::Token,),
    ) -> wasmtime::Result<(Completion<Result<u64, wit::Error>>,)> {
        let started = Instant::now();
        let PreparedWait {
            result: prepared,
            failed_call,
        } = access.with(|mut access| {
            let mut store = access.as_context_mut();
            super::service::checkpoint(&mut store)?;
            let prepared = prepare_timer_next(store.data_mut(), token(timer));
            super::service::synchronize(&mut store)?;
            Ok::<_, wasmtime::Error>(prepared)
        })?;
        let (result, call) = match prepared {
            Ok(mut wait) => {
                let result = wait.run().await;
                #[cfg(feature = "development-go-timer-overlap")]
                if let Some(overlap) = &mut wait.overlap {
                    overlap.returned = true;
                }
                let _ = wait
                    .call
                    .record_provider_outcome(AuditProviderOutcome::HostCompleted);
                (result.map_err(convert), Some(wait.call))
            }
            Err(error) => completed_failure(error, failed_call),
        };
        access.with(|mut access| {
            let mut store = access.as_context_mut();
            super::service::checkpoint(&mut store)?;
            super::service::synchronize(&mut store)?;
            store.data_mut().record_host_call(started);
            Ok((Completion::new(result, call),))
        })
    }
}

struct RuntimeWait {
    operation: &'static str,
}
impl
    InlineConcurrentHost<
        HostState,
        (u64, Option<wit::Token>),
        (Completion<Result<(), wit::Error>>,),
    > for RuntimeWait
{
    async fn invoke<'a>(
        &'a self,
        access: &'a Accessor<HostState>,
        (value, continuation): (u64, Option<wit::Token>),
    ) -> wasmtime::Result<(Completion<Result<(), wit::Error>>,)> {
        let started = Instant::now();
        let PreparedWait {
            result: prepared,
            failed_call,
        } = access.with(|mut access| {
            let mut store = access.as_context_mut();
            super::service::checkpoint(&mut store)?;
            let prepared = prepare_wait(
                store.data_mut(),
                self.operation,
                value,
                continuation.map(token),
            );
            super::service::synchronize(&mut store)?;
            Ok::<_, wasmtime::Error>(prepared)
        })?;
        let (result, call) = match prepared {
            Ok(mut wait) => {
                let result = wait.run().await;
                let _ = wait
                    .call
                    .record_provider_outcome(AuditProviderOutcome::HostCompleted);
                (result.map(|_| ()).map_err(convert), Some(wait.call))
            }
            Err(error) => completed_failure(error, failed_call),
        };
        access.with(|mut access| {
            let mut store = access.as_context_mut();
            super::service::checkpoint(&mut store)?;
            super::service::synchronize(&mut store)?;
            store.data_mut().record_host_call(started);
            Ok((Completion::new(result, call),))
        })
    }
}

struct WaitingTimer {
    runtime: ActivationRuntime,
    _owner: Option<RuntimeOwner>,
    timer_wait: Option<TimerWait>,
    // Struct fields drop in declaration order, including after `call` is moved
    // out. Thus the observer runs after the original TimerWait destruction.
    #[cfg(feature = "development-go-timer-overlap")]
    overlap: Option<OverlapCompletion>,
    wait_observer: Option<TimerObserver>,
    wait_observed: bool,
    wait: Arc<dyn PreparationReadWait>,
    clock: Arc<dyn latent_core::ActivationClock>,
    stop: Arc<crate::containment::StopControl>,
    requested: Instant,
    call: ProviderCall,
}

#[cfg(feature = "development-go-timer-overlap")]
struct OverlapCompletion {
    observer: crate::development_go_timer_overlap::Observer,
    token: RuntimeToken,
    barrier_done: bool,
    returned: bool,
}

#[cfg(feature = "development-go-timer-overlap")]
impl Drop for OverlapCompletion {
    fn drop(&mut self) {
        if self.returned {
            self.observer.next_finished(self.token);
        }
        self.observer.report_wait_drop(self.token, self.returned);
    }
}
struct PreparedWait {
    result: Result<WaitingTimer, PlatformError>,
    failed_call: Option<ProviderCall>,
}
fn completed_failure<T>(
    error: PlatformError,
    mut call: Option<ProviderCall>,
) -> (Result<T, wit::Error>, Option<ProviderCall>) {
    if let Some(call) = call.as_mut() {
        let _ = call.record_provider_outcome(AuditProviderOutcome::HostCompleted);
    }
    (Err(convert(error)), call)
}
fn prepare_wait(
    state: &mut HostState,
    operation: &str,
    value: u64,
    continuation: Option<RuntimeToken>,
) -> PreparedWait {
    let mut call = match authorize(state, operation) {
        Ok(call) => Some(call),
        Err(error) => {
            return PreparedWait {
                result: Err(error),
                failed_call: None,
            };
        }
    };
    let result = (|| {
        let wait = state.currentness_read_wait.clone().ok_or_else(|| {
            failure(
                PlatformErrorCode::Unavailable,
                "runtime-timer-provider-unavailable",
            )
        })?;
        let stop = state.runtime_stop.clone().ok_or_else(|| {
            failure(
                PlatformErrorCode::Unavailable,
                "runtime-stop-owner-unavailable",
            )
        })?;
        let clock = Arc::clone(&state.clock);
        let sample = clock.sample();
        let elapsed = if operation == "wait-for" {
            Duration::from_nanos(value)
        } else {
            Duration::from_millis(value.saturating_sub(sample.unix_millis()))
        };
        let requested = sample.monotonic().checked_add(elapsed).ok_or_else(|| {
            failure(
                PlatformErrorCode::InvalidArgument,
                "runtime-timer-out-of-range",
            )
        })?;
        let table = table(state)?;
        let runtime = table.runtime.clone();
        let wait_observer = table.timer_observer.filter(|_| operation == "wait-for");
        let owner = runtime.register(OwnerKind::Timer, continuation)?;
        Ok(WaitingTimer {
            runtime,
            _owner: Some(owner),
            timer_wait: None,
            #[cfg(feature = "development-go-timer-overlap")]
            overlap: None,
            wait_observer,
            wait_observed: false,
            wait,
            clock,
            stop,
            requested,
            call: call.take().expect("original accepted runtime call"),
        })
    })();
    // A failed timer preparation has no pending producer, but its accepted
    // call still owns the fixed error result through actual canonical lowering.
    if let Err(error) = &result {
        observe_runtime_refusal(state, error);
    }
    PreparedWait {
        result,
        failed_call: call,
    }
}
fn prepare_timer_next(state: &mut HostState, token: RuntimeToken) -> PreparedWait {
    let mut call = match authorize(state, "timer-next") {
        Ok(call) => Some(call),
        Err(error) => {
            return PreparedWait {
                result: Err(error),
                failed_call: None,
            };
        }
    };
    let result = (|| {
        let wait = state.currentness_read_wait.clone().ok_or_else(|| {
            failure(
                PlatformErrorCode::Unavailable,
                "runtime-timer-provider-unavailable",
            )
        })?;
        let stop = state.runtime_stop.clone().ok_or_else(|| {
            failure(
                PlatformErrorCode::Unavailable,
                "runtime-stop-owner-unavailable",
            )
        })?;
        let clock = Arc::clone(&state.clock);
        let table = table(state)?;
        let timer = table
            .timers
            .iter()
            .find(|timer| timer.token() == token)
            .ok_or_else(|| failure(PlatformErrorCode::InvalidArgument, "runtime-timer-token"))?;
        let timer_wait = timer.begin_wait()?;
        #[cfg(feature = "development-go-timer-overlap")]
        let overlap = table.overlap.as_ref().and_then(|observer| {
            observer
                .next(token, table.runtime.snapshot().owners[3])
                .then(|| OverlapCompletion {
                    observer: observer.clone(),
                    token,
                    barrier_done: false,
                    returned: false,
                })
        });
        if let Some(observer) = &table.timer_observer {
            observer.record(TimerEvent::NextEntered, table.runtime.snapshot().owners);
        }
        let requested = timer_wait.requested();
        Ok(WaitingTimer {
            runtime: table.runtime.clone(),
            _owner: None,
            timer_wait: Some(timer_wait),
            #[cfg(feature = "development-go-timer-overlap")]
            overlap,
            // Existing timer-start/next observations remain byte-identical.
            wait_observer: None,
            wait_observed: false,
            wait,
            clock,
            stop,
            requested,
            call: call.take().expect("original accepted runtime call"),
        })
    })();
    if let Err(error) = &result {
        observe_runtime_refusal(state, error);
    }
    PreparedWait {
        result,
        failed_call: call,
    }
}
fn complete_elapsed_wait(
    runtime: &ActivationRuntime,
    timer: Option<&mut TimerWait>,
    plain_owner: Option<RuntimeToken>,
    now: Instant,
) -> Result<u64, PlatformError> {
    match timer {
        Some(timer) => timer.complete(now),
        None => {
            let owner = plain_owner
                .ok_or_else(|| failure(PlatformErrorCode::Internal, "runtime-plain-wait-owner"))?;
            runtime.commit_elapsed_timer_readiness(owner)?;
            Ok(0)
        }
    }
}

impl WaitingTimer {
    async fn run(&mut self) -> Result<u64, PlatformError> {
        loop {
            // Cancellation/root deadline are observed before requested elapsed
            // success, including the boundary at which both become ready.
            if let Some(kind) = self.stop.observe() {
                self.runtime.cancel();
                return Err(failure(
                    if kind == GuestInterruptionKind::DeadlineExceeded {
                        PlatformErrorCode::DeadlineExceeded
                    } else {
                        PlatformErrorCode::Cancelled
                    },
                    "runtime-timer-stopped",
                ));
            }
            let now = self.clock.monotonic_now();
            if now >= self.call.deadline() {
                return Err(failure(
                    PlatformErrorCode::DeadlineExceeded,
                    "runtime-timer-deadline",
                ));
            }
            if let Err(error) = self.call.recheck_authority() {
                if latent_capabilities::broker::is_authority_bookkeeping_busy(&error) {
                    // Only an authority bookkeeping fence may be observed
                    // again. Keep the accepted call and original deadline;
                    // requested elapsed success still needs current authority.
                    self.wait
                        .wait_until_owned(
                            self.call.deadline().min(now + STOP_OBSERVATION),
                            self.call.budget_accounting(),
                        )?
                        .await;
                    continue;
                }
                if matches!(
                    error.code,
                    PlatformErrorCode::PermissionDenied
                        | PlatformErrorCode::AdmissionRejected
                        | PlatformErrorCode::Cancelled
                ) {
                    self.runtime.cancel();
                    self.stop.cancel_for_revocation();
                    return Err(failure(
                        PlatformErrorCode::Cancelled,
                        "runtime-timer-revoked",
                    ));
                }
                // A narrower broker deadline or unavailable authority is not
                // root cancellation. Preserve its structured failure.
                return Err(error);
            }
            if self.timer_wait.as_ref().is_some_and(TimerWait::is_closed) {
                #[cfg(feature = "development-go-timer-overlap")]
                if let Some(overlap) = &mut self.overlap {
                    if !overlap.barrier_done && !overlap.observer.is_fired() {
                        overlap.barrier_done = true;
                        overlap
                            .observer
                            .wait_for_second_park(
                                overlap.token,
                                self.wait.as_ref(),
                                self.call.budget_accounting(),
                                self.call.deadline(),
                                self.stop.as_ref(),
                            )
                            .await;
                        // Re-run the original stop, deadline and authority
                        // checks; the witness never supplies a timer result.
                        continue;
                    }
                }
                return Err(failure(
                    PlatformErrorCode::Cancelled,
                    "runtime-timer-closed",
                ));
            }
            self.runtime.check_live()?;
            let now = self.clock.monotonic_now();
            if now >= self.call.deadline() {
                return Err(failure(
                    PlatformErrorCode::DeadlineExceeded,
                    "runtime-timer-deadline",
                ));
            }
            if now >= self.requested {
                #[cfg(feature = "development-go-timer-overlap")]
                if let Some(overlap) = &mut self.overlap {
                    if !overlap.barrier_done && overlap.observer.is_fired() {
                        overlap.barrier_done = true;
                        overlap
                            .observer
                            .wait_for_fired_probe(
                                overlap.token,
                                self.wait.as_ref(),
                                self.call.budget_accounting(),
                                self.call.deadline(),
                                self.stop.as_ref(),
                            )
                            .await;
                        // Re-run stop, deadline and authority checks. This is
                        // only a scheduling gate; it never supplies a result.
                        continue;
                    }
                }
                return complete_elapsed_wait(
                    &self.runtime,
                    self.timer_wait.as_mut(),
                    self._owner.as_ref().map(RuntimeOwner::token),
                    now,
                );
            }
            let next = self
                .requested
                .min(self.call.deadline())
                .min(now + STOP_OBSERVATION);
            let mut wait = self
                .wait
                .wait_until_owned(next, self.call.budget_accounting())?;
            std::future::poll_fn(|context| {
                positive_timer_observer::poll_pending(
                    std::pin::Pin::new(&mut wait),
                    context,
                    &mut self.wait_observed,
                    || {
                        if let Some(observer) = &self.wait_observer {
                            observer
                                .record(TimerEvent::WaitPending, self.runtime.snapshot().owners);
                        }
                        #[cfg(feature = "development-go-timer-overlap")]
                        if let Some(overlap) = &self.overlap {
                            overlap.observer.next_pending(overlap.token);
                        }
                    },
                )
            })
            .await;
        }
    }
}

pub(super) fn token(value: wit::Token) -> RuntimeToken {
    RuntimeToken {
        generation: value.generation,
        id: value.id,
    }
}
fn owner_kind(value: wit::OwnerKind) -> OwnerKind {
    match value {
        wit::OwnerKind::Task => OwnerKind::Task,
        wit::OwnerKind::ManagedIdleWorker => OwnerKind::ManagedIdleWorker,
        wit::OwnerKind::Executor => OwnerKind::Executor,
        wit::OwnerKind::QueuedWork => OwnerKind::QueuedWork,
        wit::OwnerKind::Wait => OwnerKind::Wait,
        wit::OwnerKind::Timer => OwnerKind::Timer,
        wit::OwnerKind::Result => OwnerKind::Result,
        wit::OwnerKind::Native => OwnerKind::Native,
    }
}
fn phase(value: RuntimePhase) -> wit::Phase {
    match value {
        RuntimePhase::Running => wit::Phase::Running,
        RuntimePhase::Waiting => wit::Phase::Waiting,
        RuntimePhase::Closing => wit::Phase::Closing,
        RuntimePhase::Draining => wit::Phase::Draining,
        RuntimePhase::Cancelling => wit::Phase::Cancelling,
        RuntimePhase::Retired => wit::Phase::Retired,
    }
}
pub(super) fn convert(value: PlatformError) -> wit::Error {
    let code = value.code;
    // Own and discard private diagnostics before exposing the frozen WIT enum.
    drop(value);
    match code {
        PlatformErrorCode::Unavailable => wit::Error::Unavailable,
        PlatformErrorCode::PermissionDenied | PlatformErrorCode::AdmissionRejected => {
            wit::Error::PermissionDenied
        }
        PlatformErrorCode::ResourceExhausted => wit::Error::ResourceExhausted,
        PlatformErrorCode::Cancelled => wit::Error::Cancelled,
        PlatformErrorCode::DeadlineExceeded => wit::Error::Deadline,
        PlatformErrorCode::InvalidArgument => wit::Error::InvalidToken,
        _ => wit::Error::InvalidState,
    }
}
fn failure(code: PlatformErrorCode, reason: &str) -> PlatformError {
    crate::containment::platform_error(code, reason, false)
}
