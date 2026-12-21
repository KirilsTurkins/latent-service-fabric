use super::{
    BuildObservation, BuildRecipe, ProvenanceLimits, C_GUEST_BUILD_TYPE, DOTNET_CAPSULE_BUILD_TYPE,
    GO_CAPSULE_BUILD_TYPE, JAVA_CAPSULE_BUILD_TYPE, PROVENANCE_BUILD_TYPE, RUST_CAPSULE_BUILD_TYPE,
    RUST_GUEST_BUILD_TYPE, RUST_WASI_SOCKET_BUILD_TYPE, RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE,
    RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE, RUST_WASI_SOCKET_V2_BUILD_TYPE,
    RUST_WASI_SOCKET_V3_BUILD_TYPE, RUST_WASI_SOCKET_V4_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE, RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE, RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE,
    RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE, TYPESCRIPT_CAPSULE_BUILD_TYPE,
};
use crate::{SignatureFailure, SignatureResult};
use std::collections::BTreeSet;

pub(crate) fn validate_digest(value: &str) -> SignatureResult<()> {
    if value.len() > 71 {
        return Err(SignatureFailure::ResourceLimit.into());
    }
    if value.len() != 71 || !value.starts_with("sha256:") || !hex(&value[7..]) {
        return Err(SignatureFailure::MalformedProvenance.into());
    }
    Ok(())
}
pub(crate) fn validate_revision(value: &str) -> SignatureResult<()> {
    if value.len() > 64 {
        return Err(SignatureFailure::ResourceLimit.into());
    }
    if !matches!(value.len(), 40 | 64) || !hex(value) {
        return Err(SignatureFailure::MalformedProvenance.into());
    }
    Ok(())
}
fn hex(value: &str) -> bool {
    value
        .bytes()
        .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Closed public source label, not a network locator: HTTPS, DNS host, ASCII
/// portable path; no credentials, port, escaping, query, fragment or local path.
pub(crate) fn validate_repository(value: &str) -> SignatureResult<()> {
    if value.len() > 512 {
        return Err(SignatureFailure::ResourceLimit.into());
    }
    let tail = value
        .strip_prefix("https://")
        .ok_or(SignatureFailure::MalformedProvenance)?;
    let (host, path) = tail
        .split_once('/')
        .ok_or(SignatureFailure::MalformedProvenance)?;
    if host.is_empty()
        || host.len() > 253
        || path.is_empty()
        || host.split('.').any(|label| {
            label.is_empty()
                || label.len() > 63
                || label.starts_with('-')
                || label.ends_with('-')
                || !label
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-')
        })
        || path.split('/').any(|part| {
            part.is_empty()
                || matches!(part, "." | "..")
                || !part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        })
    {
        return Err(SignatureFailure::MalformedProvenance.into());
    }
    Ok(())
}

pub(crate) fn validate_observation(
    value: &BuildObservation,
    limits: ProvenanceLimits,
) -> SignatureResult<()> {
    limits.validate()?;
    if value.materials.len() > limits.max_materials {
        return Err(SignatureFailure::ResourceLimit.into());
    }
    if value.format_version != 1 || !super::supported_build_type(&value.build_type) {
        return Err(SignatureFailure::UnsupportedProfile.into());
    }
    validate_repository(&value.source.repository)?;
    validate_revision(&value.source.revision)?;
    validate_digest(&value.source.snapshot_digest)?;
    validate_digest(&value.component_digest)?;
    if value.build_type != PROVENANCE_BUILD_TYPE
        && value.source.revision != value.source.snapshot_digest[7..]
    {
        return Err(SignatureFailure::IntegrityMismatch.into());
    }
    if value.source.repository_trust != "operator-asserted"
        || value.source.capture
            != if value.build_type == PROVENANCE_BUILD_TYPE {
                "git-archive-allowlist"
            } else {
                "explicit-input-files"
            }
        || value.component_size == 0
        || value.component_size > 64 * 1024 * 1024
        || value
            .finished_at
            .checked_sub(value.started_at)
            .is_none_or(|duration| duration > 3600)
        || !matches!(
            value.reproducibility.as_str(),
            "not-checked" | "two-build-byte-equality"
        )
        || value.hermetic
        || value.dependency_completeness
            != if value.build_type == PROVENANCE_BUILD_TYPE {
                "lockfile-only"
            } else {
                "declared-inputs-incomplete"
            }
    {
        return Err(SignatureFailure::MalformedProvenance.into());
    }
    validate_recipe(&value.build_type, &value.parameters)?;
    let mut names = BTreeSet::new();
    for material in &value.materials {
        if material.name.len() > 128 {
            return Err(SignatureFailure::ResourceLimit.into());
        }
        if !material
            .name
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
            || !material
                .name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
            || material.size == 0
            || material.size > 256 * 1024 * 1024
            || !names.insert(&material.name)
        {
            return Err(SignatureFailure::MalformedProvenance.into());
        }
        validate_digest(&material.digest)?;
        if material.name == "source-snapshot" && material.digest != value.source.snapshot_digest {
            return Err(SignatureFailure::IntegrityMismatch.into());
        }
    }
    for required in [
        "source-snapshot",
        "build-recipe",
        "toolchain-config",
        "wasm-tools",
    ] {
        if !names.iter().any(|name| name.as_str() == required) {
            return Err(SignatureFailure::MalformedProvenance.into());
        }
    }
    if matches!(
        value.build_type.as_str(),
        RUST_WASI_SOCKET_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE
            | RUST_WASI_SOCKET_V2_BUILD_TYPE
            | RUST_WASI_SOCKET_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE
    ) {
        validate_wasi_socket_materials(value)?;
    }
    let tool_materials: &[&str] = match value.build_type.as_str() {
        PROVENANCE_BUILD_TYPE => &["dependency-lock", "cargo", "rustc"],
        RUST_GUEST_BUILD_TYPE => &["dependency-lock", "cargo", "rustc", "wit-bindgen"],
        RUST_CAPSULE_BUILD_TYPE
        | RUST_WASI_SOCKET_BUILD_TYPE
        | RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE
        | RUST_WASI_SOCKET_V2_BUILD_TYPE
        | RUST_WASI_SOCKET_V3_BUILD_TYPE
        | RUST_WASI_SOCKET_V4_BUILD_TYPE
        | RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE
        | RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE
        | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE
        | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE
        | RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE
        | RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE
        | RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE => &[
            "dependency-lock",
            "cargo",
            "rustc",
            "wit-bindgen",
            "contracts-tool",
            "packager",
            "package-inputs",
        ],
        C_GUEST_BUILD_TYPE => &["zig", "wit-bindgen"],
        TYPESCRIPT_CAPSULE_BUILD_TYPE => &[
            "dependency-lock",
            "node",
            "compiler-inputs",
            "contracts-tool",
            "packager",
            "package-inputs",
        ],
        GO_CAPSULE_BUILD_TYPE => &[
            "go",
            "componentize-go",
            "dependency-lock",
            "contracts-tool",
            "packager",
            "package-inputs",
        ],
        DOTNET_CAPSULE_BUILD_TYPE => &[
            "dotnet",
            "wit-bindgen",
            "closed-runtime",
            "compiler-inputs",
            "dependency-lock",
            "contracts-tool",
            "packager",
            "package-inputs",
        ],
        JAVA_CAPSULE_BUILD_TYPE => &[
            "java",
            "gradle",
            "clang",
            "wit-bindgen",
            "compiler-closure",
            "dependency-lock",
            "generated-bindings",
            "contracts-tool",
            "packager",
            "package-inputs",
        ],
        _ => unreachable!("profile checked above"),
    };
    for required in tool_materials {
        if !names.iter().any(|name| name.as_str() == *required) {
            return Err(SignatureFailure::MalformedProvenance.into());
        }
    }
    Ok(())
}

/// Each socket recipe authorizes exactly one provider and the pinned composer.
fn validate_wasi_socket_materials(value: &BuildObservation) -> SignatureResult<()> {
    let (provider_digest, provider_size) = match value.build_type.as_str() {
        RUST_WASI_SOCKET_BUILD_TYPE => (
            "sha256:2d36a923c2ad92eedfb288ebaa0aae5005fe6f56aa86abf3011f9cfba7487c05",
            150_597,
        ),
        RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE => (
            "sha256:d1cdfab1947f5c76f2c35e59d4385fb717fc677312bb83853e7f2796ef6a980f",
            154_963,
        ),
        RUST_WASI_SOCKET_V2_BUILD_TYPE => (
            "sha256:44760f78b3bf61dfc9487721594ffb3dc7afb8f324b13aa1a80693ee7615ca9e",
            150_593,
        ),
        RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE => (
            "sha256:920d8753864c4aa1926dc39fde969eb4cb1f6af947ee844fbe012ac0f7106cdc",
            154_958,
        ),
        RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE => (
            "sha256:c796396259da5113fc9e11de827c541e7773cf5c940ed0c8fe26e957fa7512ae",
            167_675,
        ),
        RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE => (
            "sha256:d1cd6f04c2b6ce7ab15e3622ca8c7734f69092c33bd6127f09cae9319b1369cf",
            167_774,
        ),
        RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE => (
            "sha256:3b8e63ed24276dc3c02ece97a156b3b22523827ad7734abfa68ff811d7c7703d",
            162_512,
        ),
        RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE => (
            "sha256:90b8cd529986d549ccd86361f84991d968732a9dd6e468d364199dc27bb72a73",
            162_338,
        ),
        RUST_WASI_SOCKET_V3_BUILD_TYPE => (
            "sha256:e67e5b0731082d8383dfc2d8773bafc7515d720201bb1050f1ef303375a68fbf",
            150_601,
        ),
        RUST_WASI_SOCKET_V4_BUILD_TYPE => (
            "sha256:dff89e38376bcd08ac11f3f53c0829faf96492dfd7ccdbcde5f0930a574a2724",
            150_711,
        ),
        RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE => (
            "sha256:508c740de8e1f0d0fd748c70de0014bcfb9cc7d92e47302824ff242799a9332c",
            155_188,
        ),
        RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE => (
            "sha256:83a4dee911315b4436ae0a3eff13654538e0752fd0abd4a5fe619a9056291eab",
            155_030,
        ),
        _ => return Err(SignatureFailure::UnsupportedProfile.into()),
    };
    for (name, digest, size) in [
        ("rust-wasi-socket-provider", provider_digest, provider_size),
        (
            "rust-wasi-socket-composer",
            "sha256:250c11762916ba733c7d22b62487580f21270ec9dde4f13460ea69d300e25406",
            21_726_840,
        ),
    ] {
        let material = value
            .materials
            .iter()
            .find(|row| row.name == name)
            .ok_or(SignatureFailure::MalformedProvenance)?;
        if material.digest != digest || material.size != size {
            return Err(SignatureFailure::IntegrityMismatch.into());
        }
    }
    for required in ["rust-wasi-socket-composition", "standard-runtime-selection"] {
        if !value.materials.iter().any(|row| row.name == required) {
            return Err(SignatureFailure::MalformedProvenance.into());
        }
    }
    Ok(())
}

fn validate_recipe(build_type: &str, parameters: &BuildRecipe) -> SignatureResult<()> {
    let valid_recipe = match (build_type, parameters) {
        (PROVENANCE_BUILD_TYPE | RUST_GUEST_BUILD_TYPE, BuildRecipe::Rust(p)) => {
            let example = if build_type == PROVENANCE_BUILD_TYPE {
                p.cargo_example == "echo-capsule"
            } else {
                matches!(
                    p.cargo_example.as_str(),
                    "guest-http"
                        | "guest-streaming"
                        | "guest-blob"
                        | "guest-secrets"
                        | "guest-events"
                        | "guest-random"
                        | "guest-metrics"
                        | "guest-service"
                        | "guest-callee"
                )
            };
            example
                && p.cargo_package == "latent-toolchain-smoke"
                && p.target == "wasm32-unknown-unknown"
                && p.profile == "release"
                && p.locked
                && !p.incremental
        }
        (
            RUST_CAPSULE_BUILD_TYPE
            | RUST_WASI_SOCKET_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_BUILD_TYPE
            | RUST_WASI_SOCKET_V2_BUILD_TYPE
            | RUST_WASI_SOCKET_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_TIMERS_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_TIMERS_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_TIMERS_V4_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V2_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V3_BUILD_TYPE
            | RUST_WASI_SOCKET_WALL_ENTROPY_V4_BUILD_TYPE,
            BuildRecipe::RustCapsule(p),
        ) => {
            let target = if build_type != RUST_CAPSULE_BUILD_TYPE {
                "wasm32-wasip2"
            } else {
                "wasm32-unknown-unknown"
            };
            !p.cargo_package.is_empty()
                && p.cargo_package.len() <= 64
                && p.cargo_package.as_bytes()[0].is_ascii_lowercase()
                && p.cargo_package.split('-').all(|part| {
                    !part.is_empty()
                        && part
                            .bytes()
                            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
                })
                && p.manifest_path == "Cargo.toml"
                && p.crate_type == "cdylib"
                && p.target == target
                && p.profile == "release"
                && p.locked
                && !p.incremental
        }
        (C_GUEST_BUILD_TYPE, BuildRecipe::C(p)) => {
            p.compiler == "zig-cc"
                && matches!(
                    p.fixture.as_str(),
                    "blob"
                        | "callee"
                        | "events"
                        | "http"
                        | "metrics"
                        | "random"
                        | "secrets"
                        | "service"
                        | "streaming"
                        | "application"
                )
                && p.target == "wasm32-wasi"
                && p.optimization == "O2"
        }
        (TYPESCRIPT_CAPSULE_BUILD_TYPE, BuildRecipe::TypeScriptCapsule(p)) => {
            p.compiler == "componentize-js"
                && p.bindings == "jco"
                && p.language == "typescript"
                && p.target == "wasm32-component"
                && p.runtime == "spidermonkey"
                && !p.ambient_wasi
        }
        (DOTNET_CAPSULE_BUILD_TYPE, BuildRecipe::DotnetCapsule(p)) => {
            p.compiler == "native-aot-llvm"
                && p.bindings == "wit-bindgen-csharp"
                && p.language == "csharp"
                && p.target == "wasi-wasm"
                && p.runtime == "native-aot"
                && p.locked
                && !p.ambient_wasi
        }
        (GO_CAPSULE_BUILD_TYPE, BuildRecipe::GoCapsule(p)) => {
            !p.go_package.is_empty()
                && p.go_package.len() <= 64
                && p.go_package.as_bytes()[0].is_ascii_lowercase()
                && p.go_package.split('-').all(|part| {
                    !part.is_empty()
                        && part
                            .bytes()
                            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
                })
                && p.compiler == "componentize-go"
                && p.target == "wasm32-wasip1"
                && matches!(
                    p.runtime.as_str(),
                    "go-component-async-v1"
                        | "go-component-activation-v1"
                        | "go-component-activation-v2"
                        | "go-component-activation-v3"
                        | "go-component-activation-v4"
                        | "go-component-activation-v5"
                        | "go-component-activation-v6"
                        | "go-component-activation-v7"
                )
                && p.locked
                && !p.ambient_wasi
        }
        (JAVA_CAPSULE_BUILD_TYPE, BuildRecipe::JavaCapsule(p)) => {
            p.compiler == "teavm-c"
                && p.entry_point == "dev.latent.app.Capsule"
                && p.target == "wasm32-wasip1"
                && p.bindings == "lsf-java-wit-v1"
                && p.optimization == "O2"
                && p.java_heap_bytes == 4_194_304
        }
        _ => false,
    };
    if !valid_recipe {
        return Err(SignatureFailure::PredicateDisallowed.into());
    }
    Ok(())
}
