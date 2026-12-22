//! The input and its diagnostic guard share one actual destruction boundary.

use std::future::Future;
use std::pin::Pin;
use std::task::{Context, Poll};

use latent_core::{
    ActivationBudget, BoxFuture, BudgetProfile, HostMemoryReservation, PlatformError,
};
use latent_executor::{ExecutionCancellation, ExecutionCleanup, ExecutionReport, ExecutionRequest};

use crate::invocation_input_observer::{InputTrace, InvocationObservation, RawGuard};
use crate::{InvocationInputDropReason, InvocationInputObserver, Phase0InvocationTiming};

use super::{
    elapsed_micros, validate_request_context, Instant, WasmtimeBackend, WasmtimePreparedUse,
};

impl WasmtimeBackend {
    /// Independent diagnostics; disabled for ordinary execution and profiling.
    #[must_use]
    pub fn invocation_input_observer(&self) -> InvocationInputObserver {
        self.shared.invocation_input_observer.clone()
    }

    /// Uses the exact borrowed context validator without creating a Store or call.
    pub fn invocation_context_charge(
        &self,
        request: &ExecutionRequest,
    ) -> Result<crate::InvocationContextCharge, PlatformError> {
        crate::host::request_context::context_charge(
            request,
            self.config.maximum_artifact_metadata_bytes,
        )
    }

    pub(super) async fn invoke_inner(
        &self,
        request: latent_executor::SharedExecutionRequest,
        cancellation: &dyn ExecutionCancellation,
        prepared: Option<WasmtimePreparedUse>,
    ) -> ExecutionReport {
        let ownership = super::transaction_access::InvocationOwnership::new(cancellation);
        if let Err(error) =
            validate_request_context(&request, self.config.maximum_artifact_metadata_bytes)
        {
            return ExecutionReport::reusable(Err(error));
        }
        let mut capability_observer = None;
        let mut host_result = latent_executor::HostResultDisposition::Observed;
        let mut native_stack_observer = None;
        let mut runtime_retirement = super::store::RuntimeRetirement::default();
        let activation_id = request.activation.activation_id.clone();
        let started = Instant::now();
        let mut timing = Phase0InvocationTiming::default();
        let outcome = if let Some(observation) =
            self.shared.invocation_input_observer.begin(&activation_id)
        {
            let trace = observation.trace();
            observe(
                self.invoke_inner_timed(
                    request,
                    ownership,
                    &mut timing,
                    prepared,
                    Some(&trace),
                    &mut capability_observer,
                    &mut host_result,
                    &mut native_stack_observer,
                    &mut runtime_retirement,
                ),
                observation,
            )
            .await
        } else {
            self.invoke_inner_timed(
                request,
                ownership,
                &mut timing,
                prepared,
                None,
                &mut capability_observer,
                &mut host_result,
                &mut native_stack_observer,
                &mut runtime_retirement,
            )
            .await
        };
        timing.backend_total_micros = elapsed_micros(started);
        {
            use latent_core::measurement::{Sample, Stage};
            let sample = Sample::for_activation(&activation_id.0);
            sample.record(Stage::BackendSetup, timing.backend_setup_micros);
            sample.record(Stage::Guest, timing.guest_call_micros);
            sample.record(Stage::HostImports, timing.host_call_micros);
            sample.record(Stage::HostCalls, timing.host_call_count);
            sample.record(Stage::PostReturn, timing.component_post_return_micros);
            sample.record(
                Stage::Reclamation,
                timing.activation_resource_reclamation_micros,
            );
            sample.record(Stage::Classification, timing.outcome_classification_micros);
            sample.record(Stage::BackendTotal, timing.backend_total_micros);
            let wait = sample.span(Stage::TimingWait);
            let mut store = self.lock_timings();
            drop(wait);
            let _hold = sample.span(Stage::TimingHold);
            store.insert(activation_id.0, timing);
        }
        // The actual invoking future and its Store have been destroyed before
        // returning here. Release conservative cached-stack capacity before
        // either observer publishes the final reusable proof.
        let native_retirement_failed =
            native_stack_observer.is_some_and(|owner| owner.after_store_dropped().is_err());
        let deferred = capability_observer.as_ref().and_then(|observer| {
            if native_retirement_failed
                || !runtime_retirement.retained_payload_handoff
                || !observer.can_wait_for_completion()
            {
                return None;
            }
            let observer = observer.clone();
            cancellation.transaction_host().and_then(|host| {
                host.defer_guest_cleanup(Box::new(move || observer.retire_after_completion()))
                    .ok()
            })
        });
        let report = match capability_observer {
            Some(_) if deferred.is_some() => ExecutionReport::reusable(outcome),
            Some(observer) => {
                observer
                    .after_store_dropped_async(outcome, cancellation)
                    .await
            }
            None => ExecutionReport::reusable(outcome),
        };
        let mut report = if native_retirement_failed {
            ExecutionReport::quarantine(report.outcome, "native-stack-retirement-unproven")
        } else {
            report
        };
        report.host_result = host_result;
        runtime_retirement.after_store_dropped();
        let mut report = runtime_retirement.apply(report);
        if deferred.is_some() && report.cleanup == ExecutionCleanup::Reusable {
            report.cleanup = ExecutionCleanup::AwaitingTransactionCompletion;
        } else if runtime_retirement.retained_payload_handoff
            && matches!(
                report.outcome,
                Ok(latent_executor::GuestOutcome::Returned { .. }
                    | latent_executor::GuestOutcome::DeclaredError { .. })
            )
        {
            report.outcome = Err(latent_core::PlatformError {
                code: latent_core::PlatformErrorCode::Unavailable,
                message: "transaction payload retirement unproven".into(),
                retryable: false,
                details: Vec::new(),
            });
        }
        report
    }
}

