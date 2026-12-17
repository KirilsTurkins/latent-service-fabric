//! Bounded native actions, independently observed original storage retirement.
use super::{
    codecs::Codecs,
    request::{Action, File},
};
use latent_core::{native_capacity::NativeBufferPermit, PlatformError};
use latent_effects::{
    dispatch_store::DispatchCatalog,
    recovery_close::{inspect, prepare, CloseScope},
};
use latent_state::{
    embedded::{AtomicBatch, FencedStoreError, StoreError},
    protected_store::{
        ProtectedCheckpointConfig, ProtectedRestoreDestinationConfig, ProtectedSnapshot,
        ProtectedSnapshotConfig, ProtectedStoreOwner, RestoreInputPrecondition,
        RestoreStageRequest,
    },
    recovery::{
        namespace_resume::NamespaceResumeRequest,
        snapshot::{SnapshotMetadata, SnapshotReceipt},
        RecoveryGuard,
    },
    store_io::{StoreIoKind, StoreIoShutdown},
};
use serde::Serialize;
use std::{sync::Arc, time::Instant};

mod capacity;
mod compaction;
#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
mod migration_package_tests;
mod payload_owners;
mod publication_page;
mod restore_review;
mod retention;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct NativeRecoveryReport {
    schema_version: &'static str,
    operation_succeeded: bool,
    failure: Option<Failure>,
    result: Option<serde_json::Value>,
    retirement: Retirement,
    pub(in crate::standalone) catalogs_retired: bool,
    #[serde(skip)]
    pins: Option<Arc<Codecs>>,
    #[serde(skip)]
    _response: NativeBufferPermit,
    #[serde(skip)]
    encoded: NativeBufferPermit,
}
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Retirement {
    clean: bool,
    physically_retired: bool,
    live_workers: usize,
    accepted_jobs: usize,
    threads_joined: Option<usize>,
}

#[derive(Serialize)]
struct Failure {
    code: &'static str,
    message: String,
    retryable: bool,
}
impl NativeRecoveryReport {
    pub(in crate::standalone) fn retire_catalog_pins(&mut self) {
        self.pins.take();
    }
    pub(super) fn new(
        result: Result<serde_json::Value, PlatformError>,
        retired: StoreIoShutdown,
        joined: Option<usize>,
        pins: Option<Arc<Codecs>>,
        response: NativeBufferPermit,
        encoded: NativeBufferPermit,
    ) -> Self {
        let snapshot = retired.snapshot;
        let (operation_succeeded, result, failure) = match result {
            Ok(value) => (true, Some(value), None),
            Err(error) => (
                false,
                None,
                Some(Failure {
                    code: error.code.wire_code(),
                    message: error.message.chars().take(1024).collect(),
                    retryable: error.retryable,
                }),
            ),
        };
        Self {
            schema_version: "latent.native-transaction-recovery.v2",
            operation_succeeded,
            failure,
            result,
            retirement: Retirement {
                clean: retired.clean && snapshot.physically_retired() && joined.is_some(),
                physically_retired: snapshot.physically_retired(),
                live_workers: snapshot.live_workers,
                accepted_jobs: snapshot.accepted,
                threads_joined: joined,
            },
            catalogs_retired: false,
            pins,
            _response: response,
            encoded,
        }
    }
    pub fn encode(
        self,
    ) -> Result<latent_core::native_capacity::NativeBuffer<Vec<u8>>, PlatformError> {
        let mut output = BoundedOutput(Vec::new());
        output
            .0
            .try_reserve_exact(2 * 1024 * 1024)
            .map_err(|_| super::capacity())?;
        if output.0.capacity() > 2 * 1024 * 1024 {
            return Err(super::capacity());
        }
        serde_json::to_writer(&mut output, &self).map_err(|_| super::capacity())?;
        Ok(self.encoded.attach(output.0))
    }
}

