//! Read a single bounded page of physical owners in the authorized namespace.
use super::{awaited, digest, protected, storage, Action, Arc, Codecs, ProtectedStoreOwner};
use crate::standalone::state::recovery::request::{PayloadOwnerCursor, RetiredPayloadCursor};
use latent_blobs::{
    local::{LocalBlobError, LocalBlobStore},
    BlobReference,
};
use latent_core::{
    native_capacity::NativeBufferClass, BlobDigest, PlatformError, PlatformErrorCode, TenantId,
};
use latent_state::{
    embedded::{ReadView, StoreError},
    payload_references::{
        retired_payload_heads, review_physical_owner_page, PayloadOwnerKind, PayloadReference,
    },
    store_io::StoreIoKind,
};

const WORK_BYTES: u64 = 1024 * 1024;
const RECLAIM: &str = "reclaim-retired-payload";

pub(super) async fn inspect(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
) -> Result<serde_json::Value, PlatformError> {
    let permit = codecs
        .original
        .reserve_buffer(NativeBufferClass::Work, WORK_BYTES)
        .map_err(|_| super::super::capacity())?;
    let worker = Arc::clone(&codecs);
    let job = store
        .with_store_retaining(
            StoreIoKind::RecoveryRead,
            WORK_BYTES,
            Arc::clone(&codecs) as Arc<dyn std::any::Any + Send + Sync>,
            move |engine| {
                let _permit = permit;
                let view = engine.snapshot()?;
                Ok(match worker.action {
                    Action::InspectRetiredPayloads { .. } => inspect_retired(&worker, &view),
                    _ => inspect_view(&worker, &view),
                })
            },
        )
        .map_err(protected)?;
    awaited(job, &codecs)
        .await?
        .map_err(protected)?
        .map_err(|error| payload_error(error, "payload-owner-view-changed"))
}

fn inspect_view(codecs: &Codecs, view: &ReadView) -> Result<serde_json::Value, StoreError> {
    let Action::InspectPayloadOwners {
        digest: object_digest,
        size_bytes,
        media_type,
        cursor,
        review_reclamation,
    } = &codecs.action
    else {
        return Err(StoreError::Invalid);
    };
    codecs.check()?;
    let (store, reference) = selected_payload(codecs, object_digest, *size_bytes, media_type)?;
    let operation = &codecs.catalog.primary().operation;
    let tenant = &operation.target().tenant;
    let token = codecs.selected_view(view)?.view_token()?;
    let review = digest(codecs.review);
    let continuation = cursor
        .as_ref()
        .map(|cursor| {
            if cursor.view != token || cursor.review_digest != review {
                return Err(StoreError::Conflict);
            }
            let generation = cursor.generation.parse().map_err(|_| StoreError::Invalid)?;
            Ok((generation, cursor.after_owner.as_slice()))
        })
        .transpose()?;
    let physical = store
        .retention_identity(view, tenant, &reference)
        .map_err(blob_error)?;
    let (page, generation) = review_physical_owner_page(view, &physical, continuation)?;
    let reclaim_token = if *review_reclamation && page.references.is_empty() && generation.is_some()
    {
        store
            .inspect_durable_reclamation(view, tenant, &reference, &|| {
                codecs
                    .fence(RECLAIM, || view.is_empty().map(drop))
                    .map_err(|_| LocalBlobError::Unavailable)
            })
            .map_err(blob_error)?
    } else {
        None
    };
    let mut scoped = page
        .references
        .iter()
        .filter(|reference| {
            reference.owner.tenant == tenant.0
                && reference.owner.namespace == operation.namespace()
                && reference.owner.incarnation == operation.incarnation()
        })
        .peekable();
    if let Some(first) = scoped.peek() {
        store
            .verify_required_reference(view, &first.owner_key()?, &first.encode()?, &|| {
                codecs.check().map_err(|_| LocalBlobError::Cancelled)
            })
            .map_err(blob_error)?;
    }
    let owners = scoped.map(describe_owner).collect::<Vec<_>>();
    let next = match page.resume {
        Some(after_owner) => Some(PayloadOwnerCursor {
            view: token.clone(),
            review_digest: review,
            generation: generation.ok_or(StoreError::Corrupt)?.to_string(),
            after_owner,
        }),
        None => None,
    };
    codecs.fence("namespace-inspect", || view.is_empty().map(drop))?;
    let mut result = serde_json::json!({
        "action": "inspect-payload-owners",
        "namespace": operation.namespace(),
        "incarnation": operation.incarnation().to_string(),
        "view": token,
        "digest": object_digest,
        "sizeBytes": size_bytes.to_string(),
        "mediaType": media_type,
        "owners": owners,
        "nextCursor": next,
    });
    if *review_reclamation {
        result["reclaimToken"] = serde_json::json!(reclaim_token);
    }
    Ok(result)
}

