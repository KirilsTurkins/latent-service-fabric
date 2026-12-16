//! Real current signed Catalog capture, protected snapshot, migration and restore.
mod configuration;
mod export;
mod fixture;
mod package;
mod payload_reclamation;
mod policy;
mod restore;
mod seed;

use fixture::*;
use latent_state::{embedded::StoreError, recovery::snapshot::RequiredArtifact};

#[tokio::test]
async fn a_decoder_or_current_publication_id_alone_cannot_select_a_migration_writer() {
    let fixture = Box::pin(Fixture::new(2)).await;
    let catalog = &fixture.codecs.catalog;
    let original = catalog.primary().schema.declaration_digest();
    let mut action = Action::StageMigration {
        operation_id: "select-writer".into(),
        file: fixture.file("installed.snapshot"),
        expected_view: vec![],
        checkpoint_digest: "unused".into(),
        checkpoint_manifest_digest: "unused".into(),
        target_writer: None,
        pending_pause: None,
    };
    assert_eq!(
        catalog
            .reviewed_schema(&action)
            .unwrap()
            .declaration_digest(),
        original
    );
    for publication in catalog
        .schemas
        .iter()
        .map(|one| one.operation.publication().publication().as_str())
        .chain(["missing"])
    {
        let Action::StageMigration { target_writer, .. } = &mut action else {
            unreachable!()
        };
        *target_writer = Some(publication.to_owned());
        assert!(matches!(
            catalog.reviewed_schema(&action),
            Err(StoreError::UnsupportedFormat)
        ));
        assert!(Codecs::identities(catalog, "operator", &action).is_err());
    }
    assert!(fixture.finish().await);
}

#[tokio::test]
async fn protected_snapshot_receipt_recovers_only_the_original_archive() {
    let mut fixture = Box::pin(Fixture::new(1)).await;
    let written = fixture.snapshot().await;
    let original = ["snapshotDigest", "manifestDigest", "fileBytes", "manifest"]
        .map(|key| (key, written.get()[key].clone()));
    drop(written);
    fixture.idle().await;
    fixture.reseal(Action::InspectSnapshot {
        operation_id: "different-export".into(),
        file: fixture.file("installed.snapshot"),
    });
    let refused = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap_err();
    assert!(refused.message.contains("Conflict"), "{refused:?}");
    fixture.idle().await;

    fixture.reseal(Action::InspectSnapshot {
        operation_id: "installed-snapshot".into(),
        file: fixture.file("installed.snapshot"),
    });
    let recovered = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(recovered["action"], "inspect-snapshot");
    for (key, value) in original {
        assert_eq!(recovered[key], value, "{key}");
    }
    assert_eq!(recovered["resourcePhysicallyRetired"], true);
    assert!(fixture.finish().await);
}

#[tokio::test]
async fn protected_result_sweep_checks_the_inspected_generation() {
    let mut fixture = Box::pin(Fixture::with_namespace(1, false)).await;
    fixture.reseal(Action::InspectNamespace {});
    let read = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert!(read["resultMaintenance"].is_null());
    let formats = read["retainedFormats"].as_array().unwrap();
    assert!(formats.iter().any(|format| {
        format["kind"] == "migration-checkpoint"
            && format["rows"].as_str().unwrap().parse::<u64>().unwrap() > 0
            && format["bytes"].as_str().unwrap().parse::<u64>().unwrap() > 0
    }));
    let view: Vec<u8> = serde_json::from_value(read["view"].clone()).unwrap();
    fixture.idle().await;

    fixture.reseal(Action::SweepResultBodies {
        expected_view: view,
        expected_generation: None,
    });
    let result = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    let progress = &result["resultMaintenance"];
    assert_eq!(progress["generation"], "1");
    assert_eq!(progress["passComplete"], true);
    fixture.idle().await;
    let stale = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap_err();
    assert_eq!(stale.message, "protected-result-maintenance:Conflict");
    fixture.idle().await;

    fixture.reseal(Action::InspectNamespace {});
    let inspected = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(&inspected["resultMaintenance"], progress);
    assert!(fixture.finish().await);
}