struct BoundedOutput(Vec<u8>);
impl std::io::Write for BoundedOutput {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        if bytes.len() > 2 * 1024 * 1024 - self.0.len() {
            return Err(std::io::ErrorKind::FileTooLarge.into());
        }
        self.0.extend_from_slice(bytes);
        Ok(bytes.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

#[expect(
    clippy::too_many_lines,
    reason = "The affine snapshot and staged input stay in one action scope through exact acknowledgement, writer acceptance and physical retirement"
)]
pub(super) async fn execute(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
    settings: &crate::config::state::StateSettings,
) -> Result<serde_json::Value, PlatformError> {
    match &codecs.action {
        Action::InspectPayloadOwners { .. } | Action::InspectRetiredPayloads { .. } => {
            payload_owners::inspect(store, codecs).await
        }
        Action::ReclaimRetiredPayload { .. } => payload_owners::reclaim(store, codecs).await,
        Action::CompactNamespace { expected_view } => {
            compaction::compact(store, &codecs, expected_view.clone()).await
        }
        Action::SweepResultBodies {
            expected_view,
            expected_generation,
        } => {
            retention::sweep(
                store,
                &codecs,
                expected_view.clone(),
                *expected_generation,
                None,
            )
            .await
        }
        Action::InspectResultMaintenance {} => retention::inspect_scope(store, &codecs).await,
        Action::InspectMigration { operation_id } => {
            inspect_migration(store, &codecs, operation_id.clone()).await
        }
        Action::ExpireResultBody {
            command_id,
            expected_view,
            expected_generation,
        } => {
            let command = latent_commit::atomic::Identity::parse_hex(command_id)
                .map_err(|_| super::denied())?;
            retention::sweep(
                store,
                &codecs,
                expected_view.clone(),
                *expected_generation,
                Some(command),
            )
            .await
        }
        Action::InspectPublicationEffects { .. } => publication_page::inspect(store, codecs).await,
        Action::Snapshot { operation_id, file } => {
            snapshot(store, Arc::clone(&codecs), operation_id, file).await
        }
        Action::InspectSnapshot { operation_id, file } => {
            inspect_snapshot(store, &codecs, operation_id, file).await
        }
        Action::InspectRestore {
            file,
            destination_root,
            destination_checkpoint_root,
            operation_id,
            snapshot_digest,
            manifest_digest,
            ..
        }
        | Action::Restore {
            file,
            destination_root,
            destination_checkpoint_root,
            operation_id,
            snapshot_digest,
            manifest_digest,
            ..
        } => {
            let mut destination = settings.store.clone();
            destination.root = destination_root.clone();
            destination.create_if_missing = true;
            let destination = ProtectedRestoreDestinationConfig {
                store: destination,
                checkpoint: ProtectedCheckpointConfig {
                    root: destination_checkpoint_root.clone(),
                },
                identity: codecs
                    .action
                    .restore_destination_identity(&settings.store_identity)?,
            };
            let row = Arc::clone(&codecs);
            let current = Arc::clone(&codecs);
            let (snapshot, opened) = awaited(
                store
                    .open_snapshot_for_restore_profile(
                        file_config(file),
                        destination,
                        Arc::clone(&codecs.original),
                        move |key, bytes| row.row(key, bytes),
                        Arc::new(move || current.check()),
                        codecs.authority.file_bytes,
                        latent_state::protected_store::ProtectedSnapshotProfile::SingleNamespace,
                    )
                    .map_err(protected)?,
                &codecs,
            )
            .await?;
            let input = opened.map_err(protected)?.map_err(snapshot_error);
            if let Err(error) = input {
                retire(snapshot, &codecs).await;
                return Err(error);
            }
            let precondition = RestoreInputPrecondition {
                snapshot_digest: super::assets::digest_bytes(snapshot_digest)?,
                manifest_digest: super::assets::digest_bytes(manifest_digest)?,
            };
            let (snapshot, reviewed) = awaited(
                store
                    .review_restore_window(
                        snapshot,
                        precondition,
                        Arc::clone(&codecs)
                            as Arc<dyn latent_state::protected_store::RestoreInputOwners>,
                    )
                    .map_err(protected)?,
                &codecs,
            )
            .await?;
            let input = match reviewed.map_err(protected)?.map_err(snapshot_error) {
                Ok(input) => input,
                Err(error) => {
                    retire(snapshot, &codecs).await;
                    return Err(error);
                }
            };
            let inbox_replay = input.inbox_custody().zip(input.inbox_history());
            #[cfg(target_os = "linux")]
            let payload_destination = match input
                .snapshot()
                .manifest
                .payloads
                .map(|_| codecs.payload_destination())
                .transpose()
            {
                Ok(root) => root,
                Err(error) => {
                    drop(input);
                    retire(snapshot, &codecs).await;
                    return Err(storage(error));
                }
            };
            if let Action::Restore {
                window_acknowledgement,
                ..
            } = &codecs.action
            {
                let request = RestoreStageRequest {
                    operation_id: operation_id.clone(),
                    operator_id: codecs.authority.actor.clone(),
                    runtime_digest: codecs.runtime,
                    loss_window_acknowledgement: super::assets::digest_bytes(
                        window_acknowledgement,
                    )?,
                };
                let (snapshot, result) = awaited(
                    store
                        .stage_restore(
                            snapshot,
                            input,
                            request,
                            Arc::clone(&codecs)
                                as Arc<dyn latent_state::protected_store::RestoreStageOwners>,
                        )
                        .map_err(protected)?,
                    &codecs,
                )
                .await?;
                let outcome = result
                    .map_err(protected)?
                    .map_err(|error| failure(format!("restore-stage:{error:?}")));
                let retired = retire(snapshot, &codecs).await;
                let receipt = outcome?;
                let mut value = serde_json::json!({"action":"restore", "operationDigest":digest(receipt.operation_digest()),
                        "snapshotDigest":digest(receipt.input().snapshot().snapshot_digest),
                        "manifestDigest":digest(receipt.input().snapshot().manifest_digest),
                        "destinationIdentity":receipt.checkpoint().identity().as_str(),
                        "checkpoint":receipt.checkpoint().encode(), "importedRows":receipt.imported_rows().to_string(),
                        "resourcePhysicallyRetired":retired, "pausedForReconciliation":true});
                report_inbox_replay(&mut value, inbox_replay);
                #[cfg(target_os = "linux")]
                if let Some(root) = payload_destination {
                    value["destinationPayloadRoot"] = serde_json::json!(root);
                }
                Ok(value)
            } else {
                let mut value = serde_json::json!({"action":"inspect-restore", "snapshot":snapshot_value(input.snapshot()), "windowDigest":digest(input.window().digest().map_err(storage)?), "window":input.window()});
                report_inbox_replay(&mut value, inbox_replay);
                #[cfg(target_os = "linux")]
                if let Some(root) = payload_destination {
                    value["destinationPayloadRoot"] = serde_json::json!(root);
                }
                drop(input);
                let retired = retire(snapshot, &codecs).await;
                Ok(with_retirement(value, retired))
            }
        }
        Action::StageMigration { .. } | Action::CompleteMigration { .. } => {
            migration(store, codecs).await
        }
        Action::ResumeMigration { .. } => resume_migration(store, codecs).await,
        Action::ResumeRestoredMigration { .. } => resume_restored_migration(store, codecs).await,
        _ => metadata_action(store, codecs, settings).await,
    }
}

