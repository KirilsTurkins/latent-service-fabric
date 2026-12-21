//! A single final envelope allocation with its checksum patched at a recorded offset.

use std::io::{self, Write};

use latent_manifest::{__serde::Serialize, __serde_json as json};

use super::super::compiler::CompiledCatalog;
use super::super::observation::{count, Work};
use super::{hashing::Hashing, projection::Snapshot, LimitedBytes};

const PREFIX: &[u8] = b"{\"format_version\":5,\"checksum\":\"sha256:";

pub(super) fn write(
    output: &mut LimitedBytes,
    catalog: &CompiledCatalog,
    work: &mut Work,
) -> io::Result<()> {
    write_with_control(output, catalog, None, work)
}

pub(super) fn write_with_control(
    output: &mut LimitedBytes,
    catalog: &CompiledCatalog,
    control: Option<&super::ControlPayloadRef<'_>>,
    work: &mut Work,
) -> io::Result<()> {
    if control.is_some_and(|v| v.http_routes.is_some()) {
        output.write_all(b"{\"format_version\":7,\"checksum\":\"sha256:")?;
    } else if catalog.bindings.data.is_empty() {
        output.write_all(PREFIX)?;
    } else {
        output.write_all(b"{\"format_version\":6,\"checksum\":\"sha256:")?;
    }
    let checksum_start = output.bytes.len();
    output.write_all(&[b'0'; 64])?;
    output.write_all(b"\",\"payload\":")?;
    let start = output.bytes.len();
    count!(work, payload_serializations, 1);
    write_payload(output, catalog, control)?;
    // The bounded owner already has the final contiguous payload. Feed that
    // exact range to the digest once, without a second serialization or copy.
    let mut payload = Hashing::new(io::sink(), output.limit);
    payload.write_all(&output.bytes[start..])?;
    let checksum = payload.finish();
    output.write_all(b"}")?;
    // The reserved range is structural, never a search through user-controlled strings.
    output.bytes[checksum_start..checksum_start + checksum.len()].copy_from_slice(&checksum);
    Ok(())
}

fn value(output: &mut impl Write, value: &(impl Serialize + ?Sized)) -> io::Result<()> {
    json::to_writer(output, value).map_err(io::Error::other)
}

fn write_payload(
    output: &mut impl Write,
    catalog: &CompiledCatalog,
    control: Option<&super::ControlPayloadRef<'_>>,
) -> io::Result<()> {
    output.write_all(b"{\"generation\":")?;
    value(output, &catalog.generation.0)?;
    output.write_all(b",\"generated_at_unix_millis\":")?;
    value(output, &catalog.generated_at_unix_millis)?;
    output.write_all(b",\"deployments\":[")?;
    for (index, record) in catalog.records.iter().enumerate() {
        if index != 0 {
            output.write_all(b",")?;
        }
        // Compiler-created canonical JSON is raw only in the deployment array.
        // The snapshot adapter serializes the same attribute as an escaped string.
        output.write_all(
            record
                .attributes
                .get("lsf.deployment")
                .expect("compiled canonical deployment")
                .as_bytes(),
        )?;
    }
    output.write_all(b"],\"snapshot\":")?;
    value(output, &Snapshot(catalog))?;
    output.write_all(b",\"object_generations\":[")?;
    for (index, (id, generation)) in catalog.versions.iter().enumerate() {
        if index != 0 {
            output.write_all(b",")?;
        }
        value(
            output,
            &Version {
                id: &id.0,
                generation: *generation,
            },
        )?;
    }
    output.write_all(b"]")?;
    if let Some(control) = control {
        output.write_all(b",\"control\":")?;
        value(output, control)?;
    }
    output.write_all(b",\"publication_pins\":[")?;
    let mut first = true;
    for record in catalog.records.iter() {
        if let Some(publication) = &record.publication {
            if !first {
                output.write_all(b",")?;
            }
            first = false;
            value(
                output,
                &Pin {
                    id: &record.deployment.id.0,
                    publication: publication.as_str(),
                },
            )?;
        }
    }
    output.write_all(b"]")?;
    if !catalog.bindings.data.is_empty() {
        output.write_all(b",\"capability_bindings\":")?;
        value(output, catalog.bindings.data.as_ref())?;
    }
    output.write_all(b"}")
}

#[derive(Serialize)]
#[serde(crate = "latent_manifest::__serde")]
struct Pin<'a> {
    id: &'a str,
    publication: &'a str,
}

#[derive(Serialize)]
#[serde(crate = "latent_manifest::__serde")]
struct Version<'a> {
    id: &'a str,
    generation: u64,
}