fn describe_owner(reference: &PayloadReference) -> serde_json::Value {
    let kind = match reference.owner.kind {
        PayloadOwnerKind::State => "state",
        PayloadOwnerKind::Result => "result",
        PayloadOwnerKind::Effect => "effect",
        PayloadOwnerKind::Snapshot => "snapshot",
    };
    serde_json::json!({
        "kind": kind,
        "identity": digest(reference.owner.identity),
        "generation": reference.owner.generation.to_string(),
        "format": reference.owner.format,
        "provider": reference.payload.provider,
        "providerEpoch": reference.payload.provider_epoch.to_string(),
    })
}

fn inspect_retired(codecs: &Codecs, view: &ReadView) -> Result<serde_json::Value, StoreError> {
    let Action::InspectRetiredPayloads { cursor } = &codecs.action else {
        return Err(StoreError::Invalid);
    };
    codecs.check()?;
    let selected = codecs.selected_view(view)?;
    let token = selected.view_token()?;
    let tenant = &selected.namespace.tenant;
    let generation = latent_state::tenant::inspect(view, tenant)?
        .ok_or(StoreError::Corrupt)?
        .generation
        .to_string();
    let checkpoint_generation = codecs.checkpoint.generation().to_string();
    let review = digest(codecs.review);
    if cursor.as_ref().is_some_and(|cursor| {
        cursor.view != token
            || cursor.tenant_generation != generation
            || cursor.checkpoint_generation != checkpoint_generation
            || cursor.review_digest != review
    }) {
        return Err(StoreError::Conflict);
    }
    let (store, provider) = codecs
        .payloads
        .as_ref()
        .ok_or(StoreError::UnsupportedFormat)?;
    if provider.tenant != tenant.0 {
        return Err(StoreError::UnsupportedFormat);
    }
    let page = retired_payload_heads(
        view,
        tenant,
        cursor.as_ref().map(|cursor| cursor.after_head.as_slice()),
    )?;
    let checkpoint = || {
        codecs
            .fence(RECLAIM, || view.is_empty().map(drop))
            .map_err(|_| LocalBlobError::Unavailable)
    };
    let mut candidates = Vec::new();
    for head in page.payloads {
        if store.namespace() != head.blob_namespace {
            continue;
        }
        let reference = BlobReference {
            tenant: tenant.clone(),
            digest: BlobDigest(digest(head.digest)),
            size_bytes: head.size,
            media_type: head.media_type,
            metadata: latent_core::Metadata::new(),
        };
        let installed = store
            .retention_identity(view, tenant, &reference)
            .map_err(blob_error)?;
        if installed.provider_configuration != head.provider_configuration {
            continue;
        }
        if let Some(reclaim_token) = store
            .inspect_durable_reclamation(view, tenant, &reference, &checkpoint)
            .map_err(blob_error)?
        {
            candidates.push(serde_json::json!({
                "digest": reference.digest.0,
                "sizeBytes": reference.size_bytes,
                "mediaType": reference.media_type,
                "reclaimToken": reclaim_token,
            }));
        }
    }
    let next_cursor = page.resume.map(|after_head| RetiredPayloadCursor {
        view: token.clone(),
        review_digest: review,
        tenant_generation: generation,
        checkpoint_generation,
        after_head,
    });
    codecs.fence(RECLAIM, || view.is_empty().map(drop))?;
    Ok(serde_json::json!({
        "action": "inspect-retired-payloads",
        "view": token,
        "candidates": candidates,
        "nextCursor": next_cursor,
    }))
}

