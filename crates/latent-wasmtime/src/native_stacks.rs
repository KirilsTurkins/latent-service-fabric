//! Actual native stack allocation owns its original activation reservation.
//!
//! The root is admitted before Store fuel initialization. Canonical C threads
//! require explicit pre-start admission. The ordinary async profile separately
//! admits engine worker fibers under a live stack owner and the same ledgers.
#![allow(unsafe_code)]

use std::cell::RefCell;
use std::future::Future;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll};

use latent_core::activation_runtime::{ActivationRuntime, OwnerKind, RuntimeOwner};
use latent_core::{ActivationBudget, HostMemoryReservation, PlatformError, PlatformErrorCode};

// A conservative per-start metadata escrow, not a measured allocator cost.
// Qualification records the pinned engine's actual cold/parked/native costs.
pub(crate) const CHILD_METADATA_ESCROW: usize = 8192;

mod children;
#[cfg(any(
    feature = "development-rust-http-combined",
    feature = "development-rust-worker-http"
))]
mod combined;
mod workers;

thread_local! {
    // Only an internal Future poll installs this allocation context. It carries
    // the original ledger, not a process-global quota or an application grant.
    static CURRENT: RefCell<Option<StackContextHandle>> = const { RefCell::new(None) };
}

/// Strong-only custody keeps the original metadata reservation in the value
/// until its private Arc backing has been physically freed. No Weak or raw Arc
/// escapes, so one final concurrent drop receives the value after deallocation.
pub(crate) struct StackContextHandle(Option<Arc<StackContext>>);

impl StackContextHandle {
    pub(crate) fn with_metrics(
        mut self,
        metrics: Option<latent_capabilities::broker::NativeStackMetrics>,
    ) -> Self {
        let context = self
            .0
            .as_mut()
            .and_then(Arc::get_mut)
            .expect("new stack context");
        context.metrics = metrics;
        self
    }

    fn new(context: StackContext) -> Self {
        Self(Some(Arc::new(context)))
    }
}

impl Clone for StackContextHandle {
    fn clone(&self) -> Self {
        Self(Some(Arc::clone(
            self.0.as_ref().expect("live stack context"),
        )))
    }
}

impl std::ops::Deref for StackContextHandle {
    type Target = StackContext;

    fn deref(&self) -> &Self::Target {
        self.0.as_deref().expect("live stack context")
    }
}

impl Drop for StackContextHandle {
    fn drop(&mut self) {
        if let Some(context) = self.0.take() {
            drop(Arc::into_inner(context));
        }
    }
}

struct Permit {
    _owner: RuntimeOwner,
    _worker_metadata: Option<HostMemoryReservation>,
    #[cfg_attr(
        not(all(target_os = "linux", target_arch = "x86_64")),
        allow(dead_code)
    )]
    memory: HostMemoryReservation,
}

pub(crate) struct StackContext {
    metrics: Option<latent_capabilities::broker::NativeStackMetrics>,
    budget: ActivationBudget,
    runtime: ActivationRuntime,
    root: Mutex<Option<Permit>>,
    children: Mutex<children::Children>,
    workers: Option<Mutex<workers::Workers>>,
    size: usize,
    #[cfg_attr(
        not(all(target_os = "linux", target_arch = "x86_64")),
        allow(dead_code)
    )]
    mapped: usize,
    active: AtomicU32,
    finalization_requested: AtomicBool,
    retirement_failed: AtomicBool,
    _metadata: HostMemoryReservation,
}

impl StackContext {
    pub(crate) fn new(
        budget: ActivationBudget,
        runtime: ActivationRuntime,
        size: usize,
    ) -> Result<StackContextHandle, PlatformError> {
        Self::with_children(budget, runtime, size, 0)
    }

    pub(crate) fn with_children(
        budget: ActivationBudget,
        runtime: ActivationRuntime,
        size: usize,
        maximum_children: usize,
    ) -> Result<StackContextHandle, PlatformError> {
        Self::create(budget, runtime, size, maximum_children, None)
    }