async fn resume_restored_migration(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
) -> Result<serde_json::Value, PlatformError> {
    let Action::ResumeRestoredMigration {
        operation_id,
        migration_operation_id,
        file,
        expected_view,
        snapshot_digest,
        manifest_digest,
        window_acknowledgement,
    } = &codecs.action
    else {
        return Err(super::denied());
    };
    let (operation, migration, expected) = (
        operation_id.clone(),
        migration_operation_id.clone(),
        expected_view.clone(),
    );
    let (snapshot_digest, manifest_digest, window_digest) = (
        super::assets::digest_bytes(snapshot_digest)?,
        super::assets::digest_bytes(manifest_digest)?,
        super::assets::digest_bytes(window_acknowledgement)?,
    );
    let selected = Arc::clone(&codecs);
    let request=awaited(store.with_store_retaining(StoreIoKind::RecoveryRead,1024*1024,
        Arc::clone(&codecs) as Arc<dyn std::any::Any+Send+Sync>,move |engine| {
            let view=engine.snapshot()?;
            Ok((|| { selected.closure(&view)?;
                Ok::<_,StoreError>(latent_state::recovery::restored_resume::RestoredMigrationResumeRequest {
                    scope:selected.selected_view(&view)?.scope(),operation_id:operation,
                    operator_id:selected.authority.actor.clone(),migration_operation_id:migration,
                    expected_view:expected,snapshot_digest,manifest_digest,window_digest,review_digest:selected.review,
                    restore_operation_digest:latent_state::recovery::RecoveryGuard::capture(&view)?.ok_or(StoreError::Unavailable)?.operation_digest(),
                })
            })())
        }).map_err(protected)?,&codecs).await?.map_err(protected)?.map_err(storage)?;
    let row = Arc::clone(&codecs);
    let current = Arc::clone(&codecs);
    let (snapshot, opened) = awaited(
        store
            .open_snapshot_profile(
                file_config(file),
                Arc::clone(&codecs.original),
                move |key, bytes| row.row(key, bytes),
                Arc::new(move || current.check()),
                codecs.authority.file_bytes,
                latent_state::protected_store::ProtectedSnapshotProfile::SingleNamespace,
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?;
    if let Err(error) = opened.map_err(protected)?.map_err(snapshot_error) {
        retire(snapshot, &codecs).await;
        return Err(error);
    }
    let (snapshot, result) = awaited(
        store
            .resume_restored_migration(
                snapshot,
                request,
                codecs.catalog.primary().schema.clone(),
                Arc::clone(&codecs)
                    as Arc<dyn latent_state::protected_store::RestoredMigrationResumeOwners>,
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?;
    let result = result
        .map_err(protected)?
        .map_err(|error| failure(format!("protected-restored-migration-resume:{error:?}")));
    let retired = retire(snapshot, &codecs).await;
    let receipt = result?;
    Ok(
        serde_json::json!({"action":"resume-restored-migration","receipt":receipt.receipt().encode().map_err(storage)?,
        "view":receipt.receipt().view_token().map_err(storage)?,"replay":receipt.replayed(),
        "snapshotDigest":digest(snapshot_digest),"manifestDigest":digest(manifest_digest),
        "windowAcknowledgement":digest(window_digest),"reviewDigest":digest(codecs.review),
        "resourcePhysicallyRetired":retired}),
    )
}

async fn resume_migration(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
) -> Result<serde_json::Value, PlatformError> {
    let Action::ResumeMigration {
        operation_id,
        migration_operation_id,
        file,
        expected_view,
        migration_expected_view,
        checkpoint_digest,
        checkpoint_manifest_digest,
        ..
    } = &codecs.action
    else {
        return Err(super::denied());
    };
    let selected = Arc::clone(&codecs);
    let operation = operation_id.clone();
    let migration_operation = migration_operation_id.clone();
    let expected = expected_view.clone();
    let migration_view = migration_expected_view.clone();
    let snapshot_digest = checkpoint_digest.clone();
    let manifest_digest = checkpoint_manifest_digest.clone();
    let request = awaited(
        store
            .with_store_retaining(
                StoreIoKind::RecoveryRead,
                1024 * 1024,
                Arc::clone(&codecs) as Arc<dyn std::any::Any + Send + Sync>,
                move |engine| {
                    let view = engine.snapshot()?;
                    Ok((|| {
                        let migration = selected.migration_request(
                            &view,
                            &migration_operation,
                            &migration_view,
                            &snapshot_digest,
                            &manifest_digest,
                        )?;
                        Ok::<_, StoreError>(
                            latent_state::recovery::resume::MigrationResumeRequest {
                                scope: selected.selected_view(&view)?.scope(),
                                operation_id: operation,
                                operator_id: selected.authority.actor.clone(),
                                expected_view: expected,
                                migration,
                                review_digest: selected.review,
                            },
                        )
                    })())
                },
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?
    .map_err(protected)?
    .map_err(storage)?;
    let row = Arc::clone(&codecs);
    let current = Arc::clone(&codecs);
    let (snapshot, opened) = awaited(
        store
            .open_snapshot_profile(
                file_config(file),
                Arc::clone(&codecs.original),
                move |key, bytes| row.row(key, bytes),
                Arc::new(move || current.check()),
                codecs.authority.file_bytes,
                latent_state::protected_store::ProtectedSnapshotProfile::SingleNamespace,
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?;
    let opened = opened.map_err(protected)?.map_err(snapshot_error);
    if let Err(error) = opened {
        retire(snapshot, &codecs).await;
        return Err(error);
    }
    let (snapshot, result) = awaited(
        store
            .resume_migration(
                snapshot,
                request,
                codecs.catalog.primary().schema.clone(),
                Arc::clone(&codecs)
                    as Arc<dyn latent_state::protected_store::AggregateMigrationOwners>,
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?;
    let outcome = result
        .map_err(protected)?
        .map_err(|error| failure(format!("protected-migration-resume:{error:?}")));
    let retired = retire(snapshot, &codecs).await;
    let receipt = outcome?;
    Ok(
        serde_json::json!({"action":"resume-migration", "receipt":receipt.receipt().encode().map_err(storage)?,
        "view":receipt.receipt().view_token().map_err(storage)?, "resourcePhysicallyRetired":retired}),
    )
}

async fn inspect_migration(
    store: &ProtectedStoreOwner,
    codecs: &Arc<Codecs>,
    operation_id: String,
) -> Result<serde_json::Value, PlatformError> {
    let worker = Arc::clone(codecs);
    let job = store
        .with_store_retaining(
            StoreIoKind::RecoveryRead,
            64 * 1024,
            Arc::clone(codecs) as Arc<dyn std::any::Any + Send + Sync>,
            move |engine| {
                let view = engine.snapshot()?;
                let selected = worker.selected_view(&view)?;
                let progress = latent_state::recovery::migration::inspect_progress(
                    &view,
                    &selected.scope(),
                    &worker.authority.actor,
                    &operation_id,
                )?;
                let migration = progress.map(|record| {
                    serde_json::json!({
                        "status": if record.completed() { "completed" } else { "staged" },
                        "checkpointDigest": digest(record.checkpoint_digest()),
                        "checkpointManifestDigest": digest(record.checkpoint_manifest_digest()),
                        "packageDigest": digest(record.package_digest()),
                    })
                });
                worker.check()?;
                Ok(serde_json::json!({
                    "action": "inspect-migration",
                    "operationId": operation_id,
                    "migration": migration,
                    "view": selected.view_token()?,
                }))
            },
        )
        .map_err(protected)?;
    awaited(job, codecs).await?.map_err(protected)
}

async fn open_migration_checkpoint(
    store: &ProtectedStoreOwner,
    codecs: &Arc<Codecs>,
    file: &File,
) -> Result<ProtectedSnapshot, PlatformError> {
    let row = Arc::clone(codecs);
    let current = Arc::clone(codecs);
    let (snapshot, opened) = awaited(
        store
            .open_snapshot_profile(
                file_config(file),
                Arc::clone(&codecs.original),
                move |key, bytes| row.row(key, bytes),
                Arc::new(move || current.check()),
                codecs.authority.file_bytes,
                latent_state::protected_store::ProtectedSnapshotProfile::SingleNamespace,
            )
            .map_err(protected)?,
        codecs,
    )
    .await?;
    let opened = opened.map_err(protected)?.map_err(snapshot_error);
    if let Err(error) = opened {
        retire(snapshot, codecs).await;
        return Err(error);
    }
    Ok(snapshot)
}

async fn migration(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
) -> Result<serde_json::Value, PlatformError> {
    let (Action::StageMigration {
        operation_id,
        file,
        expected_view,
        checkpoint_digest,
        checkpoint_manifest_digest,
        ..
    }
    | Action::CompleteMigration {
        operation_id,
        file,
        expected_view,
        checkpoint_digest,
        checkpoint_manifest_digest,
        ..
    }) = &codecs.action
    else {
        return Err(super::denied());
    };
    let schema = codecs
        .catalog
        .reviewed_schema(&codecs.action)
        .map_err(storage)?
        .clone();
    let selected = Arc::clone(&codecs);
    let operation = operation_id.clone();
    let view_token = expected_view.clone();
    let snapshot_digest = checkpoint_digest.clone();
    let manifest_digest = checkpoint_manifest_digest.clone();
    let request = awaited(
        store
            .with_store_retaining(
                StoreIoKind::RecoveryRead,
                1024 * 1024,
                Arc::clone(&codecs) as Arc<dyn std::any::Any + Send + Sync>,
                move |engine| {
                    let view = engine.snapshot()?;
                    Ok(selected.migration_request(
                        &view,
                        &operation,
                        &view_token,
                        &snapshot_digest,
                        &manifest_digest,
                    ))
                },
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?
    .map_err(protected)?
    .map_err(storage)?;
    let snapshot = open_migration_checkpoint(store, &codecs, file).await?;
    let phase = if matches!(codecs.action, Action::StageMigration { .. }) {
        latent_state::recovery::migration::MigrationPhase::Stage
    } else {
        latent_state::recovery::migration::MigrationPhase::Complete
    };
    let (snapshot, result) = awaited(
        store
            .migrate_aggregate(
                snapshot,
                request,
                schema,
                (
                    latent_state::recovery::migration::AggregateMigrationRecipe::JavaAggregate,
                    phase,
                ),
                Arc::clone(&codecs)
                    as Arc<dyn latent_state::protected_store::AggregateMigrationOwners>,
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?;
    let outcome = result
        .map_err(protected)?
        .map_err(|error| failure(format!("protected-migration:{error:?}")));
    let retired = retire(snapshot, &codecs).await;
    let receipt = outcome?;
    Ok(
        serde_json::json!({"action":if phase == latent_state::recovery::migration::MigrationPhase::Stage {"stage-migration"} else {"complete-migration"},
        "receipt":receipt.progress().encode().map_err(storage)?, "completed":receipt.progress().completed(), "resourcePhysicallyRetired":retired}),
    )
}

async fn snapshot(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
    operation: &str,
    file: &File,
) -> Result<serde_json::Value, PlatformError> {
    let metadata = SnapshotMetadata {
        tenant: codecs.catalog.primary().operation.target().tenant.0.clone(),
        operation_id: operation.into(),
        operator_id: codecs.authority.actor.clone(),
        runtime_digest: codecs.runtime,
        decoder_formats: codecs.catalog.formats.clone(),
        required_artifacts: codecs.catalog.snapshot_artifacts()?,
    };
    let view = Arc::clone(&codecs);
    let artifact = Arc::clone(&codecs);
    let row = Arc::clone(&codecs);
    let current = Arc::clone(&codecs);
    let payload_source = snapshot_payload_source(&codecs);
    let (snapshot, result) = awaited(
        store
            .create_reviewed_snapshot_with_payloads(
                file_config(file),
                metadata,
                Arc::clone(&codecs.original),
                move |source| {
                    view.closure(source)
                        .map_err(latent_state::recovery::snapshot::SnapshotError::Review)
                },
                move |required| artifact.artifact(required),
                move |key, bytes| row.row(key, bytes),
                Arc::new(move || current.check()),
                codecs.authority.file_bytes,
                latent_state::protected_store::ProtectedSnapshotProfile::SingleNamespace,
                payload_source,
            )
            .map_err(protected)?,
        &codecs,
    )
    .await?;
    let outcome = result.map_err(protected)?.map_err(snapshot_error);
    let retired = retire(snapshot, &codecs).await;
    let mut report = with_retirement(snapshot_value(&outcome?), retired);
    if let Some(custody) = codecs.checkpoint.inbox_custody() {
        report["inboxCustody"] = serde_json::json!({
            "checkpointGeneration": codecs.checkpoint.generation(),
            "sourceCount": custody.generation,
            "sourceDigest": digest(custody.digest),
        });
    }
    Ok(report)
}

async fn inspect_snapshot(
    store: &ProtectedStoreOwner,
    codecs: &Arc<Codecs>,
    operation: &str,
    file: &File,
) -> Result<serde_json::Value, PlatformError> {
    let row = Arc::clone(codecs);
    let current = Arc::clone(codecs);
    let (snapshot, result) = awaited(
        store
            .open_snapshot_profile(
                file_config(file),
                Arc::clone(&codecs.original),
                move |key, bytes| row.row(key, bytes),
                Arc::new(move || current.check()),
                codecs.authority.file_bytes,
                latent_state::protected_store::ProtectedSnapshotProfile::SingleNamespace,
            )
            .map_err(protected)?,
        codecs,
    )
    .await?;
    let outcome = result.map_err(protected)?.map_err(snapshot_error);
    let retired = retire(snapshot, codecs).await;
    let receipt = outcome?;
    let manifest = &receipt.manifest;
    let [archived] = manifest.namespaces.as_slice() else {
        return Err(storage(StoreError::Conflict));
    };
    let (namespace, _) = archived.decode().map_err(storage)?;
    if manifest.metadata.operation_id != operation
        || manifest.metadata.operator_id != codecs.authority.actor
        || manifest.metadata.tenant != codecs.namespace.tenant.0
        || manifest.source_store_identity != codecs.identity.encode()
        || namespace.tenant != codecs.namespace.tenant
        || namespace.id != codecs.namespace.id
        || namespace.version.incarnation != codecs.namespace.version.incarnation
    {
        return Err(storage(StoreError::Conflict));
    }
    for artifact in &manifest.metadata.required_artifacts {
        codecs.artifact(artifact).map_err(storage)?;
    }
    codecs
        .fence("namespace-snapshot", || Ok(()))
        .map_err(storage)?;
    let mut report = with_retirement(snapshot_value(&receipt), retired);
    report["action"] = "inspect-snapshot".into();
    Ok(report)
}

fn snapshot_payload_source(
    codecs: &Arc<Codecs>,
) -> Option<Box<dyn latent_state::recovery::snapshot::SnapshotPayloadSource>> {
    #[cfg(target_os = "linux")]
    if codecs.payloads.is_some() {
        return Some(Box::new(SnapshotPayloads(Arc::clone(codecs))));
    }
    let _ = codecs;
    None
}

#[cfg(target_os = "linux")]
struct SnapshotPayloads(Arc<Codecs>);

#[cfg(target_os = "linux")]
impl latent_state::recovery::snapshot::SnapshotPayloadSource for SnapshotPayloads {
    fn stream(
        &mut self,
        view: &latent_state::embedded::ReadView,
        key: &latent_state::embedded::RowKey,
        value: &[u8],
        output: &mut dyn FnMut(
            &[u8],
        )
            -> Result<(), latent_state::recovery::snapshot::SnapshotError>,
    ) -> Result<(), latent_state::recovery::snapshot::SnapshotError> {
        use latent_blobs::local::LocalBlobError;
        use latent_core::native_capacity::NativeBufferClass;
        use latent_state::recovery::snapshot::SnapshotError;

        let codecs = &self.0;
        codecs.check().map_err(SnapshotError::Review)?;
        let (store, provider) = codecs
            .payloads
            .as_ref()
            .ok_or(SnapshotError::Review(StoreError::UnsupportedFormat))?;
        let reference = latent_state::payload_references::owner_reference(key, value)
            .map_err(SnapshotError::Review)?
            .ok_or(SnapshotError::Review(StoreError::Corrupt))?;
        if reference.payload.tenant != provider.tenant
            || reference.payload.provider != provider.id
            || reference.payload.provider_epoch != provider.epoch
            || reference.owner.namespace != codecs.namespace.id.0
            || reference.owner.incarnation != codecs.namespace.version.incarnation
        {
            return Err(SnapshotError::Review(StoreError::UnsupportedFormat));
        }
        let mut scratch = [0; 8192];
        let _memory = codecs
            .original
            .reserve_buffer(NativeBufferClass::Work, scratch.len() as u64)
            .map_err(|_| SnapshotError::Capacity)?;
        let mut output_error = None;
        let transferred = store.stream_required_reference(
            view,
            key,
            value,
            &mut scratch,
            |chunk| {
                output(chunk).map_err(|error| {
                    output_error = Some(error);
                    LocalBlobError::Unavailable
                })
            },
            &|| codecs.check().map_err(|_| LocalBlobError::Cancelled),
        );
        if let Some(error) = output_error {
            return Err(error);
        }
        transferred.map_err(|error| {
            SnapshotError::Review(match error {
                LocalBlobError::Corrupt | LocalBlobError::NotFound | LocalBlobError::Invalid => {
                    StoreError::Corrupt
                }
                LocalBlobError::PermissionDenied => StoreError::UnsupportedFormat,
                LocalBlobError::Capacity => StoreError::Capacity,
                LocalBlobError::Cancelled | LocalBlobError::DeadlineExceeded => {
                    StoreError::SnapshotExpired
                }
                _ => StoreError::Unavailable,
            })
        })
    }
}

async fn metadata_action(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
    settings: &crate::config::state::StateSettings,
) -> Result<serde_json::Value, PlatformError> {
    let worker = Arc::clone(&codecs);
    let kind = if matches!(
        &codecs.action,
        Action::InspectNamespace {} | Action::InspectRetainedCapacity {}
    ) {
        StoreIoKind::RecoveryRead
    } else {
        StoreIoKind::RecoveryWrite
    };
    let memory = codecs
        .original
        .reserve_buffer(
            latent_core::native_capacity::NativeBufferClass::Work,
            8 * 1024 * 1024,
        )
        .map_err(|_| super::capacity())?;
    let job = store.with_store_retaining(kind, 8 * 1024 * 1024, Arc::clone(&codecs) as Arc<dyn std::any::Any + Send + Sync>, move |engine| {
        let _memory = memory;
        let outcome = (|| {
            let view = engine.snapshot()?;
            if matches!(worker.action, Action::InspectRetainedCapacity {}) {
                worker.validate_installation(&view)?;
                let namespace = worker.selected_view(&view)?.namespace;
                let result = serde_json::json!({
                    "action":"inspect-retained-capacity",
                    "tenant":namespace.tenant.0, "namespace":namespace.id.0,
                    "incarnation":namespace.version.incarnation, "generation":namespace.version.generation,
                    "retainedCapacity":capacity::inspect(&view, &namespace)?,
                });
                worker.check()?;
                return Ok((result, false));
            }
            let closure = worker.closure(&view)?;
            let observed = worker.selected_view(&view)?;
            let mut batch = AtomicBatch::default();
            let mut time_changed = false;
            let result = match &worker.action {
                Action::InspectNamespace {} => serde_json::json!({
                    "action":"inspect-namespace",
                    "namespace":observed.namespace.encode().map_err(|_| StoreError::Corrupt)?,
                    "history":observed.history.encode().map_err(|_| StoreError::Corrupt)?,
                    "view":observed.view_token()?,
                    "guard":observed.guard.as_ref().map(RecoveryGuard::encode).transpose()?,
                    "restoreStatus":observed.guard.as_ref().map(restore_review::status),
                    "reviewDigest":digest(worker.review),
                    "publicationEffects":publication_effects(&worker, &view)?,
                    "retainedPayloads": retained_payloads(&worker, &view)?,
                    "retainedFormats":retained_formats(&closure.inventory),
                    "storeCapacity":store_capacity(engine)?,
                    "retainedCapacity":capacity::inspect(&view, &observed.namespace)?,
                    "resultMaintenance":retention::inspect(&view)?
                }),
                Action::InspectCloseEffects { operation_id, effect_ids, reason } => {
                    let plan = inspect(&view, close_scope(&worker), worker.authority.actor.clone(), operation_id.clone(), effect_ids.clone(), reason.clone())?;
                    serde_json::json!({"action":"inspect-close-effects", "acknowledgement":digest(plan.digest()?), "plan":plan})
                },
                Action::CloseEffects { operation_id, plan, acknowledgement } => {
                    let acknowledgement = super::assets::digest_bytes(acknowledgement).map_err(|_| StoreError::Invalid)?;
                    let prepared = prepare(&view, plan, &close_scope(&worker), &worker.authority.actor, operation_id, acknowledgement, worker.time()?)?;
                    batch = prepared.batch;
                    if !prepared.replay { append(&mut batch, DispatchCatalog::prepare_offline_clock(&view, latent_effects::authority::EffectTime { unix_millis: prepared.receipt.observed_at_millis, continuity_proven: true })?)?; time_changed = true; }
                    serde_json::json!({"action":"close-effects", "receipt":prepared.receipt, "replay":prepared.replay})
                },
                Action::Review { expected_view, snapshot_digest, window_acknowledgement } => {
                    let review = restore_review::prepare(
                        &view, &worker, &observed, &closure.inventory, expected_view,
                        snapshot_digest, window_acknowledgement,
                    )?;
                    batch = review.batch;
                    review.report
                },
                Action::Resume { operation_id, expected_view } => {
                    let request = NamespaceResumeRequest { scope: observed.scope(), operation_id: operation_id.clone(), operator_id: worker.authority.actor.clone(), expected_view: expected_view.clone(), review_digest: worker.review };
                    let plan = super::original_resume::prepare(&view, &request, &closure.inventory, worker.checkpoint.inbox_custody().is_some(), worker.authority.deadline, || worker.check())?;
                    let result = serde_json::json!({"action":"resume", "receipt":plan.receipt().encode()?, "view":plan.receipt().view_token()?, "replay":plan.replayed()});
                    batch = plan.into_batch();
                    result
                },
                _ => return Err(StoreError::Invalid),
            };
            drop(view);
            if !batch.expectations.is_empty() || !batch.mutations.is_empty() {
                engine.apply_fenced(batch, || worker.fence(worker.action.purposes()[0], || worker.original.with_live(|| ()).map_err(|_| StoreError::SnapshotExpired)))
                    .map_err(|error| match error { FencedStoreError::Store(error) | FencedStoreError::Fence(error) => error })?;
            }
            worker.check().map_err(|_| StoreError::CommitUncertain)?;
            Ok((result, time_changed))
        })();
        Ok(outcome)
    }).map_err(protected)?;
    let (result, changed) = awaited(job, &codecs)
        .await?
        .map_err(protected)?
        .map_err(storage)?;
    if changed {
        seal(store, &codecs, settings).await?;
    }
    Ok(result)
}

fn retained_payloads(
    codecs: &Codecs,
    view: &latent_state::embedded::ReadView,
) -> Result<serde_json::Value, StoreError> {
    use latent_state::payload_references::{
        required_owner_page, PayloadOwnerKind, MAX_REFERENCE_BYTES, MAX_REFERENCE_UPDATES,
    };

    let operation = &codecs.catalog.primary().operation;
    let mut after = None;
    let (mut state, mut results, mut effects, mut snapshots, mut bytes) =
        (0_u64, 0_u64, 0_u64, 0_u64, 0_u64);
    loop {
        codecs.check()?;
        let page = required_owner_page(
            view,
            after.as_deref(),
            MAX_REFERENCE_UPDATES,
            MAX_REFERENCE_UPDATES * MAX_REFERENCE_BYTES,
        )?;
        for reference in page.references {
            let owner = reference.owner;
            if owner.tenant != operation.target().tenant.0
                || owner.namespace != operation.namespace()
                || owner.incarnation != operation.incarnation()
            {
                continue;
            }
            let count = match owner.kind {
                PayloadOwnerKind::State => &mut state,
                PayloadOwnerKind::Result => &mut results,
                PayloadOwnerKind::Effect => &mut effects,
                PayloadOwnerKind::Snapshot => &mut snapshots,
            };
            *count = count.checked_add(1).ok_or(StoreError::Capacity)?;
            bytes = bytes
                .checked_add(reference.payload.size)
                .ok_or(StoreError::Capacity)?;
        }
        let Some(resume) = page.resume else { break };
        after = Some(resume);
    }
    Ok(serde_json::json!({
        "stateOwners": state.to_string(),
        "resultOwners": results.to_string(),
        "effectOwners": effects.to_string(),
        "snapshotOwners": snapshots.to_string(),
        "referencedBytes": bytes.to_string(),
    }))
}

fn retained_formats(
    inventory: &latent_state::namespace::compatibility::RetainedInventory,
) -> Vec<serde_json::Value> {
    inventory
        .entries()
        .iter()
        .map(|(format, count)| {
            serde_json::json!({
                "kind": format.kind,
                "identity": format.identity,
                "rows": count.rows.to_string(),
                "bytes": count.bytes.to_string(),
                "unresolved": count.unresolved.to_string(),
            })
        })
        .collect()
}

fn publication_effects(
    codecs: &Codecs,
    view: &latent_state::embedded::ReadView,
) -> Result<serde_json::Value, StoreError> {
    let operation = &codecs.catalog.primary().operation;
    let publication = operation.publication().publication().as_str();
    let counts = DispatchCatalog::publication_counts(
        view,
        &operation.target().tenant.0,
        operation.namespace(),
        operation.incarnation(),
        publication,
        &mut || codecs.check(),
    )?;
    Ok(serde_json::json!({
        "publication":publication,
        "pending":counts.pending.to_string(),
        "dispatching":counts.active.to_string(),
        "knownFailed":counts.known_failed.to_string(),
        "uncertain":counts.uncertain.to_string(),
        "retryScheduled":counts.retry_scheduled.to_string(),
        "policyBlocked":counts.blocked.to_string(),
        "unresolvedPayloadBytes":counts.payload_bytes.to_string(),
        "hasUnresolvedEffects":counts.oldest_unresolved_millis.is_some()
    }))
}

fn store_capacity(
    engine: &latent_state::embedded::EmbeddedStore,
) -> Result<serde_json::Value, StoreError> {
    let capacity = engine.file_capacity()?;
    let logical = engine.logical_capacity()?;
    Ok(serde_json::json!({
        "rows": logical.rows,
        "rowLimit": logical.row_limit,
        "ordinaryRowLimit": logical.ordinary_row_limit,
        "chargedBytes": logical.charged_bytes,
        "logicalLimitBytes": logical.byte_limit,
        "ordinaryLogicalLimitBytes": logical.ordinary_byte_limit,
        "valueBytes": logical.value_bytes,
        "observedFileBytes": capacity.observed_bytes,
        "fileLimitBytes": capacity.limit_bytes,
        "growthHeadroomBytes": capacity.growth_headroom_bytes,
        "compactionActive": capacity.compaction_active,
    }))
}

async fn seal(
    store: &ProtectedStoreOwner,
    codecs: &Arc<Codecs>,
    settings: &crate::config::state::StateSettings,
) -> Result<(), PlatformError> {
    if codecs.checkpoint.inbox_custody().is_some() {
        let (checkpoint, current) = super::operation::inspect_checkpoint_with_payloads(
            store,
            settings,
            &codecs.original,
            codecs.payloads.as_ref(),
        )
        .await?;
        if current != codecs.checkpoint {
            checkpoint.retire().await;
            return Err(storage(StoreError::Conflict));
        }
        let worker = Arc::clone(codecs);
        let (checkpoint, result) = awaited(
            store
                .advance_checkpoint_with_inbox_inventory(
                    checkpoint,
                    Some(current),
                    codecs.authority.clock.covered_epoch()?,
                    Arc::clone(&codecs.original),
                    crate::config::state::STARTUP_VALIDATOR_BYTES,
                    DispatchCatalog::checkpoint,
                    move |view| worker.inbox_custody(view),
                )
                .map_err(protected)?,
            codecs,
        )
        .await?;
        let result = result.map_err(protected);
        checkpoint.retire().await;
        return result.map(|_| ());
    }
    let (checkpoint, opened) = awaited(
        store
            .open_checkpoint(
                ProtectedCheckpointConfig {
                    root: settings.checkpoint_root.clone(),
                },
                codecs.identity.clone(),
                None,
                Arc::clone(&codecs.original),
                DispatchCatalog::checkpoint,
            )
            .map_err(protected)?,
        codecs,
    )
    .await?;
    opened.map_err(protected)?;
    let (checkpoint, result) = awaited(
        store
            .advance_checkpoint(
                checkpoint,
                Some(codecs.checkpoint.clone()),
                codecs.authority.clock.covered_epoch()?,
                DispatchCatalog::checkpoint,
            )
            .map_err(protected)?,
        codecs,
    )
    .await?;
    let result = result.map_err(protected);
    checkpoint.retire().await;
    result.map(|_| ())
}

fn append(batch: &mut AtomicBatch, other: AtomicBatch) -> Result<(), StoreError> {
    for expected in other.expectations {
        if let Some(prior) = batch
            .expectations
            .iter()
            .find(|prior| prior.key == expected.key)
        {
            if prior.value != expected.value {
                return Err(StoreError::Conflict);
            }
        } else {
            batch.expectations.push(expected);
        }
    }
    for mutation in other.mutations {
        if batch
            .mutations
            .iter()
            .any(|prior| prior.key == mutation.key)
        {
            return Err(StoreError::Conflict);
        }
        batch.mutations.push(mutation);
    }
    Ok(())
}
fn close_scope(codecs: &Codecs) -> CloseScope {
    let operation = &codecs.catalog.primary().operation;
    CloseScope {
        tenant: operation.target().tenant.0.clone(),
        namespace: operation.namespace().into(),
        incarnation: operation.incarnation(),
    }
}
fn file_config(file: &File) -> ProtectedSnapshotConfig {
    ProtectedSnapshotConfig {
        root: file.root.clone(),
        file_name: file.name.clone(),
    }
}
fn snapshot_value(receipt: &SnapshotReceipt) -> serde_json::Value {
    serde_json::json!({"action":"snapshot", "snapshotDigest":digest(receipt.snapshot_digest), "manifestDigest":digest(receipt.manifest_digest), "fileBytes":receipt.file_bytes.to_string(), "manifest":receipt.manifest})
}
fn report_inbox_replay(
    report: &mut serde_json::Value,
    inbox: Option<(
        latent_state::store_identity::InboxCustodyWatermark,
        latent_state::protected_store::InboxHistoryComparison,
    )>,
) {
    if let Some((custody, history)) = inbox {
        report["inboxReplay"] = serde_json::json!({
            "status": "reconciliation-required",
            "sourceInventoryGeneration": custody.generation.to_string(),
            "sourceInventoryDigest": digest(custody.digest),
            "archivedTerminalRows": history.archived_rows.to_string(),
            "currentTerminalRows": history.current_rows.to_string(),
            "terminalHistoryIdentical": history.identical,
        });
    }
}
fn with_retirement(mut value: serde_json::Value, retired: bool) -> serde_json::Value {
    value["resourcePhysicallyRetired"] = retired.into();
    value
}
pub(super) fn digest(bytes: [u8; 32]) -> String {
    format!("sha256:{:x}", latent_core::digest::HexDigest(bytes))
}
async fn retire(mut snapshot: ProtectedSnapshot, codecs: &Codecs) -> bool {
    let witness = snapshot.retirement_witness();
    let cutoff = Instant::now() + std::time::Duration::from_secs(5);
    let _observation = tokio::time::timeout_at(cutoff.into(), snapshot.retire()).await;
    let _ = codecs;
    witness.is_some_and(|witness| witness.has_retired())
}
async fn awaited<T, E: std::fmt::Debug>(
    future: impl std::future::Future<Output = Result<T, E>>,
    codecs: &Codecs,
) -> Result<T, PlatformError> {
    tokio::time::timeout_at(codecs.authority.deadline.into(), future)
        .await
        .map_err(|_| failure("native-original-deadline".into()))?
        .map_err(|error| failure(format!("native-original-job:{error:?}")))
}
fn protected(error: latent_state::protected_store::ProtectedStoreError) -> PlatformError {
    failure(format!("protected-owner:{error:?}"))
}
fn snapshot_error(error: latent_state::recovery::snapshot::SnapshotError) -> PlatformError {
    failure(format!("protected-snapshot:{error:?}"))
}
fn storage(error: StoreError) -> PlatformError {
    failure(format!("native-review:{error:?}"))
}
fn failure(message: String) -> PlatformError {
    PlatformError {
        code: latent_core::PlatformErrorCode::Unavailable,
        message,
        retryable: false,
        details: Vec::new(),
    }
}

#[cfg(test)]
mod tests;
