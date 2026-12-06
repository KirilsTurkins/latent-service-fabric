use super::fixture::*;
use latent_blobs::{
    local::{LocalBlobError, LocalBlobLimits, LocalBlobStore},
    BlobReference,
};
use latent_core::PlatformErrorCode;
use latent_state::{
    embedded::AtomicBatch,
    payload_references::{
        PayloadOwner, PayloadOwnerKind, PayloadReference, PreparedPayloadReferences,
    },
};
use std::os::unix::fs::DirBuilderExt;

async fn retired_payload(
    fixture: &Fixture,
    scope: TenantId,
) -> (Arc<LocalBlobStore>, BlobReference) {
    let path = fixture.root.path().join("protected-payloads");
    std::fs::DirBuilder::new()
        .mode(0o700)
        .create(&path)
        .unwrap();
    fixture
        .store
        .with_store(StoreIoKind::RecoveryWrite, 1024 * 1024, move |engine| {
            let blobs =
                LocalBlobStore::open_durable(&path, "private", LocalBlobLimits::default(), engine)
                    .unwrap();
            let mut writer = blobs
                .create(&scope, "text/plain", Some(7), &|| Ok(()))
                .unwrap();
            writer.write(0, b"retired", &|| Ok(())).unwrap();
            let blob = writer.seal(&|| Ok(())).unwrap();
            let pin = blobs
                .capture_durable_reference(&scope, &blob, &|| Ok(()))
                .unwrap();
            let view = engine.snapshot()?;
            let mut payload = blobs.retention_identity(&view, &scope, &blob).unwrap();
            payload.provider = "local-test".into();
            drop(view);
            let reference = PayloadReference {
                owner: PayloadOwner {
                    tenant: scope.0.clone(),
                    namespace: "transactional-aggregate".into(),
                    incarnation: 1,
                    kind: PayloadOwnerKind::Result,
                    identity: [7; 32],
                    generation: 1,
                    format: "result-v1".into(),
                },
                payload,
            };
            for change in [(None, Some(reference.clone())), (Some(reference), None)] {
                let view = engine.snapshot()?;
                let mut batch = AtomicBatch::default();
                let plan = PreparedPayloadReferences::prepare(&view, &[change])?;
                let usage = latent_state::tenant::prepare_update(
                    &view,
                    &scope,
                    plan.tenant_delta(&scope)?,
                )?;
                plan.append_to(&mut batch)?;
                usage.append_to(&mut batch)?;
                drop(view);
                engine.apply(batch)?;
            }
            drop(pin);
            Ok((blobs, blob))
        })
        .unwrap()
        .await
        .unwrap()
        .unwrap()
}

#[tokio::test]
async fn protected_reclamation_removes_only_the_selected_original_payload() {
    let mut fixture = Box::pin(Fixture::with_namespace(1, false)).await;
    let tenant = TenantId("examples".into());
    let (blobs, blob) = retired_payload(&fixture, tenant.clone()).await;
    fixture.idle().await;
    Arc::get_mut(&mut fixture.codecs).unwrap().payloads = Some((
        blobs.clone(),
        crate::config::ProviderIdentity {
            id: "local-test".into(),
            tenant: tenant.0.clone(),
            service: "blob-host".into(),
            epoch: 1,
        },
    ));
    let inspect = || Action::InspectPayloadOwners {
        digest: blob.digest.0.clone(),
        size_bytes: blob.size_bytes,
        media_type: blob.media_type.clone(),
        cursor: None,
        review_reclamation: true,
    };
    let reader = blobs.open_read(&tenant, &blob, &|| Ok(())).unwrap();
    fixture.reseal(inspect());
    let held = super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(held["owners"], json!([]));
    assert!(held["reclaimToken"].is_null());
    fixture.idle().await;
    fixture.reseal(Action::InspectRetiredPayloads { cursor: None });
    let held = super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(held["candidates"], json!([]));
    drop(reader);
    fixture.idle().await;
    fixture.reseal(inspect());
    let inspected =
        super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
            .await
            .unwrap();
    assert_eq!(inspected["owners"], json!([]));
    let view: Vec<u8> = serde_json::from_value(inspected["view"].clone()).unwrap();
    let token = inspected["reclaimToken"].as_str().unwrap();
    fixture.idle().await;
    fixture.reseal(Action::InspectRetiredPayloads { cursor: None });
    let listed = super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(
        listed["candidates"],
        json!([{
            "digest": blob.digest.0,
            "sizeBytes": 7,
            "mediaType": "text/plain",
            "reclaimToken": token,
        }])
    );
    assert!(listed["nextCursor"].is_null());
    let action = |view| Action::ReclaimRetiredPayload {
        digest: blob.digest.0.clone(),
        size_bytes: blob.size_bytes,
        media_type: blob.media_type.clone(),
        expected_view: view,
        reclaim_token: token.into(),
    };
    fixture.idle().await;
    let mut stale = view.clone();
    stale[0] ^= 1;
    fixture.reseal(action(stale));
    let error = super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap_err();
    assert_eq!(error.code, PlatformErrorCode::StateConflict);
    fixture.idle().await;
    fixture.reseal(action(view));
    let reclaimed =
        super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
            .await
            .unwrap();
    assert_eq!(reclaimed["reclaimedBytes"], "7");
    assert!(matches!(
        blobs.open_read(&tenant, &blob, &|| Ok(())),
        Err(LocalBlobError::NotFound)
    ));
    fixture.idle().await;
    fixture.reseal(Action::InspectRetiredPayloads { cursor: None });
    let listed = super::super::execute(&fixture.store, fixture.codecs.clone(), &fixture.settings)
        .await
        .unwrap();
    assert_eq!(listed["candidates"], json!([]));
    assert!(fixture.finish().await);
}
