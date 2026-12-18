//! Finite Rust sync normal-component proof from host-owned original objects.
//!
//! This first profile admits the exact greeting WIT/import/encoder envelope
//! retained alongside the immutable object catalogue. Every main-core byte is
//! independently recomputed. No embedded hash, JSON, rlib or producer selects
//! a catalogue or enables a runtime. Other WIT/import/encoder shapes refuse.
use crate::{RootReceipt, rust_objects};
use sha2::{Digest, Sha256};
use wasmparser::{BinaryReader, Validator, WasmFeatures};

pub mod worker_http;

pub const RUST_PREIMAGE_SECTION: &str = "latent-rust-original-core-v1";
pub const MAX_ORIGINAL_BYTES: usize = 1024 * 1024;
pub const MAX_COMPONENT_BYTES: usize = 2 * 1024 * 1024;
// Admitted BEFORE recomputation. Sixteen2MiB image units cover overlapping
// input/output/reencoder/section/TLS buffers; eightMiB separately covers the
// fixed1221-node/5246-edge graph and bounded scalar signatures; eightMiB covers
// validator state. Original component storage is charged independently.
pub const RUST_VERIFICATION_WORK_BYTES: usize = 48 * 1024 * 1024;
const MAGIC: &[u8; 8] = b"LSFRPR01";
const PUBLIC: &str = "examples:greeting/api@1.0.0#greet";
const POST: &str = "cabi_post_examples:greeting/api@1.0.0#greet";
#[cfg(not(rust_worker_u64_catalogue))]
const SHELL: &[u8] = include_bytes!("rust_catalogue/normal-component-shell.bin");
#[cfg(rust_worker_u64_catalogue)]
const SHELL: &[u8] = include_bytes!("rust_catalogue/worker-u64-v1/normal-component-shell.bin");
#[cfg(rust_worker_u64_catalogue)]
const IDLE_TIMER_SHELL: &[u8] =
    include_bytes!("rust_catalogue/timer-idle-v1/normal-component-shell.bin");
#[cfg(rust_worker_u64_catalogue)]
const PROGRESS_TIMER_SHELL: &[u8] =
    include_bytes!("rust_catalogue/timer-progress-v1/normal-component-shell.bin");
const ORIGINAL_WIT: &[u8] = include_bytes!("rust_catalogue/original-wit-metadata.bin");
const ADAPTED_WIT: &[u8] = include_bytes!("rust_catalogue/adapted-wit-metadata.bin");
const ORIGINAL_PRODUCERS: &[u8] = include_bytes!("rust_catalogue/original-producers.bin");
const ENCODED_PRODUCERS: &[u8] = include_bytes!("rust_catalogue/encoded-producers.bin");

// Fixed host-owned observations for the separately checked uncomposed HTTP
// preview. These inputs do not authenticate or enable the final WAC graph.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
const COMBINED_PREVIEW_SHELL: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-preview-shell.bin");
#[cfg(any(
    rust_worker_u64_catalogue,
    all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    )
))]
const COMBINED_WIT: [&[u8]; 5] = [
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-wit-0.bin"),
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-wit-1.bin"),
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-wit-2.bin"),
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-wit-3.bin"),
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-wit-4.bin"),
];
#[cfg(any(
    rust_worker_u64_catalogue,
    all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    )
))]
const COMBINED_ORIGINAL_PRODUCERS: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-original-producers.bin");
#[cfg(any(
    rust_worker_u64_catalogue,
    all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    )
))]
const COMBINED_ENCODED_PRODUCERS: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-encoded-producers.bin");
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
const COMBINED_FINAL_PREFIX: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-final-prefix.bin");
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
const COMBINED_FINAL_SUFFIX: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-final-suffix.bin");
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
const COMBINED_MAIN_BYTES: usize = 918_807;
// This diagnostic profile is deliberately limited to one retained graph and
// its reconstruction material. Comparing borrowed slices before decoding keeps
// arbitrary inputs out of the allocating source verifier. These immutable
// image bytes are shared host data; they are not a physical cost measurement.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
const COMBINED_FINAL_IMAGE: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-final-component.wasm");
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
const COMBINED_ORIGINAL_DELTA: &[u8] =
    include_bytes!("rust_catalogue/combined-corrected-v1/combined-original-delta.bin");

#[derive(Debug)]
pub struct RustComponentRoutingReceipt {
    pub component_digest: [u8; 32],
    pub original_core_digest: [u8; 32],
    pub main_core_digest: [u8; 32],
    pub catalogue_origin_head: &'static str,
    pub catalogue_origin_recipe: &'static str,
    pub catalogue_body_digest: &'static str,
    pub root: RootReceipt,
    pub actual_component_graph_authenticated: bool,
    pub canonical_creation_enabled: bool,
    pub standard_runtime_qualified: bool,
}

