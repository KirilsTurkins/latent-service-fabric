//! Identical synchronous compilation boundaries for control and worker jobs.

use std::sync::Arc;

use latent_artifacts::CapsuleArtifact;
use latent_core::{
    diagnostic::{ActivationDiagnostic, DiagnosticReason, DiagnosticStage},
    PlatformError, PlatformErrorCode,
};
use latent_executor::PreparationKey;
use wasmtime::component::Component;

use super::{metadata_overflow, Compilation};
use crate::aot::{
    image_budget::NativeImagePermit, loader::LoadedNative, supervisor::AotPreparedInput,
};
use crate::backend::readiness::worker_wait::WorkerWindow;
use crate::backend::{bounded_error, PreparedRuntime};
use crate::cache::PrepareReservation;
use crate::config::PHASE0_BACKEND_ID;
use crate::containment::platform_error;
use crate::preparation_observer::{PreparationJob, PreparationStage};
use crate::surface;

enum CompiledCode {
    Local(Component),
    Native(LoadedNative),
}
impl CompiledCode {
    fn component(&self) -> &Component {
        match self {
            Self::Local(value) => value,
            Self::Native(value) => value.component(),
        }
    }
    fn retire_component(self) -> Option<NativeImagePermit> {
        match self {
            Self::Local(value) => {
                drop(value);
                None
            }
            Self::Native(value) => Some(value.retire_component()),
        }
    }
}

fn with_preparation_profile(key: &PreparationKey, mut failure: PlatformError) -> PlatformError {
    for detail in &mut failure.details {
        if let Some(mut observation) = ActivationDiagnostic::from_detail(detail) {
            observation.profile_digest = key
                .engine_configuration_digest
                .strip_prefix("blake3:")
                .and_then(|value| blake3::Hash::from_hex(value).ok())
                .map(|value| *value.as_bytes());
            *detail = observation.detail();
        }
    }
    failure
}

impl super::super::PreparationContext {
    pub(in crate::backend) fn compile_runtime(
        &self,
        artifact: &CapsuleArtifact,
        key: &PreparationKey,
        input: Compilation,
        mut reservation: PrepareReservation<PreparedRuntime>,
        job: &PreparationJob,
    ) -> Result<Arc<PreparedRuntime>, PlatformError> {
        let runtime =
            self.build_runtime(artifact, key, input, job, reservation.verification_bytes())?;
        let adoption = job.stage(PreparationStage::CacheAdoption);
        if self.config.prepared_cache_enabled {
            reservation.track_runtime(&runtime)?;
            reservation.publish_with_metadata(
                Arc::clone(&runtime),
                runtime.image_bytes,
                runtime.metadata_bytes,
            )?;
        } else {
            if runtime.image_bytes > self.config.prepared_cache_maximum_compiled_image_bytes {
                return Err(platform_error(
                    PlatformErrorCode::ResourceExhausted,
                    "compiled component image exceeds the configured limit",
                    false,
                ));
            }
            let mut slot = self
                .uncached
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            if slot.is_some() {
                return Err(platform_error(
                    PlatformErrorCode::StateConflict,
                    "cache-disabled preparation is still owned by an active runner",
                    true,
                ));
            }
            *slot = Some((
                runtime.descriptor.opaque_handle.clone(),
                Arc::clone(&runtime),
            ));
            drop(slot);
            drop(reservation);
        }
        adoption.complete();
        Ok(runtime)
    }

    pub(in crate::backend) fn build_runtime(
        &self,
        artifact: &CapsuleArtifact,
        key: &PreparationKey,
        input: Compilation,
        job: &PreparationJob,
        verification_bytes: usize,
    ) -> Result<Arc<PreparedRuntime>, PlatformError> {
        self.build_runtime_with_wait(artifact, key, input, job, None, verification_bytes)
    }

    pub(in crate::backend) fn build_runtime_with_wait(
        &self,
        artifact: &CapsuleArtifact,
        key: &PreparationKey,
        input: Compilation,
        job: &PreparationJob,
        wait: Option<&WorkerWindow>,
        verification_bytes: usize,
    ) -> Result<Arc<PreparedRuntime>, PlatformError> {
        if self.native_aot.is_some()
            || self.config.execution_isolation_profile
                == crate::ExecutionIsolationProfile::ExternalCapsule
        {
            return Err(crate::backend::admission_association_error());
        }
        WorkerWindow::check(wait, || {
            self.check_eligibility(
                input.eligibility.as_ref(),
                &key.release,
                key.publication.as_ref(),
            )
        })?;
        self.validate_renderer_component(artifact)?;
        let threading = crate::component_threading::Authentication::verify_profile(
            self.config.selected_thread_profile(),
            &artifact.component_bytes,
            verification_bytes,
        )?;
        let compilation = job.stage(PreparationStage::ComponentNew);
        let component = {
            use latent_core::measurement::{Sample, Stage};
            let _generating = Sample::current().span(Stage::TranslationAndCodegen);
            Component::new(&self.engine, &artifact.component_bytes)
        };
        if component.is_ok() {
            compilation.complete();
        } else {
            drop(compilation);
        }
        let component = component.map_err(|error| {
            with_preparation_profile(
                key,
                ActivationDiagnostic::new(
                    DiagnosticStage::Preparation,
                    DiagnosticReason::ComponentValidationFailed,
                )
                .attach(platform_error(
                    PlatformErrorCode::CorruptArtifact,
                    &format!("component validation failed: {}", bounded_error(&error)),
                    false,
                )),
            )
        })?;
        self.link_runtime(
            artifact,
            key,
            input,
            job,
            CompiledCode::Local(component),
            threading,
            wait,
        )
    }