    pub(crate) fn with_async_workers(
        budget: ActivationBudget,
        runtime: ActivationRuntime,
        size: usize,
        maximum_native: usize,
    ) -> Result<StackContextHandle, PlatformError> {
        Self::create(budget, runtime, size, 0, Some(maximum_native))
    }

    fn create(
        budget: ActivationBudget,
        runtime: ActivationRuntime,
        size: usize,
        maximum_children: usize,
        maximum_workers: Option<usize>,
    ) -> Result<StackContextHandle, PlatformError> {
        if maximum_children > 8191 {
            return Err(failure("native-child-table-bound"));
        }
        if maximum_workers.is_some_and(|n| n == 0 || n > 8192) {
            return Err(failure("native-worker-table-bound"));
        }
        let mapped = mapping_size(size)?;
        // These are the existing authoritative Native ceiling and memory ledger.
        // Admission occurs before allocating the context or native mapping.
        let owner = runtime.register(OwnerKind::Native, None)?;
        let memory = budget
            .reserve_host_memory(mapped as u64)
            .map_err(|e| e.to_platform_error())?;
        let mut metadata = budget
            .reserve_host_memory(
                (std::mem::size_of::<Self>()
                    + 64
                    + maximum_workers.unwrap_or(0)
                        * std::mem::size_of::<latent_core::activation_runtime::RuntimeToken>()
                    + maximum_children
                        * (std::mem::size_of::<Permit>()
                            + std::mem::size_of::<latent_core::activation_runtime::RuntimeToken>()
                            + CHILD_METADATA_ESCROW)) as u64,
            )
            .map_err(|e| e.to_platform_error())?;
        let children = children::Children::new(maximum_children)?;
        let workers = maximum_workers
            .map(|maximum| workers::Workers::new(maximum, owner.token()).map(Mutex::new))
            .transpose()?;
        metadata.confirm();
        Ok(StackContextHandle::new(Self {
            metrics: None,
            budget,
            runtime,
            root: Mutex::new(Some(Permit {
                _owner: owner,
                _worker_metadata: None,
                memory,
            })),
            children: Mutex::new(children),
            workers,
            size,
            mapped,
            active: AtomicU32::new(0),
            finalization_requested: AtomicBool::new(false),
            retirement_failed: AtomicBool::new(false),
            _metadata: metadata,
        }))
    }

    pub(crate) fn finish_logical(&self) -> Result<(), PlatformError> {
        // A permit which never allocated a stack has no physical work to await.
        self.drop_unallocated_root();
        let owners = self.runtime.snapshot().owners;
        let retained = self
            .children
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .retained_count() as u32;
        let physical_stacks = self.active.load(Ordering::Acquire) + retained;
        if owners[..6].iter().any(|n| *n != 0) || owners[6] != physical_stacks {
            let failure = failure("native-stack-logical-owners-unretired");
            // Live physical stacks retire separately after the logical root.
            // A mismatched physical count cannot establish an exact excess.
            let Some(extra_native) = owners[6].checked_sub(physical_stacks) else {
                return Err(failure);
            };
            let mut outstanding = owners;
            outstanding[6] = extra_native;
            return Err(
                latent_core::diagnostic::ActivationDiagnostic::runtime_owners_at_refusal(
                    outstanding,
                )
                .attach(failure),
            );
        }
        self.finalization_requested.store(true, Ordering::Release);
        self.try_retire();
        Ok(())
    }

    pub(crate) fn cancel_unstarted(&self) {
        self.drop_unallocated_root();
    }

    fn drop_unallocated_root(&self) {
        let permit = self
            .root
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .take();
        if let Some(permit) = permit {
            self.release_worker_parent(permit._owner.token());
            drop(permit);
        }
    }

    fn try_retire(&self) {
        if self.finalization_requested.load(Ordering::Acquire)
            && self.active.load(Ordering::Acquire) == 0
            && self
                .children
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .retained_count()
                == 0
            && self.runtime.retire().is_err()
        {
            self.retirement_failed.store(true, Ordering::Release);
        }
    }