struct Section<'a> {
    kind: u8,
    payload: &'a [u8],
    whole: &'a [u8],
}
fn section<'a>(reader: &mut BinaryReader<'a>) -> Result<Section<'a>, &'static str> {
    let mut snapshot = reader.clone();
    let whole = snapshot
        .read_bytes(snapshot.bytes_remaining())
        .map_err(|_| "rust-component-section-bytes")?;
    let kind = reader
        .read_u8()
        .map_err(|_| "rust-component-section-kind")?;
    let size = reader
        .read_var_u32()
        .map_err(|_| "rust-component-section-size")?;
    let payload = reader
        .read_bytes(size as usize)
        .map_err(|_| "rust-component-section-bytes")?;
    let length = whole.len() - reader.bytes_remaining();
    Ok(Section {
        kind,
        payload,
        whole: &whole[..length],
    })
}
fn custom_name(payload: &[u8]) -> Result<&str, &'static str> {
    let mut reader = BinaryReader::new(payload, 0);
    let size = reader
        .read_var_u32()
        .map_err(|_| "rust-component-custom-name")?;
    if size > 512 {
        return Err("rust-component-custom-name-bound");
    }
    std::str::from_utf8(
        reader
            .read_bytes(size as usize)
            .map_err(|_| "rust-component-custom-name")?,
    )
    .map_err(|_| "rust-component-custom-name")
}
fn header(input: &[u8], component: bool) -> Result<(), &'static str> {
    let magic = if component {
        b"\0asm\x0d\0\x01\0"
    } else {
        b"\0asm\x01\0\0\0"
    };
    if input.get(..8) != Some(magic) {
        return Err("rust-component-framing");
    }
    Ok(())
}

/// Preserve ordinary synchronous Core marshalling while declaring the selected
/// public effect async, so Wasmtime permits its real wait/sleep suspensions.
/// Both complete payloads are immutable host source inputs, never guest facts.
pub fn adapt_original_public_wit(input: &[u8]) -> Result<Vec<u8>, &'static str> {
    use wasm_encoder::{Encode, RawSection};
    if input.len() > MAX_ORIGINAL_BYTES {
        return Err("rust-component-original-byte-bound");
    }
    header(input, false)?;
    let mut reader = BinaryReader::new(&input[8..], 0);
    let mut output = Vec::with_capacity(input.len());
    output.extend_from_slice(&input[..8]);
    let mut count = 0;
    let mut changed = false;
    while !reader.eof() {
        count += 1;
        if count > 512 {
            return Err("rust-component-main-section-bound");
        }
        let current = section(&mut reader)?;
        if current.kind == 0 && custom_name(current.payload)?.starts_with("component-type") {
            if changed || current.payload != ORIGINAL_WIT {
                return Err("rust-component-authentic-original-wit-required");
            }
            output.push(0);
            RawSection {
                id: 0,
                data: ADAPTED_WIT,
            }
            .encode(&mut output);
            changed = true;
        } else {
            output.extend_from_slice(current.whole);
        }
    }
    if !changed {
        return Err("rust-component-authentic-original-wit-required");
    }
    Ok(output)
}

// Raw framing and immutable comparisons happen before any component reader
// could collect an attacker-declared type/start/instance argument vector.
fn main_from_envelope(input: &[u8]) -> Result<&[u8], &'static str> {
    main_from_fixed_envelope(input, SHELL)
}

fn main_from_fixed_envelope<'a>(input: &'a [u8], shell: &[u8]) -> Result<&'a [u8], &'static str> {
    if input.len() > MAX_COMPONENT_BYTES {
        return Err("rust-component-byte-bound");
    }
    header(input, true)?;
    header(shell, true)?;
    let mut actual = BinaryReader::new(&input[8..], 0);
    let mut expected = BinaryReader::new(&shell[8..], 0);
    let mut main = None;
    let mut count = 0;
    while !expected.eof() {
        count += 1;
        if count > 256 {
            return Err("rust-component-shell-section-bound");
        }
        let reference = section(&mut expected)?;
        let current = section(&mut actual)?;
        if reference.kind == 1 && reference.payload.is_empty() {
            if main.replace(current.payload).is_some()
                || current.kind != 1
                || current.payload.len() > MAX_ORIGINAL_BYTES
            {
                return Err("rust-component-single-recomputed-main");
            }
        } else if current.whole != reference.whole {
            return Err("rust-component-original-normal-envelope-mismatch");
        }
    }
    if !actual.eof() {
        return Err("rust-component-unexpected-envelope-tail");
    }
    main.ok_or("rust-component-recomputed-main-missing")
}

