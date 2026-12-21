mod encoding;
mod hashing;
#[cfg(test)]
mod oracle;
mod projection;

use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use latent_core::{DeploymentId, PlatformError, PlatformErrorCode};
use latent_manifest::{
    __serde::{Deserialize, Serialize},
    __serde_json as json, DeploymentManifest, JsonManifestCodec, ManifestCodec,
};

use super::compiler::CompiledCatalog;
use super::observation::{count, maximum, Work};
use super::{error, DirectoryDeploymentRepositoryConfig, OwnerLock};

#[cfg(test)]
pub(super) mod faults;

pub(super) const STATE_FILE: &str = "catalog.json";
const PENDING_FILE: &str = ".catalog.pending";
const OWNER_FILE: &str = ".catalog.lock";
const INITIALIZED_FILE: &str = "INITIALIZED";
const INITIALIZED_PENDING_FILE: &str = ".INITIALIZED.pending";
const INITIALIZED_CONTENT: &[u8] = b"lsf-deployment-catalog-v1\n";

/// Keep only a compact encoding of each decoded object, never unverified
/// raw input. The same Value parser and sorted-key encoding determine the
/// envelope checksum, including arbitrary precision numbers and escaping.
#[derive(Serialize)]
#[serde(crate = "latent_manifest::__serde", transparent)]
pub(super) struct NormalizedDeployment(Box<json::value::RawValue>);

impl<'de> Deserialize<'de> for NormalizedDeployment {
    fn deserialize<D: latent_manifest::__serde::Deserializer<'de>>(
        input: D,
    ) -> Result<Self, D::Error> {
        let value = json::Value::deserialize(input)?;
        json::value::to_raw_value(&value)
            .map(Self)
            .map_err(latent_manifest::__serde::de::Error::custom)
    }
}

#[derive(Serialize, Deserialize)]
#[serde(crate = "latent_manifest::__serde", deny_unknown_fields)]
pub(super) struct Payload<D = NormalizedDeployment> {
    pub generation: u64,
    pub generated_at_unix_millis: u64,
    deployments: Vec<D>,
    pub snapshot: json::Value,
    // Omission preserves the exact v1 typed payload serialization used by its checksum.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    object_generations: Option<Vec<StoredObjectGeneration>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub control: Option<ControlPayload>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    publication_pins: Option<Vec<StoredPublicationPin>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub capability_bindings: Option<Vec<super::bindings::model::StoredBinding>>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(crate = "latent_manifest::__serde", deny_unknown_fields)]
pub(super) struct ControlPayload {
    pub transaction_version: u64,
    pub rollouts: super::rollouts::table::TableData,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "crate::deployment_operations::codec::present"
    )]
    pub deployment_operations: Option<super::operations::table::TableData>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "crate::deployment_operations::codec::present"
    )]
    pub http_routes: Option<super::http::table::TableData>,
}
#[derive(Serialize)]
#[serde(crate = "latent_manifest::__serde")]
pub(super) struct ControlPayloadRef<'a> {
    pub transaction_version: u64,
    pub rollouts: &'a super::rollouts::table::TableData,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub deployment_operations: Option<&'a super::operations::table::TableData>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub http_routes: Option<&'a super::http::table::TableData>,
}

#[derive(Serialize, Deserialize)]
#[serde(crate = "latent_manifest::__serde", deny_unknown_fields)]
struct StoredObjectGeneration {
    id: String,
    generation: u64,
}

#[derive(Serialize, Deserialize)]
#[serde(crate = "latent_manifest::__serde", deny_unknown_fields)]
pub(super) struct Record<D = NormalizedDeployment> {
    format_version: u32,
    pub checksum: String,
    pub payload: Payload<D>,
}

#[derive(Serialize, Deserialize)]
#[serde(crate = "latent_manifest::__serde", deny_unknown_fields)]
struct StoredPublicationPin {
    id: String,
    publication: String,
}

