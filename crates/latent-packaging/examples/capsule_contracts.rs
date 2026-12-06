//! Bounded, language-neutral WIT metadata driver for standalone capsule builds.
use std::collections::BTreeMap;
use std::io::{Read, Write};
use std::path::Path;

use latent_artifacts::package::{encode_wit_lock, PackageLimits};
use latent_packaging::{derive_capsule_contracts, SemanticLimits};
use serde::Deserialize;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    world: String,
    sources: Vec<Source>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Source {
    path: String,
    content: String,
}

#[derive(Debug)]
struct UnsupportedRustComponent(&'static str);

impl std::fmt::Display for UnsupportedRustComponent {
    fn fmt(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        out.write_str(self.0)
    }
}

impl std::error::Error for UnsupportedRustComponent {}

fn main() {
    if let Err(error) = run() {
        eprintln!("capsule contract generation failed: {error}");
        std::process::exit(if error.is::<UnsupportedRustComponent>() {
            3
        } else {
            1
        });
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if let Some(mode) = args.first().and_then(|value| value.to_str()) {
        match (mode, args.as_slice()) {
            ("--rust-thread-inspect-timer-original-v1", [_, original, output]) => {
                let raw = bounded_read(
                    Path::new(original),
                    latent_component_threading::rust_component::MAX_ORIGINAL_BYTES,
                    "Rust original exceeds the source byte bound",
                )?;
                let receipt =
                    latent_component_threading::rust_objects::inspect_timer_original(&raw)
                        .map_err(UnsupportedRustComponent)?;
                return write_new(Path::new(output), receipt.as_bytes());
            }
            ("--rust-thread-derive-v1" | "--rust-thread-http-derive-v1", [_, original, output]) => {
                return rust_derive(
                    Path::new(original),
                    Path::new(output),
                    mode == "--rust-thread-http-derive-v1",
                );
            }
            ("--rust-thread-http-bind-v1", [_, original, component, delta, output]) => {
                return rust_http_bind(
                    Path::new(original),
                    Path::new(component),
                    Path::new(delta),
                    Path::new(output),
                );
            }
            ("--rust-thread-bind-v1", [_, original, component, output]) => {
                return rust_bind(Path::new(original), Path::new(component), Path::new(output));
            }
            _ => {}
        }
    }
    if args
        .first()
        .is_some_and(|value| value == "--c-thread-derive-v1")
    {
        let [_, input, public, output] = args.as_slice() else {
            return Err(
                "C derivation requires original core, public export and new directory".into(),
            );
        };
        return c_derive(
            Path::new(input),
            public.to_str().ok_or("C export must be UTF-8")?,
            Path::new(output),
        );
    }
    if args.first().is_some_and(|value| {
        value == "--c-thread-bind-v1" || value == "--c-thread-bind-large-library-v1"
    }) {
        let [_, input, component, public, output] = args.as_slice() else {
            return Err(
                "C proof binding requires original core, component, public export and new file"
                    .into(),
            );
        };
        return c_bind(
            if args[0] == "--c-thread-bind-large-library-v1" {
                latent_component_threading::c_preimage::LARGE_LIBRARY_LIMITS
            } else {
                latent_component_threading::c_preimage::STANDARD_LIMITS
            },
            Path::new(input),
            Path::new(component),
            public.to_str().ok_or("C export must be UTF-8")?,
            Path::new(output),
        );
    }
    let [input, output] = args.as_slice() else {
        return Err("usage: capsule_contracts <wit-inputs.json> <new-output-directory>".into());
    };
    let mut bytes = Vec::new();
    std::fs::File::open(input)?
        .take(8 * 1024 * 1024 + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() > 8 * 1024 * 1024 {
        return Err("WIT input envelope exceeds byte limit".into());
    }
    let input: Input = serde_json::from_slice(&bytes)?;
    let limits = SemanticLimits::default();
    if input.sources.len() > limits.max_wit_packages {
        return Err("WIT source count exceeds limit".into());
    }
    let mut files = BTreeMap::new();
    for source in &input.sources {
        if files
            .insert(source.path.clone(), source.content.as_bytes())
            .is_some()
        {
            return Err("duplicate WIT source path".into());
        }
    }
    let derived =
        derive_capsule_contracts(&input.world, &files, limits).map_err(|error| error.message)?;
    let lock = encode_wit_lock(derived.wit_lock(), PackageLimits::default())
        .map_err(|error| error.message)?;
    let surface = serde_json::to_vec_pretty(&serde_json::json!({
        "world": derived.wit_lock().world,
        "imports": derived.imports(), "exports": derived.exports(),
    }))?;
    std::fs::create_dir(output)?;
    for (name, contents) in [
        ("contracts.json", derived.contracts()),
        ("wit-lock.json", lock.as_slice()),
        ("surface.json", surface.as_slice()),
    ] {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(Path::new(output).join(name))?;
        file.write_all(contents)?;
    }
    Ok(())
}

fn bounded_read(
    path: &Path,
    limit: usize,
    message: &'static str,
) -> Result<Vec<u8>, Box<dyn std::error::Error>> {
    let mut bytes = Vec::new();
    std::fs::File::open(path)?
        .take((limit + 1) as u64)
        .read_to_end(&mut bytes)?;
    if bytes.len() > limit {
        return Err(message.into());
    }
    Ok(bytes)
}

fn c_read(path: &Path) -> Result<Vec<u8>, Box<dyn std::error::Error>> {
    bounded_read(
        path,
        latent_component_threading::MAX_BYTES,
        "C component exceeds the existing transform byte bound",
    )
}

fn write_new(path: &Path, bytes: &[u8]) -> Result<(), Box<dyn std::error::Error>> {
    std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)?
        .write_all(bytes)?;
    Ok(())
}

fn c_derive(input: &Path, public: &str, output: &Path) -> Result<(), Box<dyn std::error::Error>> {
    use sha2::{Digest, Sha256};
    let original = c_read(input)?;
    // Enforce the final transport envelope before any transform allocation.
    latent_component_threading::c_preimage::check_original_envelope(&original, public)?;
    let (derived, proof) = latent_component_threading::c_abi::transform_c_canonical_abi(
        &original,
        Sha256::digest(&original).into(),
        public,
    )?;
    let receipt = serde_json::to_vec_pretty(&serde_json::json!({
        "formatVersion": 1, "profile": "c-context144-sync-cooperative-v1",
        "originalCoreDigest": format!("sha256:{:x}", latent_core::digest::HexDigest(&Sha256::digest(&original))),
        "derivedCoreDigest": format!("sha256:{:x}", latent_core::digest::HexDigest(&Sha256::digest(&derived))),
        "publicExport": public, "rootRecordBytes": proof.root.root_record_bytes,
        "canonicalComponentAuthenticated": false, "standardRuntimeQualified": false,
    }))?;
    std::fs::create_dir(output)?;
    write_new(&output.join("derived.wasm"), &derived)?;
    write_new(&output.join("derivation.json"), &receipt)
}

fn c_bind(
    limits: latent_component_threading::c_preimage::CVerificationLimits,
    input: &Path,
    component: &Path,
    public: &str,
    output: &Path,
) -> Result<(), Box<dyn std::error::Error>> {
    let original = c_read(input)?;
    let component = c_read(component)?;
    let bound = latent_component_threading::c_preimage::attach_c_original_core_with_limits(
        &original, &component, public, limits,
    )?;
    write_new(output, &bound)
}

fn rust_derive(input: &Path, output: &Path, http: bool) -> Result<(), Box<dyn std::error::Error>> {
    use latent_component_threading::rust_component::{derive_rust_public_core, MAX_ORIGINAL_BYTES};
    let original = bounded_read(
        input,
        MAX_ORIGINAL_BYTES,
        "Rust original exceeds the transform byte bound",
    )?;
    let proof = if http {
        latent_component_threading::rust_component::derive_worker_http_core(&original)
    } else {
        derive_rust_public_core(&original)
    };
    let (derived, _) = proof.map_err(UnsupportedRustComponent)?;
    write_new(output, &derived)
}

fn rust_bind(
    input: &Path,
    component: &Path,
    output: &Path,
) -> Result<(), Box<dyn std::error::Error>> {
    use latent_component_threading::rust_component::{
        attach_rust_original_core, MAX_COMPONENT_BYTES, MAX_ORIGINAL_BYTES,
    };
    let original = bounded_read(
        input,
        MAX_ORIGINAL_BYTES,
        "Rust original exceeds the transform byte bound",
    )?;
    let normal = bounded_read(
        component,
        MAX_COMPONENT_BYTES,
        "Rust component exceeds the transform byte bound",
    )?;
    let wrapped =
        attach_rust_original_core(&original, &normal).map_err(UnsupportedRustComponent)?;
    write_new(output, &wrapped)
}

fn rust_http_bind(
    input: &Path,
    component: &Path,
    delta: &Path,
    output: &Path,
) -> Result<(), Box<dyn std::error::Error>> {
    use latent_component_threading::rust_component::{
        worker_http, MAX_COMPONENT_BYTES, MAX_ORIGINAL_BYTES,
    };
    let raw = bounded_read(
        input,
        MAX_ORIGINAL_BYTES,
        "Rust original exceeds the transform byte bound",
    )?;
    let graph = bounded_read(
        component,
        MAX_COMPONENT_BYTES,
        "Rust component exceeds the transform byte bound",
    )?;
    let encoded = bounded_read(
        delta,
        MAX_ORIGINAL_BYTES,
        "Rust delta exceeds the transform byte bound",
    )?;
    let wrapped = worker_http::attach(&raw, &graph, &encoded).map_err(UnsupportedRustComponent)?;
    write_new(output, &wrapped)
}