// Only the actual consumed original WIT custom payload and exact producer
// merge differ. Executable/data/custom/name bytes retain their original order.
fn compare_encoded_main(source: &[u8], encoded: &[u8]) -> Result<(), &'static str> {
    header(source, false)?;
    header(encoded, false)?;
    let mut original = BinaryReader::new(&source[8..], 0);
    let mut actual = BinaryReader::new(&encoded[8..], 0);
    let mut metadata = false;
    let mut producers = false;
    let mut count = 0;
    while !original.eof() {
        count += 1;
        if count > 512 {
            return Err("rust-component-main-section-bound");
        }
        let expected = section(&mut original)?;
        let name = if expected.kind == 0 {
            Some(custom_name(expected.payload)?)
        } else {
            None
        };
        if name.is_some_and(|name| name.starts_with("component-type")) {
            if metadata || expected.payload != ADAPTED_WIT {
                return Err("rust-component-authentic-original-wit-required");
            }
            metadata = true;
            continue;
        }
        let current = section(&mut actual)?;
        if name == Some("producers") {
            if producers
                || expected.payload != ORIGINAL_PRODUCERS
                || current.kind != 0
                || current.payload != ENCODED_PRODUCERS
            {
                return Err("rust-component-exact-normal-producer-merge");
            }
            producers = true;
        } else if current.whole != expected.whole {
            return Err("rust-component-recomputed-main-mismatch");
        }
    }
    if !actual.eof() || !metadata || !producers {
        return Err("rust-component-incomplete-normal-main");
    }
    Ok(())
}

#[cfg(any(
    rust_worker_u64_catalogue,
    all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    )
))]
fn require_combined_wit(input: &[u8]) -> Result<(), &'static str> {
    if input.len() > MAX_ORIGINAL_BYTES {
        return Err("rust-combined-original-byte-bound");
    }
    header(input, false)?;
    let mut reader = BinaryReader::new(&input[8..], 0);
    let mut sections = 0;
    let mut metadata = 0;
    while !reader.eof() {
        sections += 1;
        if sections > 512 {
            return Err("rust-combined-original-section-bound");
        }
        let current = section(&mut reader)?;
        if current.kind == 0 && custom_name(current.payload)?.starts_with("component-type") {
            if COMBINED_WIT.get(metadata).copied() != Some(current.payload) {
                return Err("rust-combined-original-wit-mismatch");
            }
            metadata += 1;
        }
    }
    if metadata != COMBINED_WIT.len() {
        return Err("rust-combined-original-wit-incomplete");
    }
    Ok(())
}

/// Derive the application core for the current owned-worker HTTP profile.
/// The five complete compiler WIT payloads and the original worker graph
/// must both match. This source proof grants no component or host authority.
pub fn derive_worker_http_core(
    original: &[u8],
) -> Result<(Vec<u8>, rust_objects::RustSourceDerivationReceipt), &'static str> {
    #[cfg(rust_worker_u64_catalogue)]
    {
        require_combined_wit(original)?;
        rust_objects::derive_combined_preview_core(original, PUBLIC, POST, true)
    }
    #[cfg(not(rust_worker_u64_catalogue))]
    {
        let _ = original;
        Err("rust-combined-current-worker-catalogue-required")
    }
}

#[cfg(any(
    rust_worker_u64_catalogue,
    all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    )
))]
fn compare_combined_encoded_main(source: &[u8], encoded: &[u8]) -> Result<(), &'static str> {
    require_combined_wit(source)?;
    header(encoded, false)?;
    let mut original = BinaryReader::new(&source[8..], 0);
    let mut actual = BinaryReader::new(&encoded[8..], 0);
    let mut metadata = 0;
    let mut producers = false;
    let mut count = 0;
    while !original.eof() {
        count += 1;
        if count > 512 {
            return Err("rust-combined-main-section-bound");
        }
        let expected = section(&mut original)?;
        let name = if expected.kind == 0 {
            Some(custom_name(expected.payload)?)
        } else {
            None
        };
        if name.is_some_and(|name| name.starts_with("component-type")) {
            if COMBINED_WIT.get(metadata).copied() != Some(expected.payload) {
                return Err("rust-combined-original-wit-mismatch");
            }
            metadata += 1;
            continue;
        }
        let current = section(&mut actual)?;
        if name == Some("producers") {
            if producers
                || expected.payload != COMBINED_ORIGINAL_PRODUCERS
                || current.kind != 0
                || current.payload != COMBINED_ENCODED_PRODUCERS
            {
                return Err("rust-combined-producer-merge-mismatch");
            }
            producers = true;
        } else if current.whole != expected.whole {
            return Err("rust-combined-recomputed-main-mismatch");
        }
    }
    if !actual.eof() || metadata != COMBINED_WIT.len() || !producers {
        return Err("rust-combined-incomplete-main");
    }
    Ok(())
}