    pub(in crate::backend) fn build_native_runtime(
        &self,
        checked: &mut AotPreparedInput,
        key: &PreparationKey,
        input: Compilation,
        job: &PreparationJob,
        wait: Option<&WorkerWindow>,
        verification_bytes: usize,
    ) -> Result<Arc<PreparedRuntime>, PlatformError> {
        WorkerWindow::check(wait, || {
            self.check_eligibility(
                input.eligibility.as_ref(),
                &key.release,
                key.publication.as_ref(),
            )
        })?;
        WorkerWindow::check(wait, || checked.check())?;
        self.validate_renderer_component(checked.artifact())?;
        let threading = crate::component_threading::Authentication::verify_profile(
            self.config.selected_thread_profile(),
            &checked.artifact().component_bytes,
            verification_bytes,
        )?;
        let service = self
            .native_aot
            .as_ref()
            .ok_or_else(crate::backend::admission_association_error)?;
        let code = service.load(checked, &self.engine)?;
        WorkerWindow::check(wait, || checked.check())?;
        let runtime = self.link_runtime(
            checked.artifact(),
            key,
            input,
            job,
            CompiledCode::Native(code),
            threading,
            wait,
        )?;
        WorkerWindow::check(wait, || checked.check())?;
        Ok(runtime)
    }

    #[expect(
        clippy::too_many_arguments,
        reason = "The immutable final-byte proof accompanies the existing compiled image and checked preparation inputs."
    )]
    fn link_runtime(
        &self,
        artifact: &CapsuleArtifact,
        key: &PreparationKey,
        input: Compilation,
        job: &PreparationJob,
        code: CompiledCode,
        threading: crate::component_threading::Authentication,
        wait: Option<&WorkerWindow>,
    ) -> Result<Arc<PreparedRuntime>, PlatformError> {
        let component = code.component();
        WorkerWindow::check(wait, || {
            self.check_eligibility(
                input.eligibility.as_ref(),
                &key.release,
                key.publication.as_ref(),
            )
        })?;
        use latent_core::measurement::{Sample, Stage};
        let plan = Sample::current().span(Stage::LinkAndPlan);
        let linking = job.stage(PreparationStage::SurfaceLink);
        let surface = surface::validate_with_providers(
            component,
            &self.engine,
            artifact,
            &self.config,
            surface::Providers {
                native_threads: self.config.owned_native_threads,
                activation_runtime: self.config.activation_runtime.is_some(),
                local_services: self.local_services().is_some(),
                http: self.http().is_some(),
                streaming_http: self.streaming_http().is_some(),
                phase_http: self.phase_http().is_some(),
                outbound_streams: self.outbound_streams().is_some(),
                named_outbound_ipv4: self.config.named_outbound_ipv4
                    && self
                        .outbound_streams()
                        .is_some_and(|p| p.supports_named_ipv4()),
                nonblocking_outbound_streams: self.config.nonblocking_outbound_streams
                    && self
                        .outbound_streams()
                        .is_some_and(|provider| provider.supports_nonblocking()),
                blobs: self.blobs().is_some(),
                secrets: self.secrets().is_some(),
                events: self.events().is_some(),
                random: self.random().is_some(),
                metrics: self.metrics().is_some(),
            },
        )
        .map_err(|error| with_preparation_profile(key, error))?;
        let metadata_bytes = input
            .metadata_bytes
            .checked_add(surface.retained_bytes)
            .and_then(|bytes| bytes.checked_add(threading.retained_bytes()))
            .ok_or_else(metadata_overflow)?;
        let descriptor = self.prepared_descriptor(
            artifact,
            key.clone(),
            input.handle.clone(),
            input.component_digest,
        );
        threading.check_profile(self.config.selected_thread_profile(), &descriptor)?;
        let pre = self.link_component(component, &surface.type_imports)?;
        if self.profile.id == PHASE0_BACKEND_ID {
            crate::phase0::validate_prepared(&pre)?;
        }
        let image = component.image_range();
        let image_bytes = image.end.addr().saturating_sub(image.start.addr());
        // Keep the ordered component/permit owner through every fallible setup.
        let lifetime_charge = self
            .runtime_ledger
            .register(crate::cache::PreparedRuntimeCost {
                source_bytes: artifact.component_bytes.len(),
                metadata_bytes,
                compiled_image_bytes: image_bytes,
            })?;
        let declared_budget = artifact.manifest.execution.resource_budget_ceiling.clone();
        let imports = artifact
            .manifest
            .imports
            .iter()
            .filter(|import| {
                !matches!(
                    import.contract.0.as_str(),
                    latent_capabilities::broker::network::nonblocking::INTERFACE
                        | latent_capabilities::broker::network::named_ipv4::INTERFACE
                ) && (!surface.phase_type_owner
                    || import.contract.0
                        != latent_capabilities::broker::streaming_http::STREAMING_HTTP_CAPABILITY)
            })
            .map(|import| import.contract.clone())
            .collect();
        // InstancePre now owns the image. Only infallible moves remain before
        // adoption into the ordered runtime owner.
        let native_image = code.retire_component();
        let runtime = Arc::new(PreparedRuntime {
            pre,
            declared_budget,
            surface,
            descriptor: Arc::new(descriptor),
            authentication: input.authentication,
            eligibility: input.eligibility,
            threading,
            metadata_bytes,
            image_bytes,
            imports,
            lifetime_charge,
            _native_image: native_image,
        });
        linking.complete();
        drop(plan);
        WorkerWindow::check(wait, || self.check_runtime(&runtime))?;
        Ok(runtime)
    }
}
