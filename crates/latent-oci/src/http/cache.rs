//! Raw storage never replaces remote authorization or checked package assembly.
mod acquire;
mod job;
mod protocol;
#[cfg(test)]
mod tests;

use super::{exhausted, HttpOciRegistry, Operation, Result};
use crate::OciDescriptor;
use acquire::{destination, Destination};
use job::{owned_job, BlobBuffer};
use latent_artifacts::{RawArtifactCache, RawArtifactKey, RawArtifactPin};
use latent_core::PlatformErrorCode;
use std::sync::Arc;
use tokio::sync::OwnedSemaphorePermit;

impl HttpOciRegistry {
    /// Keep transfer and ordering decisions next to the cache ownership rules.
    /// The entire graph has already been leased and checked against the config.
    pub(crate) async fn download_layers(
        &self,
        descriptors: &[latent_artifacts::package::ArtifactDescriptor],
        operation: Arc<Operation>,
        graph: &mut OwnedSemaphorePermit,
    ) -> Result<Vec<Box<[u8]>>> {
        let mut layers = Vec::with_capacity(descriptors.len());
        let mut pending = descriptors.iter().peekable();
        while let Some(descriptor) = pending.next() {
            let first = super::blob_descriptor(descriptor);
            if self.cache.is_none()
                && pending
                    .peek()
                    .is_some_and(|next| next.digest != descriptor.digest)
            {
                if let Some(_slot) = self.transport.spare_download_slot() {
                    let second =
                        super::blob_descriptor(pending.next().expect("checked descriptor"));
                    // No task outlives this call. Both GETs and all body reads
                    // use the parent deadline. Keep the extra slot through
                    // retirement of both futures, including a failed peer.
                    let (left, right) = tokio::try_join!(
                        self.fetch_blob(&first, operation.deadline),
                        self.fetch_blob(&second, operation.deadline),
                    )?;
                    layers.push(left.into_boxed_slice());
                    layers.push(right.into_boxed_slice());
                    continue;
                }
            }
            let bytes = self
                .fetch_package_blob(&first, operation.clone(), graph)
                .await?;
            layers.push(bytes.into_boxed_slice());
        }
        Ok(layers)
    }

    /// Return the exact digest and length checked bytes. A cache pin alone
    /// is insufficient. Every hit requires current remote authorization and
    /// a complete validated read into the operation's own buffer.
    pub(super) async fn fetch_package_blob(
        &self,
        descriptor: &OciDescriptor,
        operation: Arc<Operation>,
        graph: &mut OwnedSemaphorePermit,
    ) -> Result<Vec<u8>> {
        let Some(cache) = &self.cache else {
            return self.fetch_blob(descriptor, operation.deadline).await;
        };
        let size = usize::try_from(descriptor.size_bytes)
            .map_err(|_| exhausted("oci-size-not-addressable"))?;
        let permit = graph
            .split(size)
            .ok_or_else(|| exhausted("oci-materialization-limit"))?;
        let buffer = BlobBuffer::new(permit);
        let key = RawArtifactKey::Blob(
            descriptor
                .digest
                .parse()
                .map_err(|_| super::invalid("invalid-oci-blob-digest"))?,
        );
        let buffer = self
            .cached_blob(cache, key, descriptor, operation, buffer)
            .await?;
        let BlobBuffer { bytes, permit } = buffer;
        graph.merge(permit);
        Ok(bytes)
    }

    async fn cached_blob(
        &self,
        cache: &Arc<RawArtifactCache>,
        key: RawArtifactKey,
        descriptor: &OciDescriptor,
        operation: Arc<Operation>,
        mut buffer: BlobBuffer,
    ) -> Result<BlobBuffer> {
        if let Some(pin) = cache.try_pin(&key)? {
            let (returned, hit) = self
                .cached_read(pin, descriptor, operation.clone(), buffer)
                .await?;
            buffer = returned;
            if hit {
                return Ok(buffer);
            }
        }
        let (returned, target) =
            destination(cache, key, descriptor.size_bytes, operation.clone(), buffer).await?;
        buffer = returned;
        let write = match target {
            Destination::Write(write) => write,
            Destination::Read(pin) => {
                // One re-pin after another owner committed between lookup and
                // reservation. A second corrupt/raced incarnation is an error.
                let (buffer, hit) = self.cached_read(pin, descriptor, operation, buffer).await?;
                return if hit {
                    Ok(buffer)
                } else {
                    Err(super::corrupt("oci-cache-fill-raced"))
                };
            }
        };
        // Reservation includes disk/staging/index/work pressure BEFORE GET.
        buffer.bytes = self.fetch_blob(descriptor, operation.deadline).await?;
        let (buffer, outcome) = owned_job(operation, buffer, move |buffer| {
            drop(write.publish(&buffer.bytes)?);
            Ok(())
        })
        .await?;
        outcome?;
        Ok(buffer)
    }

    async fn cached_read(
        &self,
        pin: RawArtifactPin,
        descriptor: &OciDescriptor,
        operation: Arc<Operation>,
        mut buffer: BlobBuffer,
    ) -> Result<(BlobBuffer, bool)> {
        if !self
            .authorize_cached_blob(descriptor, operation.deadline)
            .await?
        {
            // HEAD unsupported: GET remains the authorization/integrity boundary.
            drop(pin);
            buffer.bytes = self.fetch_blob(descriptor, operation.deadline).await?;
            return Ok((buffer, true));
        }
        let (mut buffer, outcome) =
            read_cached(pin, descriptor.size_bytes, operation, buffer).await?;
        match outcome {
            Ok(()) => Ok((buffer, true)),
            Err(error)
                if matches!(
                    error.code,
                    PlatformErrorCode::CorruptArtifact | PlatformErrorCode::NotFound
                ) =>
            {
                // Invalid exact incarnation stays charged until bounded cleanup.
                buffer.bytes = Vec::new();
                Ok((buffer, false))
            }
            Err(error) => Err(error),
        }
    }
}

async fn read_cached(
    pin: RawArtifactPin,
    size: u64,
    operation: Arc<Operation>,
    buffer: BlobBuffer,
) -> Result<(BlobBuffer, Result<()>)> {
    if pin.size_bytes() != size {
        return Err(super::corrupt("oci-cached-descriptor-size-mismatch"));
    }
    let read = pin.reserve_read(size)?;
    let size = usize::try_from(size).map_err(|_| exhausted("oci-size-not-addressable"))?;
    owned_job(operation, buffer, move |buffer| {
        buffer
            .bytes
            .try_reserve_exact(size)
            .map_err(|_| exhausted("oci-response-allocation-limit"))?;
        buffer.bytes.resize(size, 0);
        read.read_into(&mut buffer.bytes)
    })
    .await
}