/// A source-bound observation of the fixed uncomposed preview only. The final
/// HTTP graph, host routing, runtime admission and signed execution need their
/// own proofs; this result is not an enablement or a work reservation.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
#[allow(dead_code)]
#[derive(Debug)]
pub(super) struct CombinedPreviewProof {
    pub original_digest: [u8; 32],
    pub preview_digest: [u8; 32],
    pub final_digest: Option<[u8; 32]>,
    pub main_digest: [u8; 32],
    pub uncomposed_preview_authenticated: bool,
    pub final_composition_authenticated: bool,
    pub runtime_qualified: bool,
}

#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
#[allow(dead_code)]
pub(super) fn verify_combined_preview(
    original: &[u8],
    preview: &[u8],
) -> Result<CombinedPreviewProof, &'static str> {
    require_combined_wit(original)?;
    // Exact host-owned envelope checks precede the larger profile's parser.
    let main = main_from_fixed_envelope(preview, COMBINED_PREVIEW_SHELL)?;
    let (derived, proof) = rust_objects::derive_combined_preview_core(
        original,
        PUBLIC,
        POST,
        crate::admission::returns_start_error(main),
    )?;
    if derived.len() > MAX_ORIGINAL_BYTES {
        return Err("rust-combined-derived-byte-bound");
    }
    compare_combined_encoded_main(&derived, main)?;
    Validator::new_with_features(WasmFeatures::all())
        .validate_all(preview)
        .map_err(|_| "rust-combined-invalid-preview")?;
    Ok(CombinedPreviewProof {
        original_digest: proof.original_digest,
        preview_digest: Sha256::digest(preview).into(),
        final_digest: None,
        main_digest: Sha256::digest(main).into(),
        uncomposed_preview_authenticated: true,
        final_composition_authenticated: false,
        runtime_qualified: false,
    })
}

/// Verify the fixed WAC output around the independently recomputed main core.
/// This is still source proof only: no preimage is attached, no engine route is
/// selected, and runtime admission, costs and signed execution remain separate.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
#[allow(dead_code)]
pub(super) fn verify_combined_composition(
    original: &[u8],
    preview: &[u8],
    component: &[u8],
) -> Result<CombinedPreviewProof, &'static str> {
    let main = combined_final_main(component)?;
    let preview_main = main_from_fixed_envelope(preview, COMBINED_PREVIEW_SHELL)?;
    if main != preview_main {
        return Err("rust-combined-final-main-mismatch");
    }
    let mut proof = verify_combined_preview(original, preview)?;
    Validator::new_with_features(WasmFeatures::all())
        .validate_all(component)
        .map_err(|_| "rust-combined-invalid-final-component")?;
    proof.final_digest = Some(Sha256::digest(component).into());
    proof.final_composition_authenticated = true;
    Ok(proof)
}

// Bound and authenticate the complete fixed final envelope before any
// component reader processes its allocating structures.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
fn combined_final_main(component: &[u8]) -> Result<&[u8], &'static str> {
    let main_start = COMBINED_FINAL_PREFIX.len();
    let main_end = main_start
        .checked_add(COMBINED_MAIN_BYTES)
        .ok_or("rust-combined-final-byte-bound")?;
    let expected_length = main_end
        .checked_add(COMBINED_FINAL_SUFFIX.len())
        .ok_or("rust-combined-final-byte-bound")?;
    if component.len() != expected_length || component.len() > MAX_COMPONENT_BYTES {
        return Err("rust-combined-final-byte-bound");
    }
    header(component, true)?;
    if component.get(..main_start) != Some(COMBINED_FINAL_PREFIX)
        || component.get(main_end..) != Some(COMBINED_FINAL_SUFFIX)
    {
        return Err("rust-combined-final-envelope-mismatch");
    }
    component
        .get(main_start..main_end)
        .ok_or("rust-combined-final-byte-bound")
}

/// Authenticated final graph and reconstructed original; not an admission.
/// Build-time catalogue compatibility only; this grants no runtime authority.
#[cfg(feature = "rust-http-combined-preview-diagnostic")]
pub const COMBINED_DIAGNOSTIC_CATALOGUE_AVAILABLE: bool =
    !cfg!(feature = "rust-thread-diagnostic-legacy");

#[cfg(feature = "rust-http-combined-preview-diagnostic")]
#[allow(dead_code)]
#[derive(Debug)]
pub struct CombinedEmbeddedProof {
    pub wrapped_digest: [u8; 32],
    pub final_graph_digest: [u8; 32],
    pub original_digest: [u8; 32],
    pub main_digest: [u8; 32],
    pub final_graph_authenticated: bool,
    pub runtime_qualified: bool,
}