impl Record {
    pub(super) fn publication_pins(
        &self,
        deployments: &BTreeMap<DeploymentId, DeploymentManifest>,
    ) -> Result<Option<super::compiler::PublicationPins>, PlatformError> {
        let Some(entries) = &self.payload.publication_pins else {
            return Ok(None);
        };
        if entries.len() > deployments.len() {
            return Err(corrupt());
        }
        let mut pins = BTreeMap::new();
        for entry in entries {
            let id = DeploymentId(entry.id.clone());
            let manifest = deployments.get(&id).ok_or_else(corrupt)?;
            let publication: latent_core::PublicationId =
                entry.publication.parse().map_err(|_| corrupt())?;
            if manifest
                .publication
                .as_ref()
                .is_some_and(|value| value != &publication)
                || pins.insert(id, publication).is_some()
            {
                return Err(corrupt());
            }
        }
        Ok(Some(pins))
    }

    pub(super) fn object_generations(
        &self,
        deployments: &BTreeMap<DeploymentId, DeploymentManifest>,
    ) -> Result<BTreeMap<DeploymentId, u64>, PlatformError> {
        match (self.format_version, &self.payload.object_generations) {
            (5..=7, Some(stored)) if stored.len() == deployments.len() => {
                let mut versions = BTreeMap::new();
                for entry in stored {
                    let id = DeploymentId(entry.id.clone());
                    if entry.generation == 0
                        || entry.generation > self.payload.generation
                        || !deployments.contains_key(&id)
                        || versions.insert(id, entry.generation).is_some()
                    {
                        return Err(corrupt());
                    }
                }
                Ok(versions)
            }
            _ => Err(corrupt()),
        }
    }

    pub(super) fn discard_deployment_bytes(&mut self) {
        self.payload.deployments = Vec::new();
    }

    pub(super) fn deployments(
        &self,
        config: DirectoryDeploymentRepositoryConfig,
    ) -> Result<BTreeMap<DeploymentId, DeploymentManifest>, PlatformError> {
        if self.payload.deployments.len() > config.max_deployments {
            return Err(error(
                PlatformErrorCode::ResourceExhausted,
                "deployment-count-limit",
            ));
        }
        let codec = JsonManifestCodec::default();
        let mut deployments = BTreeMap::new();
        for value in &self.payload.deployments {
            let deployment = codec
                .decode_deployment(value.0.get().as_bytes())
                .map_err(|_| corrupt())?;
            if deployments
                .insert(deployment.id.clone(), deployment)
                .is_some()
            {
                return Err(error(
                    PlatformErrorCode::CorruptArtifact,
                    "duplicate-persisted-deployment-id",
                ));
            }
        }
        if self.payload.generation == 0 && !deployments.is_empty() {
            return Err(corrupt());
        }
        Ok(deployments)
    }
}

pub(super) fn own_root(root: &Path) -> Result<(PathBuf, OwnerLock), PlatformError> {
    let root = create_durable_root(root)?;
    regular_or_absent(&root.join(OWNER_FILE))?;
    let owner = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(root.join(OWNER_FILE))
        .map_err(io_error)?;
    owner
        .try_lock()
        .map_err(|_| error(PlatformErrorCode::Unavailable, "catalog-root-already-owned"))?;
    let owner = OwnerLock(owner);
    regular_or_absent(&root.join(STATE_FILE))?;
    regular_or_absent(&root.join(PENDING_FILE))?;
    regular_or_absent(&root.join(INITIALIZED_FILE))?;
    regular_or_absent(&root.join(INITIALIZED_PENDING_FILE))?;
    if root.join(INITIALIZED_FILE).exists() {
        let mut marker = Vec::new();
        File::open(root.join(INITIALIZED_FILE))
            .map_err(io_error)?
            .take(INITIALIZED_CONTENT.len() as u64 + 1)
            .read_to_end(&mut marker)
            .map_err(io_error)?;
        if marker != INITIALIZED_CONTENT {
            return Err(corrupt());
        }
        if !root.join(STATE_FILE).exists() {
            return Err(error(
                PlatformErrorCode::CorruptArtifact,
                "initialized-catalog-state-missing",
            ));
        }
    }
    Ok((root, owner))
}

