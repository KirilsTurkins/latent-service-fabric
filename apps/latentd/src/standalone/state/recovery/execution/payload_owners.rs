//! Read a single bounded page of physical owners in the authorized namespace.
use super::{awaited, digest, protected, storage, Action, Arc, Codecs, ProtectedStoreOwner};
use crate::standalone::state::recovery::request::PayloadOwnerCursor;
use latent_blobs::{local::LocalBlobError, BlobReference};
use latent_core::{
    native_capacity::NativeBufferClass, BlobDigest, PlatformError, PlatformErrorCode,
};
use latent_state::{
    embedded::{ReadView, StoreError},
    payload_references::{review_physical_owner_page, PayloadOwnerKind},
    store_io::StoreIoKind,
};

const WORK_BYTES: u64 = 1024 * 1024;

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
                Ok(inspect_view(&worker, &view))
            },
        )
        .map_err(protected)?;
    awaited(job, &codecs)
        .await?
        .map_err(protected)?
        .map_err(|error| match error {
            StoreError::Conflict => crate::standalone::error(
                PlatformErrorCode::StateConflict,
                "payload-owner-view-changed",
            ),
            _ => storage(error),
        })
}

fn inspect_view(codecs: &Codecs, view: &ReadView) -> Result<serde_json::Value, StoreError> {
    let Action::InspectPayloadOwners {
        digest: object_digest,
        size_bytes,
        media_type,
        cursor,
    } = &codecs.action
    else {
        return Err(StoreError::Invalid);
    };
    codecs.check()?;
    let (store, provider) = codecs
        .payloads
        .as_ref()
        .ok_or(StoreError::UnsupportedFormat)?;
    let operation = &codecs.catalog.primary().operation;
    let tenant = &operation.target().tenant;
    if tenant.0 != provider.tenant {
        return Err(StoreError::UnsupportedFormat);
    }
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
    let reference = BlobReference {
        tenant: tenant.clone(),
        digest: BlobDigest(object_digest.clone()),
        size_bytes: *size_bytes,
        media_type: media_type.clone(),
        metadata: latent_core::Metadata::new(),
    };
    let physical = store
        .retention_identity(view, tenant, &reference)
        .map_err(blob_error)?;
    let (page, generation) = review_physical_owner_page(view, &physical, continuation)?;
    let mut scoped = page
        .references
        .into_iter()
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
    let owners = scoped
        .map(|reference| {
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
        })
        .collect::<Vec<_>>();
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
    Ok(serde_json::json!({
        "action": "inspect-payload-owners",
        "namespace": operation.namespace(),
        "incarnation": operation.incarnation().to_string(),
        "view": token,
        "digest": object_digest,
        "sizeBytes": size_bytes.to_string(),
        "mediaType": media_type,
        "owners": owners,
        "nextCursor": next,
    }))
}

fn blob_error(error: LocalBlobError) -> StoreError {
    match error {
        LocalBlobError::Corrupt | LocalBlobError::NotFound => StoreError::Corrupt,
        LocalBlobError::Invalid => StoreError::Invalid,
        LocalBlobError::PermissionDenied => StoreError::UnsupportedFormat,
        LocalBlobError::Capacity => StoreError::Capacity,
        LocalBlobError::Cancelled | LocalBlobError::DeadlineExceeded => StoreError::SnapshotExpired,
        _ => StoreError::Unavailable,
    }
}