#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
fn fixed_combined_parts(wrapped: &[u8]) -> Result<(&[u8], &[u8]), &'static str> {
    let (component, delta) = crate::rust_original_delta::split_unverified(wrapped)?;
    if component != COMBINED_FINAL_IMAGE || delta != COMBINED_ORIGINAL_DELTA {
        return Err("rust-combined-fixed-material-required");
    }
    Ok((component, delta))
}

/// A non-allocating identity filter for the one retained diagnostic graph.
/// This does not establish source provenance, grant authority, or select an
/// engine: actual execution must still reserve work and recompute the proof.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
pub fn matches_fixed_combined_diagnostic(wrapped: &[u8]) -> bool {
    fixed_combined_parts(wrapped).is_ok()
}

// The incompatible historic catalogue cannot recognize this fixed graph.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    feature = "rust-thread-diagnostic-legacy"
))]
pub fn matches_fixed_combined_diagnostic(_wrapped: &[u8]) -> bool {
    false
}

/// Diagnostic proof of the embedded source and complete fixed final graph.
/// Callers must separately reserve reconstruction/verification work before
/// allocation. This path does not select an engine or authorize execution.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    not(feature = "rust-thread-diagnostic-legacy")
))]
#[allow(dead_code)]
pub fn verify_embedded_combined_diagnostic(
    wrapped: &[u8],
) -> Result<CombinedEmbeddedProof, &'static str> {
    // Equality is only a prefilter: the independent source and final-graph
    // proof below still runs for the accepted fixed material.
    let (component, delta) = fixed_combined_parts(wrapped)?;
    let main = combined_final_main(component)?;
    let original = crate::rust_original_delta::reconstruct(component, delta)?;
    require_combined_wit(&original)?;
    let (derived, source) = rust_objects::derive_combined_preview_core(
        &original,
        PUBLIC,
        POST,
        crate::admission::returns_start_error(main),
    )?;
    if derived.len() > MAX_ORIGINAL_BYTES {
        return Err("rust-combined-derived-byte-bound");
    }
    compare_combined_encoded_main(&derived, main)?;
    Validator::new_with_features(WasmFeatures::all())
        .validate_all(component)
        .map_err(|_| "rust-combined-invalid-final-component")?;
    Ok(CombinedEmbeddedProof {
        wrapped_digest: Sha256::digest(wrapped).into(),
        final_graph_digest: Sha256::digest(component).into(),
        original_digest: source.original_digest,
        main_digest: Sha256::digest(main).into(),
        final_graph_authenticated: true,
        runtime_qualified: false,
    })
}

// Cargo may unify the historic catalogue feature through another dependent.
// It cannot authenticate this graph, so never silently use the wrong catalogue.
#[cfg(all(
    feature = "rust-http-combined-preview-diagnostic",
    feature = "rust-thread-diagnostic-legacy"
))]
pub fn verify_embedded_combined_diagnostic(
    _wrapped: &[u8],
) -> Result<CombinedEmbeddedProof, &'static str> {
    Err("rust-combined-legacy-catalogue-incompatible")
}

/// Source proof only. The host must admit the full work allowance first and
/// retain its component/source owners through compilation, execution and drop.
/// Admission/profile and actual signed runtime qualification remain separate.
pub fn verify_rust_component_routing(
    original: &[u8],
    component: &[u8],
) -> Result<RustComponentRoutingReceipt, &'static str> {
    if original.len() > MAX_ORIGINAL_BYTES {
        return Err("rust-component-original-byte-bound");
    }
    #[cfg(rust_worker_u64_catalogue)]
    let (main, timer) = match main_from_envelope(component) {
        Ok(main) => (main, None),
        Err("rust-component-original-normal-envelope-mismatch") => {
            match main_from_fixed_envelope(component, IDLE_TIMER_SHELL) {
                Ok(main) => (main, Some(rust_objects::TimerGeneration::Idle)),
                Err("rust-component-original-normal-envelope-mismatch") => (
                    main_from_fixed_envelope(component, PROGRESS_TIMER_SHELL)?,
                    Some(rust_objects::TimerGeneration::Progress),
                ),
                Err(error) => return Err(error),
            }
        }
        Err(error) => return Err(error),
    };
    #[cfg(not(rust_worker_u64_catalogue))]
    let main = main_from_envelope(component)?;
    let (expected, proof) = rust_objects::derive_source_core_for_admission(
        original,
        PUBLIC,
        POST,
        crate::admission::returns_start_error(main),
    )?;
    #[cfg(rust_worker_u64_catalogue)]
    if timer != proof.timer_catalogue() {
        return Err("rust-component-timer-envelope-source-mismatch");
    }
    if expected.len() > MAX_ORIGINAL_BYTES {
        return Err("rust-component-derived-byte-bound");
    }
    compare_encoded_main(&expected, main)?;
    // All allocating component structures now equal the fixed host image;
    // every main executable/data byte equals the independently bounded proof.
    Validator::new_with_features(WasmFeatures::all())
        .validate_all(component)
        .map_err(|_| "rust-component-invalid-normal-component")?;
    Ok(RustComponentRoutingReceipt {
        component_digest: Sha256::digest(component).into(),
        original_core_digest: proof.original_digest,
        main_core_digest: Sha256::digest(main).into(),
        catalogue_origin_head: proof.catalogue_origin_head,
        catalogue_origin_recipe: proof.catalogue_origin_recipe,
        catalogue_body_digest: proof.catalogue_body_digest,
        root: proof.root,
        actual_component_graph_authenticated: true,
        canonical_creation_enabled: false,
        standard_runtime_qualified: false,
    })
}