/// Discard non-authoritative staging only after the owned catalog is validated.
pub(super) fn discard_staging(root: &Path) -> Result<(), PlatformError> {
    remove_pending(root)?;
    remove_if_present(&root.join(INITIALIZED_PENDING_FILE))
}

/// Synchronize every link that makes the catalog reachable, leaf to filesystem root.
/// Repeating this on existing paths repairs an earlier failed/interrupted creation:
/// existence alone does not prove that an ancestor's directory entry is durable.
fn create_durable_root(root: &Path) -> Result<PathBuf, PlatformError> {
    // Anchor relative input once before filesystem work or asynchronous suspension.
    let absolute = if root.is_absolute() {
        root.to_owned()
    } else {
        std::env::current_dir().map_err(io_error)?.join(root)
    };
    fs::create_dir_all(&absolute).map_err(io_error)?;
    let absolute = fs::canonicalize(absolute).map_err(io_error)?;
    for directory in absolute.ancestors() {
        sync_directory(directory, IoStep::PathDirectorySync).map_err(|_| {
            error(
                PlatformErrorCode::Unavailable,
                "catalog-path-durability-uncertain",
            )
        })?;
    }
    Ok(absolute)
}

pub(super) fn load(
    root: &Path,
    config: DirectoryDeploymentRepositoryConfig,
    work: &mut Work,
) -> Result<Option<Record>, PlatformError> {
    let file = match File::open(root.join(STATE_FILE)) {
        Ok(file) => file,
        Err(failure) if failure.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(failure) => return Err(io_error(failure)),
    };
    let size = file.metadata().map_err(io_error)?.len();
    if size > config.max_state_bytes as u64 {
        return Err(byte_limit());
    }
    let mut bytes = Vec::new();
    // Metadata is an allocation hint only. The bounded read, format,
    // checksum and rebuilt snapshot checks still inspect the actual bytes.
    bytes
        .try_reserve_exact(usize::try_from(size).map_err(|_| byte_limit())?)
        .map_err(|_| byte_limit())?;
    file.take(config.max_state_bytes as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(io_error)?;
    if bytes.len() > config.max_state_bytes {
        return Err(byte_limit());
    }
    let record: Record = json::from_slice(&bytes).map_err(|_| corrupt())?;
    drop(bytes);
    if !matches!(record.format_version, 5..=7) {
        return Err(error(
            PlatformErrorCode::CorruptArtifact,
            "unsupported-catalog-format-use-fresh-state",
        ));
    }
    let checksum = payload_checksum(&record.payload, config.max_state_bytes, work)?;
    if record.payload.publication_pins.is_none()
        || (record.format_version < 7
            && (record.format_version == 6) != record.payload.capability_bindings.is_some())
        || (record.format_version == 7)
            != record
                .payload
                .control
                .as_ref()
                .is_some_and(|v| v.http_routes.is_some())
        || record
            .payload
            .control
            .as_ref()
            .is_some_and(|v| v.transaction_version < record.payload.generation)
        || record.checksum.as_bytes().strip_prefix(b"sha256:") != Some(checksum.as_slice())
    {
        return Err(corrupt());
    }
    Ok(Some(record))
}

/// The only pairing of a fully validated catalog with its exact durable bytes.
/// No clone, mutable catalog access, or independently supplied byte constructor exists.
pub(super) struct EncodedCatalog {
    catalog: CompiledCatalog,
    bytes: Vec<u8>,
}

/// A compiler-owned route candidate. Ordinary mutation supplies encoded bytes;
/// a combined control owner supplies its metadata before encoding.
pub(super) enum PublicationCandidate {
    Encoded(EncodedCatalog),
    Combined(CompiledCatalog),
}
impl From<EncodedCatalog> for PublicationCandidate {
    fn from(value: EncodedCatalog) -> Self {
        Self::Encoded(value)
    }
}
impl PublicationCandidate {
    pub(super) fn catalog(&self) -> &CompiledCatalog {
        match self {
            Self::Encoded(value) => value.catalog(),
            Self::Combined(value) => value,
        }
    }
    pub(super) fn into_parts(self) -> (CompiledCatalog, Option<Vec<u8>>) {
        match self {
            Self::Encoded(value) => {
                let (catalog, bytes) = value.into_parts();
                (catalog, Some(bytes))
            }
            Self::Combined(catalog) => (catalog, None),
        }
    }
}

impl EncodedCatalog {
    pub(super) fn catalog(&self) -> &CompiledCatalog {
        &self.catalog
    }

    pub(super) fn into_catalog(self) -> CompiledCatalog {
        self.catalog
    }

    pub(super) fn into_parts(self) -> (CompiledCatalog, Vec<u8>) {
        (self.catalog, self.bytes)
    }

    #[cfg(test)]
    pub(super) fn bytes(&self) -> &[u8] {
        &self.bytes
    }
}

pub(super) fn encode(
    catalog: CompiledCatalog,
    config: DirectoryDeploymentRepositoryConfig,
    work: &mut Work,
) -> Result<EncodedCatalog, PlatformError> {
    count!(work, encoder_calls, 1);
    let result = encode_bytes(&catalog, config.max_state_bytes, work);
    if result.is_ok() {
        count!(work, encoder_completed, 1);
    } else {
        count!(work, encoder_failed, 1);
    }
    result.map(|bytes| EncodedCatalog { catalog, bytes })
}

fn encode_bytes(
    catalog: &CompiledCatalog,
    limit: usize,
    work: &mut Work,
) -> Result<Vec<u8>, PlatformError> {
    let mut output = LimitedBytes {
        bytes: Vec::new(),
        limit,
    };
    count!(work, envelope_serializations, 1);
    let result = encoding::write(&mut output, catalog, work);
    count!(work, encoded_buffer_bytes, output.bytes.len());
    maximum!(work, encoded_capacity_max, output.bytes.capacity());
    result.map_err(|_| byte_limit())?;
    Ok(output.bytes)
}

pub(super) fn encode_combined(
    catalog: &CompiledCatalog,
    control: &ControlPayloadRef<'_>,
    limit: usize,
    work: &mut Work,
) -> Result<Vec<u8>, PlatformError> {
    count!(work, encoder_calls, 1);
    let mut output = LimitedBytes {
        bytes: Vec::new(),
        limit,
    };
    count!(work, envelope_serializations, 1);
    let result = encoding::write_with_control(&mut output, catalog, Some(control), work);
    count!(work, encoded_buffer_bytes, output.bytes.len());
    maximum!(work, encoded_capacity_max, output.bytes.capacity());
    if result.is_ok() {
        count!(work, encoder_completed, 1);
    } else {
        count!(work, encoder_failed, 1);
    }
    result.map_err(|_| byte_limit())?;
    Ok(output.bytes)
}

fn payload_checksum(
    payload: &Payload,
    limit: usize,
    work: &mut Work,
) -> Result<[u8; 64], PlatformError> {
    // Same typed canonical traversal and byte bound, with no payload-sized buffer.
    let mut output = hashing::Hashing::new(std::io::sink(), limit);
    count!(work, load_payload_serializations, 1);
    // Group the small writes from the typed JSON traversal for the digest.
    let mut buffered = std::io::BufWriter::with_capacity(8192, &mut output);
    json::to_writer(&mut buffered, payload).map_err(|_| byte_limit())?;
    buffered.flush().map_err(|_| byte_limit())?;
    drop(buffered);
    Ok(output.finish())
}

struct LimitedBytes {
    bytes: Vec<u8>,
    limit: usize,
}

impl Write for LimitedBytes {
    fn write(&mut self, input: &[u8]) -> std::io::Result<usize> {
        let needed = self
            .bytes
            .len()
            .checked_add(input.len())
            .filter(|size| *size <= self.limit)
            .ok_or_else(|| std::io::Error::other("catalog-state-byte-limit"))?;
        if needed > self.bytes.capacity() {
            let capacity = needed
                .max(self.bytes.capacity().saturating_mul(2))
                .min(self.limit);
            self.bytes
                .try_reserve_exact(capacity - self.bytes.len())
                .map_err(std::io::Error::other)?;
        }
        self.bytes.extend_from_slice(input);
        Ok(input.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

pub(super) fn matches_restored_snapshot(mut record: Record, catalog: &CompiledCatalog) -> bool {
    // Compare the entire header, including the absence of unknown fields.
    // Allocate and compare only one projected service at a time.
    let Some(services) = record
        .payload
        .snapshot
        .as_object_mut()
        .and_then(|object| object.remove("services"))
    else {
        return false;
    };
    let json::Value::Array(services) = services else {
        return false;
    };
    let routes = catalog.route_views();
    record.payload.snapshot
        == json::json!({
            "generation": catalog.generation.0,
            "generated_at_unix_millis": catalog.generated_at_unix_millis,
            "bindings": [],
            "policy_digests": [],
        })
        && routes.len() == services.len()
        && routes.zip(services).all(|(route, stored)| {
            json::to_value(projection::Service(route)).is_ok_and(|value| value == stored)
        })
}

#[cfg(test)]
pub(super) fn catalog_snapshot_value(catalog: &CompiledCatalog) -> json::Value {
    let services = catalog
        .route_views()
        .map(|route| {
            let revisions = route
                .revisions()
                .map(|record| {
                    let mut value = json::json!({
                        "revision": record.revision.0,
                        "release": record.deployment.release.0,
                        "weight": record.deployment.route_weight,
                        "attributes": record.attributes,
                    });
                    if let Some(publication) = &record.publication {
                        value["publication"] = json::json!(publication.as_str());
                    }
                    value
                })
                .collect::<Vec<_>>();
            json::json!({
                "route": route.id(),
                "tenant": route.tenant().0,
                "service": route.service().0,
                "revisions": revisions,
            })
        })
        .collect::<Vec<_>>();
    json::json!({
        "generation": catalog.generation.0,
        "generated_at_unix_millis": catalog.generated_at_unix_millis,
        "services": services,
        "bindings": [],
        "policy_digests": [],
    })
}

pub(super) fn stage(root: &Path, bytes: &[u8], work: &mut Work) -> Result<(), PlatformError> {
    count!(work, stage_calls, 1);
    count!(work, stage_requested_bytes, bytes.len());
    remove_pending(root)?;
    let mut pending = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(root.join(PENDING_FILE))
        .map_err(io_error)?;
    checkpoint(IoStep::StateCreated, &root.join(PENDING_FILE)).map_err(io_error)?;
    write_stage(&mut pending, bytes, work)?;
    checkpoint(IoStep::StateWritten, &root.join(PENDING_FILE)).map_err(io_error)?;
    if let Err(failure) = pending.sync_all() {
        count!(work, stage_sync_failures, 1);
        return Err(io_error(failure));
    }
    count!(work, stage_completed, 1);
    count!(work, stage_synced_bytes, bytes.len());
    checkpoint(IoStep::StateFileSynced, &root.join(PENDING_FILE)).map_err(io_error)?;
    Ok(())
}

fn write_stage(
    writer: &mut impl Write,
    bytes: &[u8],
    work: &mut Work,
) -> Result<(), PlatformError> {
    if let Err(failure) = writer.write_all(bytes) {
        count!(work, stage_write_failures, 1);
        work.written(None);
        return Err(io_error(failure));
    }
    work.written(Some(bytes.len()));
    Ok(())
}

pub(super) fn replace(root: &Path) -> Result<(), PlatformError> {
    checkpoint(IoStep::StateRename, &root.join(PENDING_FILE)).map_err(io_error)?;
    fs::rename(root.join(PENDING_FILE), root.join(STATE_FILE)).map_err(io_error)
}

pub(super) fn sync_root(root: &Path) -> Result<(), PlatformError> {
    sync_directory(root, IoStep::StateDirectorySync).map_err(|_| {
        error(
            PlatformErrorCode::Unavailable,
            "commit-durability-uncertain",
        )
    })?;
    // Publish the fixed node-owned marker using the same durability protocol as
    // catalog.json. Never expose an empty/partial marker under its completed name.
    if !root.join(INITIALIZED_FILE).exists() {
        let path = root.join(INITIALIZED_PENDING_FILE);
        regular_or_absent(&path)?;
        remove_if_present(&path)?;
        let mut marker = OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(&path)
            .map_err(io_error)?;
        checkpoint(IoStep::MarkerCreated, &path).map_err(io_error)?;
        let middle = INITIALIZED_CONTENT.len() / 2;
        marker
            .write_all(&INITIALIZED_CONTENT[..middle])
            .map_err(io_error)?;
        checkpoint(IoStep::MarkerPartialWrite, &path).map_err(io_error)?;
        marker
            .write_all(&INITIALIZED_CONTENT[middle..])
            .map_err(io_error)?;
        checkpoint(IoStep::MarkerFileSync, &path).map_err(io_error)?;
        marker.sync_all().map_err(io_error)?;
        checkpoint(IoStep::MarkerRename, &path).map_err(io_error)?;
        fs::rename(&path, root.join(INITIALIZED_FILE)).map_err(io_error)?;
        sync_directory(root, IoStep::MarkerDirectorySync).map_err(io_error)?;
    }
    Ok(())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum IoStep {
    PathDirectorySync,
    StateCreated,
    StateWritten,
    StateFileSynced,
    StateRename,
    StateDirectorySync,
    MarkerCreated,
    MarkerPartialWrite,
    MarkerFileSync,
    MarkerRename,
    MarkerDirectorySync,
}

fn sync_directory(path: &Path, step: IoStep) -> std::io::Result<()> {
    checkpoint(step, path)?;
    File::open(path)?.sync_all()
}

fn checkpoint(step: IoStep, path: &Path) -> std::io::Result<()> {
    #[cfg(test)]
    faults::checkpoint(step, path)?;
    let _ = (step, path);
    Ok(())
}

fn remove_pending(root: &Path) -> Result<(), PlatformError> {
    remove_if_present(&root.join(PENDING_FILE))
}

fn remove_if_present(path: &Path) -> Result<(), PlatformError> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(failure) if failure.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(failure) => Err(io_error(failure)),
    }
}

fn regular_or_absent(path: &Path) -> Result<(), PlatformError> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_file() => Ok(()),
        Ok(_) => Err(error(
            PlatformErrorCode::CorruptArtifact,
            "non-regular-catalog-file",
        )),
        Err(failure) if failure.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(failure) => Err(io_error(failure)),
    }
}

fn io_error(_failure: std::io::Error) -> PlatformError {
    error(PlatformErrorCode::Unavailable, "catalog-io-failure")
}

fn byte_limit() -> PlatformError {
    error(
        PlatformErrorCode::ResourceExhausted,
        "catalog-state-byte-limit",
    )
}

fn corrupt() -> PlatformError {
    error(
        PlatformErrorCode::CorruptArtifact,
        "invalid-persisted-catalog",
    )
}

#[cfg(all(test, feature = "catalog-observation"))]
#[path = "tests/observation_io.rs"]
mod observation_tests;

#[cfg(test)]
mod tests;