pub(super) async fn reclaim(
    store: &ProtectedStoreOwner,
    codecs: Arc<Codecs>,
) -> Result<serde_json::Value, PlatformError> {
    let permit = codecs
        .original
        .reserve_buffer(NativeBufferClass::Work, WORK_BYTES)
        .map_err(|_| super::super::capacity())?;
    let worker = Arc::clone(&codecs);
    let job = store
        .with_store_retaining(
            StoreIoKind::RecoveryWrite,
            WORK_BYTES,
            Arc::clone(&codecs) as Arc<dyn std::any::Any + Send + Sync>,
            move |engine| {
                let _permit = permit;
                let Action::ReclaimRetiredPayload {
                    digest,
                    size_bytes,
                    media_type,
                    expected_view,
                    reclaim_token,
                } = &worker.action
                else {
                    return Err(StoreError::Invalid);
                };
                let view = engine.snapshot()?;
                let scope = worker.selected_view(&view)?;
                if scope.view_token()? != *expected_view {
                    return Ok(Err(StoreError::Conflict));
                }
                worker.closure(&view)?;
                drop(view);
                let (payloads, reference) =
                    selected_payload(&worker, digest, *size_bytes, media_type)?;
                let checkpoint = || {
                    worker
                        .fence(RECLAIM, || worker.time().map(drop))
                        .map_err(|_| LocalBlobError::Unavailable)
                };
                let result = payloads
                    .reclaim_durable_reference(
                        engine,
                        &scope.namespace.tenant,
                        &reference,
                        reclaim_token,
                        &checkpoint,
                    )
                    .map(|bytes| {
                        serde_json::json!({
                            "action": RECLAIM,
                            "namespace": scope.namespace.id.0,
                            "incarnation": scope.namespace.version.incarnation.to_string(),
                            "digest": digest,
                            "reclaimedBytes": bytes.to_string(),
                        })
                    })
                    .map_err(blob_error);
                Ok(result)
            },
        )
        .map_err(protected)?;
    awaited(job, &codecs)
        .await?
        .map_err(protected)?
        .map_err(|error| payload_error(error, "payload-reclaim-view-changed-or-in-use"))
}

fn selected_payload<'a>(
    codecs: &'a Codecs,
    digest: &str,
    size_bytes: u64,
    media_type: &str,
) -> Result<(&'a LocalBlobStore, BlobReference), StoreError> {
    let (store, provider) = codecs
        .payloads
        .as_ref()
        .ok_or(StoreError::UnsupportedFormat)?;
    let tenant: &TenantId = &codecs.catalog.primary().operation.target().tenant;
    if tenant.0 != provider.tenant {
        return Err(StoreError::UnsupportedFormat);
    }
    Ok((
        store,
        BlobReference {
            tenant: tenant.clone(),
            digest: BlobDigest(digest.into()),
            size_bytes,
            media_type: media_type.into(),
            metadata: latent_core::Metadata::new(),
        },
    ))
}

fn payload_error(error: StoreError, conflict: &'static str) -> PlatformError {
    match error {
        StoreError::Conflict => {
            crate::standalone::error(PlatformErrorCode::StateConflict, conflict)
        }
        _ => storage(error),
    }
}

fn blob_error(error: LocalBlobError) -> StoreError {
    match error {
        LocalBlobError::Corrupt | LocalBlobError::NotFound => StoreError::Corrupt,
        LocalBlobError::Invalid => StoreError::Invalid,
        LocalBlobError::PermissionDenied => StoreError::UnsupportedFormat,
        LocalBlobError::Capacity => StoreError::Capacity,
        LocalBlobError::Busy => StoreError::Conflict,
        LocalBlobError::Uncertain => StoreError::CommitUncertain,
        LocalBlobError::Cancelled | LocalBlobError::DeadlineExceeded => StoreError::SnapshotExpired,
        _ => StoreError::Unavailable,
    }
}