fn preimage(input: &[u8]) -> Result<(&[u8], &[u8]), &'static str> {
    if input.len() > MAX_COMPONENT_BYTES {
        return Err("rust-component-byte-bound");
    }
    header(input, true)?;
    let mut reader = BinaryReader::new(&input[8..], 0);
    let mut count = 0;
    while !reader.eof() {
        count += 1;
        if count > 256 {
            return Err("rust-component-shell-section-bound");
        }
        let start = input.len() - reader.bytes_remaining();
        let current = section(&mut reader)?;
        if current.kind == 0 && custom_name(current.payload)? == RUST_PREIMAGE_SECTION {
            if !reader.eof() {
                return Err("rust-component-single-final-preimage-required");
            }
            let mut payload = BinaryReader::new(current.payload, 0);
            let name_len = payload
                .read_var_u32()
                .map_err(|_| "rust-component-preimage-name")?;
            payload
                .read_bytes(name_len as usize)
                .map_err(|_| "rust-component-preimage-name")?;
            if payload.read_bytes(8).ok() != Some(MAGIC.as_slice()) {
                return Err("rust-component-preimage-version");
            }
            let size = payload
                .read_u32()
                .map_err(|_| "rust-component-preimage-size")? as usize;
            if size > MAX_ORIGINAL_BYTES || size != payload.bytes_remaining() {
                return Err("rust-component-preimage-byte-bound");
            }
            return Ok((
                &input[..start],
                payload
                    .read_bytes(size)
                    .map_err(|_| "rust-component-preimage-bytes")?,
            ));
        }
    }
    Err("rust-component-original-preimage-required")
}

/// Derive the admitted public ABI from the original application produced by Cargo.
pub fn derive_rust_public_core(
    original: &[u8],
) -> Result<(Vec<u8>, rust_objects::RustSourceDerivationReceipt), &'static str> {
    rust_objects::derive_source_core(original, PUBLIC, POST)
}

/// Package only an already source-authenticated ordinary normal component.
/// The original core is untrusted proof material, not an enablement marker.
pub fn attach_rust_original_core(
    original: &[u8],
    component: &[u8],
) -> Result<Vec<u8>, &'static str> {
    use std::borrow::Cow;
    use wasm_encoder::{CustomSection, Section};
    verify_rust_component_routing(original, component)?;
    let total = component
        .len()
        .checked_add(original.len())
        .and_then(|n| n.checked_add(128))
        .ok_or("rust-component-byte-bound")?;
    if total > MAX_COMPONENT_BYTES {
        return Err("rust-component-byte-bound");
    }
    let mut payload = Vec::with_capacity(original.len() + 12);
    payload.extend_from_slice(MAGIC);
    payload.extend_from_slice(&(original.len() as u32).to_le_bytes());
    payload.extend_from_slice(original);
    let custom = CustomSection {
        name: Cow::Borrowed(RUST_PREIMAGE_SECTION),
        data: Cow::Borrowed(&payload),
    };
    let mut output = Vec::with_capacity(total);
    output.extend_from_slice(component);
    output.push(custom.id());
    wasm_encoder::Encode::encode(&custom, &mut output);
    Ok(output)
}