/// Field order releases the owned value before reporting its raw-owner release.
/// The type parameter permits destructor-order tests without an unsafe allocator.
pub(super) struct RawInvocationInput<T = Vec<u8>> {
    bytes: T,
    memory: Option<HostMemoryReservation>,
    observation: Option<RawGuard>,
}

impl RawInvocationInput {
    pub(super) fn new(bytes: Vec<u8>, trace: Option<&InputTrace>) -> Self {
        let observation = trace.and_then(|trace| trace.raw_owner(bytes.len(), bytes.capacity()));
        Self {
            bytes,
            memory: None,
            observation,
        }
    }

    /// Admit the transferred actual allocation at this invocation boundary.
    /// Ingress allocated it earlier; ownership here includes all unused capacity,
    /// not just the selected byte length. Retain through actual raw destruction.
    pub(super) fn new_accounted(
        bytes: Vec<u8>,
        trace: Option<&InputTrace>,
        budget: &ActivationBudget,
    ) -> Result<Self, PlatformError> {
        let mut owner = Self::new(bytes, trace);
        if matches!(
            budget.profile(),
            BudgetProfile::Phase3 | BudgetProfile::Phase4
        ) && owner.bytes.capacity() != 0
        {
            // The stack wrapper needs no heap allocation. Include the same finite
            // conservative 64-byte allocator bookkeeping as other codec owners.
            let capacity = (owner.bytes.capacity() as u64)
                .checked_add(64)
                .ok_or_else(|| {
                    crate::containment::platform_error(
                        latent_core::PlatformErrorCode::ResourceExhausted,
                        "invocation-value-limit",
                        false,
                    )
                })?;
            let mut memory = budget
                .reserve_host_memory(capacity)
                .map_err(|error| error.to_platform_error())?;
            memory.confirm(); // transferred bytes already physically exist
            owner.memory = Some(memory);
        }
        Ok(owner)
    }

    pub(super) fn bytes(&self) -> &[u8] {
        &self.bytes
    }
}

impl<T> RawInvocationInput<T> {
    /// Sets only the release label; field destruction still releases the actual
    /// bytes before the guard records that release.
    pub(super) fn release(mut self, reason: InvocationInputDropReason) {
        if let Some(observation) = &mut self.observation {
            observation.set_reason(reason);
        }
        drop(self);
    }
}

/// Only enabled proof calls allocate this extra wrapper. Ordinary invocation
/// polling uses the original future directly.
pub(super) async fn observe<'a, T>(
    future: impl Future<Output = T> + Send + 'a,
    observation: InvocationObservation,
) -> T {
    let mut observed = ObservedInvocation {
        future: Box::pin(future),
        observation,
    };
    let result = (&mut observed).await;
    drop(observed);
    result
}

struct ObservedInvocation<'a, T> {
    // A completed or abandoned future is destroyed before its retirement guard.
    future: BoxFuture<'a, T>,
    observation: InvocationObservation,
}

impl<T> Future for ObservedInvocation<'_, T> {
    type Output = T;

    fn poll(self: Pin<&mut Self>, context: &mut Context<'_>) -> Poll<T> {
        let this = self.get_mut();
        let result = this.future.as_mut().poll(context);
        if result.is_ready() {
            this.observation.completed();
        }
        result
    }
}

#[cfg(test)]
mod tests;