#[tokio::test]
async fn protected_compaction_checks_the_selected_view_and_preserves_logical_rows() {
    let mut fixture = Box::pin(Fixture::new(1)).await;
    let worker = fixture.codecs.clone();
    let (view, closure) = fixture
        .store
        .with_store(StoreIoKind::RecoveryRead, 8 * 1024 * 1024, move |engine| {
            let snapshot = engine.snapshot()?;
            Ok((
                worker.selected_view(&snapshot)?.view_token()?,
                worker.closure(&snapshot)?,
            ))
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
    fixture.idle().await;
    let mut stale = view.clone();
    stale[0] ^= 1;
    fixture.reseal(Action::CompactNamespace {
        expected_view: stale,
    });
    let refused = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap_err();
    assert!(refused.message.contains("Conflict"), "{refused:?}");

    fixture.idle().await;
    fixture.reseal(Action::CompactNamespace {
        expected_view: view.clone(),
    });
    let result = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(result["view"], json!(view));
    assert!(
        result["fileBytesAfter"]
            .as_str()
            .unwrap()
            .parse::<u64>()
            .unwrap()
            > 0
    );

    fixture.idle().await;
    let worker = fixture.codecs.clone();
    let (after, retained) = fixture
        .store
        .with_store(StoreIoKind::RecoveryRead, 8 * 1024 * 1024, move |engine| {
            let snapshot = engine.snapshot()?;
            Ok((
                worker.selected_view(&snapshot)?.view_token()?,
                worker.closure(&snapshot)?,
            ))
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap();
    assert_eq!(after, view);
    assert_eq!(retained.inventory, closure.inventory);
    assert_eq!(retained.required_artifacts, closure.required_artifacts);
    assert!(fixture.finish().await);
}

fn canonical(fixture: &Fixture) -> RequiredArtifact {
    let source = fixture.codecs.catalog.primary();
    RequiredArtifact {
        identity: format!(
            "package:{}",
            source.operation.publication().package().unwrap()
        ),
        digest: source.schema.declaration().package_digest,
    }
}

fn migration_stage_code(error: &latent_core::PlatformError) -> &'static str {
    match error.message.as_str() {
        "protected-migration:Source(Invalid)" => "Source(Invalid)",
        "protected-migration:Source(Capacity)" => "Source(Capacity)",
        "protected-migration:Source(Conflict)" => "Source(Conflict)",
        "protected-migration:Source(Corrupt)" => "Source(Corrupt)",
        "protected-migration:Source(UnsupportedFormat)" => "Source(UnsupportedFormat)",
        "protected-migration:Source(Unavailable)" => "Source(Unavailable)",
        "protected-migration:Source(CommitUncertain)" => "Source(CommitUncertain)",
        "protected-migration:Source(SnapshotExpired)" => "Source(SnapshotExpired)",
        "protected-migration:Review(Invalid)" => "Review(Invalid)",
        "protected-migration:Review(Capacity)" => "Review(Capacity)",
        "protected-migration:Review(Conflict)" => "Review(Conflict)",
        "protected-migration:Review(Corrupt)" => "Review(Corrupt)",
        "protected-migration:Review(UnsupportedFormat)" => "Review(UnsupportedFormat)",
        "protected-migration:Review(Unavailable)" => "Review(Unavailable)",
        "protected-migration:Review(CommitUncertain)" => "Review(CommitUncertain)",
        "protected-migration:Review(SnapshotExpired)" => "Review(SnapshotExpired)",
        "protected-migration:Deadline" => "Deadline",
        "protected-migration:Capacity" => "Capacity",
        "native-original-deadline" => "native-original-deadline",
        _ => "unmapped",
    }
}

fn migration_error_facts(
    error: &latent_core::PlatformError,
) -> (&'static str, &'static str, &'static str, &'static str) {
    let layer = match error.message.split_once(':').map(|(layer, _)| layer) {
        Some("protected-migration") => "migration",
        Some("protected-snapshot") => "snapshot",
        Some("protected-owner") => "owner",
        Some("native-original-job") => "job",
        Some("native-review") => "native-review",
        Some("restore-stage") => "restore-stage",
        _ if error.message == "native-original-deadline" => "original-deadline",
        _ => "unmapped",
    };
    let owner_io = match error.message.as_str() {
        "protected-owner:Io(CustodyBusy)" => "CustodyBusy",
        _ => "unmapped",
    };
    (
        migration_stage_code(error),
        error.code.wire_code(),
        layer,
        owner_io,
    )
}

async fn assert_staged_migration_status(
    fixture: &mut Fixture,
    checkpoint: serde_json::Value,
    manifest: serde_json::Value,
) {
    fixture.idle().await;
    fixture.reseal(Action::InspectMigration {
        operation_id: "installed-migration".into(),
    });
    let observed = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(observed["action"], "inspect-migration");
    assert_eq!(observed["operationId"], "installed-migration");
    assert_eq!(observed["migration"]["status"], "staged");
    assert_eq!(observed["migration"]["checkpointDigest"], checkpoint);
    assert_eq!(observed["migration"]["checkpointManifestDigest"], manifest);

    fixture.idle().await;
    fixture.reseal(Action::InspectMigration {
        operation_id: "different-migration".into(),
    });
    let missing = super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert!(missing["migration"].is_null());
    assert_eq!(missing["view"], observed["view"]);
}

#[tokio::test]
async fn actual_installed_current_snapshot_stages_migration_under_original_owners() {
    let mut fixture = Box::pin(Fixture::new(1)).await;
    assert_eq!(fixture.codecs.catalog.schemas.len(), 1);
    assert_eq!(
        fixture.codecs.catalog.primary().codec,
        super::super::assets::RecoveryCodec::Aggregate(
            super::super::profile::Profile::CurrentWriter
        )
    );
    let original_owner = fixture.codecs.original.is_from_owner(&fixture.native)
        && fixture.store.uses_native_capacity(&fixture.native)
        && fixture
            .codecs
            .catalog
            .schemas
            .iter()
            .all(|schema| Arc::ptr_eq(&schema.operation.original, &fixture.codecs.original));
    let snapshot = fixture.snapshot().await;
    let required: Vec<RequiredArtifact> = serde_json::from_value(
        snapshot.get()["manifest"]["metadata"]["required_artifacts"].clone(),
    )
    .unwrap();
    let package = fixture
        .codecs
        .catalog
        .primary()
        .operation
        .publication()
        .package()
        .unwrap();
    let bare = required.iter().any(|artifact| {
        artifact.identity == package.as_str()
            && artifact.digest
                == fixture
                    .codecs
                    .catalog
                    .primary()
                    .schema
                    .declaration()
                    .package_digest
    });
    let has_canonical = required.contains(&canonical(&fixture));
    let stage = fixture.stage(snapshot.get(), "installed.snapshot").await;
    let succeeded = stage.get().is_ok();
    let error_code = stage.get().as_ref().err().map(migration_stage_code);
    let error_platform = stage
        .get()
        .as_ref()
        .err()
        .map(|error| error.code.wire_code());
    let error_layer = stage.get().as_ref().err().map(|error| {
        match error.message.split_once(':').map(|(layer, _)| layer) {
            Some("protected-migration") => "migration",
            Some("protected-snapshot") => "snapshot",
            Some("protected-owner") => "owner",
            Some("native-original-job") => "job",
            Some("native-review") => "native-review",
            _ if error.message == "native-original-deadline" => "original-deadline",
            _ => "unmapped",
        }
    });
    if let Ok(value) = stage.get() {
        assert_eq!(value["action"], "stage-migration");
        assert_eq!(value["completed"], false);
        assert_eq!(value["resourcePhysicallyRetired"], true);
    }
    let checkpoint = snapshot.get()["snapshotDigest"].clone();
    let manifest = snapshot.get()["manifestDigest"].clone();
    drop((stage, snapshot));
    if succeeded {
        assert_staged_migration_status(&mut fixture, checkpoint, manifest).await;
    }
    let retired = fixture.finish().await;
    eprintln!(
        "baseline-migration-package: {}",
        json!({
            "catalogCaptured":true,"snapshotSucceeded":true,"barePackageDeclared":bare,
            "canonicalPackageDeclared":has_canonical,"stageErrorCode":error_code,
            "stagePlatformCode":error_platform,"stageErrorLayer":error_layer,
            "originalNativeOwner":original_owner,"nativePhysicallyRetired":retired,
        })
    );
    assert!(bare && original_owner && retired);
    assert!(
        succeeded,
        "actual current snapshot must reach accepted protected migration stage"
    );
}

#[tokio::test]
async fn actual_current_snapshot_package_superset_restores_under_current_authority() {
    let mut fixture = Box::pin(Fixture::new(1)).await;
    let snapshot = fixture.snapshot().await;
    let result = fixture.restore(snapshot.get(), "installed.snapshot").await;
    let restored = result.get().as_ref().is_ok_and(|value| {
        value["action"] == "restore"
            && value["resourcePhysicallyRetired"] == true
            && value["pausedForReconciliation"] == true
    });
    drop((result, snapshot));
    fixture.finish().await;
    assert!(
        restored,
        "the actual newly exported metadata superset must restore"
    );
}

#[tokio::test]
async fn actual_old_current_snapshot_restores_but_missing_package_role_refuses_migration() {
    let mut fixture = Box::pin(Fixture::new(1)).await;
    let legacy = fixture.legacy_metadata("old-current");
    assert!(!legacy.required_artifacts.contains(&canonical(&fixture)));
    let exported = fixture.export_metadata(legacy, "old.snapshot").await;
    let snapshot = exported.get().as_ref().unwrap();
    let stage = fixture.stage(snapshot, "old.snapshot").await;
    let refused = stage
        .get()
        .as_ref()
        .is_err_and(|error| error.message == "protected-migration:Review(UnsupportedFormat)");
    let stage_error = stage.get().as_ref().err().map(migration_error_facts);
    drop(stage);
    let restored = fixture.restore(snapshot, "old.snapshot").await;
    let accepted = restored.get().as_ref().is_ok_and(|value| {
        value["action"] == "restore"
            && value["resourcePhysicallyRetired"] == true
            && value["pausedForReconciliation"] == true
    });
    let restore_error = restored.get().as_ref().err().map(migration_error_facts);
    let restore_flags = restored.get().as_ref().ok().map(|value| {
        (
            value["action"] == "restore",
            value["resourcePhysicallyRetired"] == true,
            value["pausedForReconciliation"] == true,
        )
    });
    drop((restored, exported));
    let retired = fixture.finish().await;
    eprintln!(
        "missing-role-migration-package: {}",
        json!({
            "migrationRefused":refused,"restoreAccepted":accepted,
            "stageErrorCode":stage_error.map(|error| error.0),
            "stagePlatformCode":stage_error.map(|error| error.1),
            "stageErrorLayer":stage_error.map(|error| error.2),
            "stageOwnerIoTag":stage_error.map(|error| error.3),
            "restoreErrorCode":restore_error.map(|error| error.0),
            "restorePlatformCode":restore_error.map(|error| error.1),
            "restoreErrorLayer":restore_error.map(|error| error.2),
            "restoreOwnerIoTag":restore_error.map(|error| error.3),
            "restoreActionMatches":restore_flags.map(|flags| flags.0),
            "restoreResourcePhysicallyRetired":restore_flags.map(|flags| flags.1),
            "restorePausedForReconciliation":restore_flags.map(|flags| flags.2),
            "nativePhysicallyRetired":retired,
        })
    );
    assert!(
        refused && accepted,
        "old current snapshots keep restore compatibility and strict migration refusal"
    );
}

async fn rejected_artifact(kind: &str) {
    let fixture = Box::pin(Fixture::new(1)).await;
    let mut artifact = canonical(&fixture);
    match kind {
        "digest" => artifact.digest[0] ^= 1,
        "role" => {
            artifact.identity = format!(
                "package:{}",
                fixture
                    .codecs
                    .catalog
                    .primary()
                    .operation
                    .publication()
                    .publication()
                    .as_str()
            );
        }
        "foreign" => artifact.identity = format!("package:sha256:{}", "1".repeat(64)),
        _ => unreachable!(),
    }
    let mut metadata = fixture.legacy_metadata(kind);
    metadata.required_artifacts.push(artifact);
    let result = fixture.export_metadata(metadata, "rejected.snapshot").await;
    let refused = result
        .get()
        .as_ref()
        .is_err_and(|error| error.message == "protected-snapshot:Review(UnsupportedFormat)");
    drop(result);
    fixture.finish().await;
    assert!(
        refused,
        "actual protected snapshot must reject the substituted artifact"
    );
}

#[tokio::test]
async fn actual_wrong_package_digest_is_refused_by_protected_snapshot() {
    rejected_artifact("digest").await;
}

#[tokio::test]
async fn actual_same_digest_wrong_package_role_is_refused_by_protected_snapshot() {
    rejected_artifact("role").await;
}

#[tokio::test]
async fn actual_foreign_package_identity_is_refused_by_protected_snapshot() {
    rejected_artifact("foreign").await;
}

#[tokio::test]
async fn actual_canonical_package_requires_original_bare_association() {
    let mut fixture = Box::pin(Fixture::new(1)).await;
    let artifact = canonical(&fixture);
    assert_eq!(fixture.codecs.artifact(&artifact), Ok(()));
    let bare = artifact.identity.strip_prefix("package:").unwrap();
    Arc::get_mut(&mut fixture.codecs)
        .unwrap()
        .catalog
        .artifacts
        .retain(|entry| entry.identity != bare);
    let result = fixture.codecs.artifact(&artifact);
    let refused_producer = fixture.codecs.catalog.snapshot_artifacts().is_err();
    fixture.finish().await;
    assert_eq!(result, Err(StoreError::UnsupportedFormat));
    assert!(refused_producer);
}

#[tokio::test]
async fn actual_four_selected_packages_fit_original_paid_metadata() {
    let fixture = Box::pin(Fixture::new(4)).await;
    assert_eq!(fixture.codecs.catalog.schemas.len(), 4);
    let metadata = fixture.codecs.catalog.snapshot_artifacts().unwrap();
    assert_eq!(
        metadata
            .iter()
            .filter(|entry| entry.identity.starts_with("package:"))
            .count(),
        4
    );
    assert!(metadata.len() <= 52 && metadata.capacity() <= 128);
    let vector_bytes = |entries: &Vec<RequiredArtifact>| {
        entries.capacity() * size_of::<RequiredArtifact>()
            + entries
                .iter()
                .map(|entry| entry.identity.capacity())
                .sum::<usize>()
    };
    let original = vector_bytes(&fixture.codecs.catalog.artifacts)
        + fixture
            .codecs
            .catalog
            .schemas
            .iter()
            .map(|schema| vector_bytes(&schema.artifacts))
            .sum::<usize>();
    let encoded = serde_json::to_vec(&metadata).unwrap();
    // Include the moved input, readback metadata clone and their encoded overlap;
    // all existing schema vectors are counted while their original keeper lives.
    let peak = original + 3 * vector_bytes(&metadata) + 2 * encoded.capacity();
    let conservative_artifact_peak =
        5 * 128 * (size_of::<RequiredArtifact>() + 256) + 4 * 128 * 512;
    let Codecs {
        _metadata: paid_metadata,
        ..
    } = fixture.codecs.as_ref();
    assert_eq!(paid_metadata.bytes(), 1024 * 1024);
    assert!(paid_metadata.is_from_owner(&fixture.native));
    assert!(peak <= conservative_artifact_peak);
    assert!(conservative_artifact_peak < usize::try_from(paid_metadata.bytes()).unwrap());
    eprintln!(
        "migration-package-metadata: {}",
        json!({
            "sources":4,"requiredArtifacts":metadata.len(),"vectorCapacity":metadata.capacity(),
            "actualArtifactPeakBytes":peak,"conservativeArtifactPeakBytes":conservative_artifact_peak,
            "originalPaidMetadataBytes":paid_metadata.bytes(),
        })
    );
    let snapshot = fixture.snapshot().await;
    assert_eq!(
        snapshot.get()["manifest"]["metadata"]["required_artifacts"]
            .as_array()
            .unwrap()
            .len(),
        metadata.len()
    );
    drop((metadata, encoded, snapshot));
    fixture.finish().await;
}

#[tokio::test]
async fn actual_current_policy_withdrawal_refuses_snapshot_output() {
    let fixture = Box::pin(Fixture::new(1)).await;
    policy::revoke(&fixture);
    let metadata = fixture.legacy_metadata("withdrawn");
    let result = fixture
        .export_metadata(metadata, "withdrawn.snapshot")
        .await;
    let refused = result.get().is_err();
    drop(result);
    fixture.finish().await;
    assert!(refused);
}