/// Recompute against the compiled original catalogue and normal envelope.
/// Caller-owned preparation accounting must precede this allocating proof.
pub fn verify_embedded_rust_original_core(
    component: &[u8],
) -> Result<RustComponentRoutingReceipt, &'static str> {
    let (normal, original) = preimage(component)?;
    let mut receipt = verify_rust_component_routing(original, normal)?;
    receipt.component_digest = Sha256::digest(component).into();
    Ok(receipt)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(all(
        feature = "rust-http-combined-preview-diagnostic",
        feature = "rust-thread-diagnostic-legacy"
    ))]
    #[test]
    fn combined_graph_refuses_the_incompatible_legacy_catalogue() {
        assert_eq!(
            verify_embedded_combined_diagnostic(b"untrusted").unwrap_err(),
            "rust-combined-legacy-catalogue-incompatible"
        );
    }

    #[cfg(all(
        not(feature = "rust-thread-diagnostic-legacy"),
        not(rust_worker_u64_catalogue)
    ))]
    const ORIGINAL: &[u8] = include_bytes!("rust_catalogue/catalogue-original-core.wasm");
    #[cfg(rust_worker_u64_catalogue)]
    const ORIGINAL: &[u8] = include_bytes!("rust_catalogue/worker-u64-v1/original-core.wasm");
    #[cfg(feature = "rust-thread-diagnostic-legacy")]
    const ORIGINAL: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/legacy-original-core.wasm"));
    #[cfg(all(
        not(feature = "rust-thread-diagnostic-legacy"),
        not(rust_worker_u64_catalogue)
    ))]
    const COMPONENT: &[u8] = include_bytes!("rust_catalogue/catalogue-normal-component.wasm");
    #[cfg(rust_worker_u64_catalogue)]
    const COMPONENT: &[u8] = include_bytes!("rust_catalogue/worker-u64-v1/normal-component.wasm");
    #[cfg(feature = "rust-thread-diagnostic-legacy")]
    const COMPONENT: &[u8] =
        include_bytes!(concat!(env!("OUT_DIR"), "/legacy-normal-component.wasm"));

    #[cfg(all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    ))]
    #[test]
    fn rust_combined_graph_recomputes_original_without_enabling_a_runtime() {
        const ORIGINAL: &[u8] =
            include_bytes!("rust_catalogue/combined-corrected-v1/combined-original-core.wasm");
        const PREVIEW: &[u8] =
            include_bytes!("rust_catalogue/combined-corrected-v1/combined-preview-component.wasm");
        const FINAL: &[u8] =
            include_bytes!("rust_catalogue/combined-corrected-v1/combined-final-component.wasm");
        // The separately bounded preview must not widen the original profile.
        assert!(rust_objects::verify(ORIGINAL).is_err());
        let proof = verify_combined_composition(ORIGINAL, PREVIEW, FINAL).unwrap();
        assert_eq!(
            proof.original_digest,
            <[u8; 32]>::from(Sha256::digest(ORIGINAL))
        );
        assert_eq!(
            proof.preview_digest,
            <[u8; 32]>::from(Sha256::digest(PREVIEW))
        );
        assert_eq!(proof.final_digest, Some(Sha256::digest(FINAL).into()));
        assert!(proof.uncomposed_preview_authenticated);
        assert!(proof.final_composition_authenticated);
        assert!(!proof.runtime_qualified);

        // The exact host envelope, recomputed main and all five original WIT
        // payloads are independent prerequisites, not guest-supplied claims.
        let mut changed = PREVIEW.to_vec();
        let tail = changed.len() - 1;
        changed[tail] ^= 1;
        assert!(verify_combined_composition(ORIGINAL, &changed, FINAL).is_err());
        let main = main_from_fixed_envelope(PREVIEW, COMBINED_PREVIEW_SHELL).unwrap();
        assert_eq!(proof.main_digest, <[u8; 32]>::from(Sha256::digest(main)));
        let start = main.as_ptr() as usize - PREVIEW.as_ptr() as usize;
        let mut changed = PREVIEW.to_vec();
        changed[start + 8] ^= 1;
        assert!(verify_combined_composition(ORIGINAL, &changed, FINAL).is_err());
        let offset = ORIGINAL
            .windows(COMBINED_WIT[0].len())
            .position(|bytes| bytes == COMBINED_WIT[0])
            .unwrap();
        let mut changed = ORIGINAL.to_vec();
        changed[offset + COMBINED_WIT[0].len() - 1] ^= 1;
        assert!(verify_combined_composition(&changed, PREVIEW, FINAL).is_err());
        let mut changed_final = FINAL.to_vec();
        let tail = changed_final.len() - 1;
        changed_final[tail] ^= 1;
        assert!(verify_combined_composition(ORIGINAL, PREVIEW, &changed_final).is_err());
        let mut changed_preview = PREVIEW.to_vec();
        let mut changed_final = FINAL.to_vec();
        changed_preview[start + 12] ^= 1;
        changed_final[COMBINED_FINAL_PREFIX.len() + 12] ^= 1;
        assert!(verify_combined_composition(ORIGINAL, &changed_preview, &changed_final).is_err());
    }

    #[cfg(all(
        feature = "rust-http-combined-preview-diagnostic",
        not(feature = "rust-thread-diagnostic-legacy")
    ))]
    #[test]
    fn combined_embedded_proof_rejects_changed_material_before_reconstruction() {
        let wrapped = crate::rust_original_delta::attach_unverified(
            COMBINED_FINAL_IMAGE,
            COMBINED_ORIGINAL_DELTA,
        )
        .unwrap();
        assert!(matches_fixed_combined_diagnostic(&wrapped));
        assert!(verify_embedded_combined_diagnostic(&wrapped).is_ok());

        // Keep the historical failed bytes as evidence, not an alternative
        // runtime selector after the corrected graph has been selected.
        let historical = crate::rust_original_delta::attach_unverified(
            include_bytes!("rust_catalogue/combined-final-component.wasm"),
            include_bytes!("rust_catalogue/combined-original-delta.bin"),
        )
        .unwrap();
        assert!(!matches_fixed_combined_diagnostic(&historical));
        assert_eq!(
            verify_embedded_combined_diagnostic(&historical).unwrap_err(),
            "rust-combined-fixed-material-required"
        );

        let mut changed_delta = COMBINED_ORIGINAL_DELTA.to_vec();
        *changed_delta.last_mut().unwrap() ^= 1;
        let wrapped =
            crate::rust_original_delta::attach_unverified(COMBINED_FINAL_IMAGE, &changed_delta)
                .unwrap();
        assert!(!matches_fixed_combined_diagnostic(&wrapped));
        assert_eq!(
            verify_embedded_combined_diagnostic(&wrapped).unwrap_err(),
            "rust-combined-fixed-material-required"
        );

        let mut changed_final = COMBINED_FINAL_IMAGE.to_vec();
        changed_final[COMBINED_FINAL_PREFIX.len() + 8] ^= 1;
        let wrapped =
            crate::rust_original_delta::attach_unverified(&changed_final, COMBINED_ORIGINAL_DELTA)
                .unwrap();
        assert!(!matches_fixed_combined_diagnostic(&wrapped));
        assert_eq!(
            verify_embedded_combined_diagnostic(&wrapped).unwrap_err(),
            "rust-combined-fixed-material-required"
        );
    }

    #[test]
    fn rust_normal_component_recomputes_original_graph_and_rejects_envelope_or_main_changes() {
        let adapted = adapt_original_public_wit(ORIGINAL).unwrap();
        assert_eq!(adapted.len(), ORIGINAL.len());
        let changes: Vec<_> = ORIGINAL
            .iter()
            .zip(&adapted)
            .filter(|(a, b)| a != b)
            .collect();
        assert_eq!(changes, vec![(&0x40, &0x43)]);
        assert_eq!(
            adapt_original_public_wit(&adapted).unwrap_err(),
            "rust-component-authentic-original-wit-required"
        );
        let proof = verify_rust_component_routing(ORIGINAL, COMPONENT).unwrap();
        assert_eq!(
            proof.catalogue_origin_head,
            if cfg!(feature = "rust-thread-diagnostic-legacy") {
                "f401e388a7542b8f9cd9bbd987dbcc65814262d6"
            } else if cfg!(rust_worker_u64_catalogue) {
                "5cf3259d8dd6d8c8043335c55c45510d86a89125"
            } else {
                "72707ee61ce4784f7c866f2835f474554df8d922"
            }
        );
        assert!(proof.actual_component_graph_authenticated);
        assert!(!proof.canonical_creation_enabled && !proof.standard_runtime_qualified);
        let mut changed = COMPONENT.to_vec();
        let tail = changed.len() - 1;
        changed[tail] ^= 1;
        assert_eq!(
            verify_rust_component_routing(ORIGINAL, &changed).unwrap_err(),
            "rust-component-original-normal-envelope-mismatch"
        );
        let main = main_from_envelope(COMPONENT).unwrap();
        let start = main.as_ptr() as usize - COMPONENT.as_ptr() as usize;
        let mut changed = COMPONENT.to_vec();
        changed[start + 8] ^= 1;
        assert!(verify_rust_component_routing(ORIGINAL, &changed).is_err());
    }

    #[test]
    fn rust_normal_preimage_never_authorizes_forged_or_duplicate_original_material() {
        let wrapped = attach_rust_original_core(ORIGINAL, COMPONENT).unwrap();
        assert_eq!(
            verify_embedded_rust_original_core(&wrapped)
                .unwrap()
                .component_digest,
            <[u8; 32]>::from(Sha256::digest(&wrapped))
        );
        let mut changed = wrapped.clone();
        *changed.last_mut().unwrap() ^= 1;
        assert!(verify_embedded_rust_original_core(&changed).is_err());
        let mut duplicate = wrapped.clone();
        duplicate.extend_from_slice(&wrapped[COMPONENT.len()..]);
        assert_eq!(
            verify_embedded_rust_original_core(&duplicate).unwrap_err(),
            "rust-component-single-final-preimage-required"
        );
        assert_eq!(
            verify_embedded_rust_original_core(COMPONENT).unwrap_err(),
            "rust-component-original-preimage-required"
        );
    }
}