    pub(crate) fn physically_retired(&self) -> bool {
        self.active.load(Ordering::Acquire) == 0
            && self
                .root
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .is_none()
            && !self.retirement_failed.load(Ordering::Acquire)
            && self.worker_parents_empty()
            && self
                .children
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .retained_count()
                == 0
    }
}

fn failure(reason: &'static str) -> PlatformError {
    PlatformError {
        code: PlatformErrorCode::Internal,
        message: reason.into(),
        retryable: false,
        details: vec![],
    }
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn mapping_size(size: usize) -> Result<usize, PlatformError> {
    let page = rustix::param::page_size();
    size.checked_add(page - 1)
        .map(|n| n / page * page)
        .and_then(|n| n.checked_add(page))
        .filter(|n| size != 0 && *n <= 128 * 1024 * 1024 + page)
        .ok_or_else(|| failure("native-stack-size"))
}

#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
fn mapping_size(_size: usize) -> Result<usize, PlatformError> {
    Err(failure("native-stack-platform"))
}

pub(crate) struct Creator;

// SAFETY: the sole implementation below owns a private page-aligned anonymous
// mapping with an inaccessible guard page. Only Wasmtime receives its addresses.
unsafe impl wasmtime::StackCreator for Creator {
    fn new_stack(
        &self,
        size: usize,
        _zeroed: bool,
    ) -> wasmtime::Result<Box<dyn wasmtime::StackMemory>> {
        let context = CURRENT
            .with(|slot| slot.borrow().clone())
            .ok_or_else(|| wasmtime::Error::msg("native-stack-owner-required"))?;
        if size != context.size {
            return Err(wasmtime::Error::msg("native-stack-size-mismatch"));
        }
        let admitted = context
            .root
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .take()
            .or_else(|| {
                context
                    .children
                    .lock()
                    .unwrap_or_else(std::sync::PoisonError::into_inner)
                    .pending
                    .take()
            });
        let permit = match admitted {
            Some(permit) => permit,
            None => context.admit_worker()?,
        };
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        {
            let token = permit._owner.token();
            match Mapping::new(context.clone(), permit) {
                Ok(mapping) => Ok(Box::new(mapping)),
                Err(error) => {
                    if !context.retirement_failed.load(Ordering::Acquire) {
                        context.release_worker_parent(token);
                    }
                    Err(error)
                }
            }
        }
        #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
        {
            drop(permit);
            Err(wasmtime::Error::msg("native-stack-platform"))
        }
    }
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
struct Mapping {
    base: usize,
    context: StackContextHandle,
    permit: Option<Permit>,
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
impl Mapping {
    fn new(context: StackContextHandle, mut permit: Permit) -> wasmtime::Result<Self> {
        use rustix::mm::{MapFlags, MprotectFlags, ProtFlags};
        let page = rustix::param::page_size();
        // SAFETY: nonzero bounded length, anonymous private mapping, no requested
        // fixed address. Kernel anonymous pages are initially zero filled.
        let allocation = unsafe {
            rustix::mm::mmap_anonymous(
                std::ptr::null_mut(),
                context.mapped,
                ProtFlags::empty(),
                MapFlags::PRIVATE,
            )
        };
        let base = match allocation {
            Ok(base) => base,
            Err(error) => {
                context.release_worker_parent(permit._owner.token());
                return Err(error.into());
            }
        };
        // Establish ownership before protection can fail, so Drop unmaps on error.
        let mut stack = Self {
            base: base as usize,
            context,
            permit: None,
        };
        permit.memory.confirm();
        if let Some(metrics) = &stack.context.metrics {
            metrics.mapped(stack.context.mapped);
        }
        // SAFETY: this page-aligned subrange belongs to the new mapping. Its first
        // page remains inaccessible and its remaining pages are private stack data.
        if let Err(error) = unsafe {
            rustix::mm::mprotect(
                base.cast::<u8>().add(page).cast(),
                stack.context.mapped - page,
                MprotectFlags::READ | MprotectFlags::WRITE,
            )
        } {
            // Drop must retain the original permit if unmapping cannot be proved.
            stack.permit = Some(permit);
            stack.context.active.fetch_add(1, Ordering::AcqRel);
            return Err(error.into());
        }
        stack.permit = Some(permit);
        stack.context.active.fetch_add(1, Ordering::AcqRel);
        Ok(stack)
    }
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
// SAFETY: range/top describe only the usable page-aligned stack. The first page
// remains PROT_NONE throughout its lifetime. No other owner reads/writes it.
unsafe impl wasmtime::StackMemory for Mapping {
    fn top(&self) -> *mut u8 {
        (self.base + self.context.mapped) as *mut u8
    }
    fn range(&self) -> std::ops::Range<usize> {
        self.base + rustix::param::page_size()..self.base + self.context.mapped
    }
    fn guard_range(&self) -> std::ops::Range<*mut u8> {
        self.base as *mut u8..(self.base + rustix::param::page_size()) as *mut u8
    }
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
impl Drop for Mapping {
    fn drop(&mut self) {
        #[cfg(all(test, feature = "development-stack-custody-witness"))]
        if tests::residency::enabled() {
            // Sample only the usable private mapping, while it is still owned.
            // No guard access, guest bytes, addresses or page numbers escape.
            let page = rustix::param::page_size();
            let mut cursor = page;
            let mut resident = 0;
            let mut flags = [0_u8; 256];
            while cursor < self.context.mapped {
                let pages = ((self.context.mapped - cursor) / page).min(flags.len());
                // SAFETY: cursor is page-aligned within this live mapping, the
                // requested length fits, and each page has one output byte.
                let status = unsafe {
                    libc::mincore(
                        (self.base + cursor) as *mut libc::c_void,
                        pages * page,
                        flags.as_mut_ptr(),
                    )
                };
                if status != 0 {
                    break;
                }
                resident += flags[..pages].iter().filter(|&&bits| bits & 1 != 0).count() * page;
                cursor += pages * page;
            }
            tests::residency::record(
                self.context.mapped - page,
                resident,
                cursor == self.context.mapped,
            );
        }
        // SAFETY: exactly the original mapping, owned solely by this value.
        if unsafe { rustix::mm::munmap(self.base as *mut _, self.context.mapped) }.is_err() {
            self.context
                .retirement_failed
                .store(true, Ordering::Release);
            if let Some(permit) = self.permit.take() {
                // Keep actual uncertain native capacity charged and quarantine.
                std::mem::forget(permit);
            }
            return;
        }
        if let Some(metrics) = &self.context.metrics {
            metrics.unmapped(self.context.mapped);
        }
        if let Some(permit) = self.permit.take() {
            self.context.release_worker_parent(permit._owner.token());
            drop(permit);
        }
        self.context.active.fetch_sub(1, Ordering::AcqRel);
        self.context.try_retire();
    }
}

struct PollGuard(Option<StackContextHandle>);
impl PollGuard {
    fn enter(context: &StackContextHandle) -> Self {
        Self(CURRENT.with(|slot| slot.replace(Some(context.clone()))))
    }
}
impl Drop for PollGuard {
    fn drop(&mut self) {
        CURRENT.with(|slot| slot.replace(self.0.take()));
    }
}

pub(crate) struct Scoped<F> {
    future: Pin<Box<F>>,
    context: StackContextHandle,
    _allocation: HostMemoryReservation,
}
pub(crate) fn scoped<F: Future>(
    context: StackContextHandle,
    future: F,
) -> Result<Scoped<F>, PlatformError> {
    let mut allocation = context
        .budget
        .reserve_host_memory((std::mem::size_of::<F>() + 64) as u64)
        .map_err(|e| e.to_platform_error())?;
    let future = Box::pin(future);
    allocation.confirm();
    Ok(Scoped {
        future,
        context,
        _allocation: allocation,
    })
}
impl<F: Future> Future for Scoped<F> {
    type Output = F::Output;
    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        let this = self.get_mut();
        let _guard = PollGuard::enter(&this.context);
        this.future.as_mut().poll(cx)
    }
}

#[cfg(test)]
mod tests;
