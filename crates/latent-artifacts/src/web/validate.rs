use super::{
    exhausted, incompatible, invalid, CheckedWebLayout, StaticFallbackMode, WebApplicationManifest,
    WebAsset, WebRenderMode, MAX_WEB_ASSETS, MAX_WEB_ASSET_BYTES, MAX_WEB_ASSET_CAPACITY,
    MAX_WEB_ASSET_TREE_BYTES, MAX_WEB_MANIFEST_BYTES, MAX_WEB_RENDERER_BYTES, MAX_WEB_ROUTES,
    WEB_MANIFEST_PATH, WEB_RELEASE_PROFILE,
};
use crate::package::{
    artifact_blob_digest, validate_package_json, validate_package_path, verify_layer_bytes,
    LayerRole, PackageKind, PackageLayout, PackageLimits,
};
use latent_core::{ArtifactBlobDigest, PlatformError};
use sha2::{Digest, Sha256};
use std::collections::BTreeSet;

/// Domain-separated, ordered asset table identity. Empty trees, ambiguous paths,
/// duplicate layer aliases, unsupported media types and excessive capacity fail.
pub fn asset_tree_digest(assets: &Vec<WebAsset>) -> Result<ArtifactBlobDigest, PlatformError> {
    if assets.is_empty() {
        return Err(exhausted());
    }
    bound("web-asset-count", assets.len(), MAX_WEB_ASSETS)?;
    bound(
        "web-asset-capacity",
        assets.capacity(),
        MAX_WEB_ASSET_CAPACITY,
    )?;
    let mut hash = Sha256::new();
    part(&mut hash, b"lsf-web-public-assets-v1");
    let mut paths = BTreeSet::new();
    let mut previous: Option<&str> = None;
    let mut total = 0u64;
    for asset in assets {
        path(&asset.path)?;
        validate_package_path(&asset.layer, PackageLimits::default())?;
        if !asset.layer.starts_with("public/")
            || asset.layer.capacity() > 240
            || asset.digest.capacity() > 71
            || asset.media_type.capacity() > 64
            || previous.is_some_and(|value| value >= asset.path.as_str())
            || !paths.insert(&asset.layer)
        {
            return Err(invalid("web-public-asset-path"));
        }
        asset
            .digest
            .parse::<ArtifactBlobDigest>()
            .map_err(|_| invalid("web-asset-digest"))?;
        if media_type(&asset.path) != Some(asset.media_type.as_str())
            || media_type(&asset.layer) != Some(asset.media_type.as_str())
        {
            return Err(invalid("web-asset-media-type"));
        }
        total = total.checked_add(asset.size).ok_or_else(exhausted)?;
        bound("web-asset-bytes", asset.size, MAX_WEB_ASSET_BYTES)?;
        bound("web-asset-tree-bytes", total, MAX_WEB_ASSET_TREE_BYTES)?;
        for value in [&asset.path, &asset.layer, &asset.digest, &asset.media_type] {
            part(&mut hash, value.as_bytes());
        }
        part(&mut hash, &asset.size.to_le_bytes());
        previous = Some(&asset.path);
    }
    Ok(finish(hash))
}

pub use latent_manifest::renderer_profile_digest;

/// Checks the exact manifest blob and every declared descriptor association.
/// Callers must separately verify all layer bytes, renderer semantics and trust.
pub fn inspect_web_layout(
    package: &PackageLayout,
    bytes: &[u8],
) -> Result<CheckedWebLayout, PlatformError> {
    bound("web-manifest-bytes", bytes.len(), MAX_WEB_MANIFEST_BYTES)?;
    let limits = PackageLimits {
        max_document_bytes: MAX_WEB_MANIFEST_BYTES,
        max_layers: MAX_WEB_ASSET_CAPACITY.max(MAX_WEB_ROUTES),
        max_depth: 8,
        max_string_bytes: 512,
        ..PackageLimits::default()
    };
    validate_package_json(bytes, limits)?;
    let manifest: WebApplicationManifest =
        serde_json::from_slice(bytes).map_err(|_| invalid("web-manifest-schema"))?;
    if manifest.format_version != 1 || manifest.profile != WEB_RELEASE_PROFILE {
        return Err(incompatible());
    }
    style_hashes(&manifest)?;
    let config = package.config();
    if !matches!(
        config.kind,
        PackageKind::BrowserAssets | PackageKind::SsrPackage
    ) || config.component_digest.is_some()
    {
        return Err(incompatible());
    }
    let metadata = config
        .layers
        .iter()
        .find(|layer| layer.path == WEB_MANIFEST_PATH)
        .ok_or_else(|| invalid("web-manifest-missing"))?;
    if metadata.role != LayerRole::Asset || metadata.media_type != "application/json" {
        return Err(invalid("web-manifest-layer"));
    }
    verify_layer_bytes(metadata, bytes, limits)?;
    let assets_digest = asset_tree_digest(&manifest.assets)?;
    if manifest.assets_digest != assets_digest.as_str() {
        return Err(invalid("web-asset-tree-mismatch"));
    }
    for asset in &manifest.assets {
        let layer = config
            .layers
            .iter()
            .find(|layer| layer.path == asset.layer)
            .ok_or_else(|| invalid("web-asset-layer-missing"))?;
        if layer.role != LayerRole::Asset
            || layer.digest.as_str() != asset.digest
            || layer.size != asset.size
            || layer.media_type != asset.media_type
        {
            return Err(invalid("web-asset-layer-mismatch"));
        }
    }
    match (&manifest.renderer, config.kind) {
        (None, PackageKind::BrowserAssets) => {
            if !manifest
                .assets
                .iter()
                .any(|asset| asset.layer == config.entrypoint)
            {
                return Err(invalid("web-entrypoint-not-public"));
            }
            static_routing(&manifest)?;
        }
        (Some(renderer), PackageKind::SsrPackage) => {
            if manifest.static_routing.is_some() {
                return Err(incompatible());
            }
            if !renderer.backend_profile.is_none()
                && renderer.profile != super::WebRendererProfile::AngularSsrComponentV1
            {
                return Err(incompatible());
            }
            let layer = config
                .layers
                .iter()
                .find(|layer| layer.path == renderer.layer)
                .ok_or_else(|| invalid("web-renderer-missing"))?;
            if renderer.layer != config.entrypoint
                || layer.role != LayerRole::Renderer
                || layer.media_type != "application/wasm"
                || layer.digest.as_str() != renderer.digest
                || layer.size != renderer.size
                || renderer.assets_digest != assets_digest.as_str()
            {
                return Err(incompatible());
            }
            if renderer.size == 0 || renderer.size > MAX_WEB_RENDERER_BYTES {
                return Err(exhausted());
            }
            if renderer.profile_digest != renderer_profile_digest(renderer.profile).as_str() {
                return Err(super::renderer_profile_digest_mismatch());
            }
        }
        _ => return Err(incompatible()),
    }
    routes(&manifest)?;
    Ok(CheckedWebLayout {
        package: package.digest().clone(),
        name: config.name.clone(),
        version: config.version.clone(),
        manifest_digest: artifact_blob_digest(bytes),
        assets_digest,
        manifest,
    })
}

fn style_hashes(manifest: &WebApplicationManifest) -> Result<(), PlatformError> {
    if manifest.style_hashes.capacity() > super::MAX_WEB_STYLE_HASHES {
        return Err(exhausted());
    }
    if !manifest.style_hashes.is_empty()
        && (manifest.static_routing.is_none() || manifest.renderer.is_some())
    {
        return Err(invalid("web-style-hashes-require-static-publication"));
    }
    let mut previous: Option<&str> = None;
    for hash in &manifest.style_hashes {
        if hash.capacity() > 71 || previous.is_some_and(|value| value >= hash.as_str()) {
            return Err(invalid("web-style-hash-order-or-bound"));
        }
        hash.parse::<ArtifactBlobDigest>()
            .map_err(|_| invalid("web-style-hash-identity"))?;
        previous = Some(hash);
    }
    Ok(())
}

fn bound<T: Copy + Ord + std::fmt::Display>(
    name: &'static str,
    actual: T,
    maximum: T,
) -> Result<(), PlatformError> {
    if actual > maximum {
        let mut error = exhausted();
        error.message = format!("{name}: actual={actual} maximum={maximum}");
        return Err(error);
    }
    Ok(())
}

fn routes(manifest: &WebApplicationManifest) -> Result<(), PlatformError> {
    if manifest.routes.capacity() > MAX_WEB_ROUTES
        || (manifest.routes.is_empty() && manifest.static_routing.is_none())
    {
        return Err(exhausted());
    }
    let mut previous: Option<&str> = None;
    for route in &manifest.routes {
        path(&route.path)?;
        if previous.is_some_and(|value| value >= route.path.as_str()) {
            return Err(invalid("web-route-path"));
        }
        previous = Some(&route.path);
        match (route.mode, &route.asset) {
            (WebRenderMode::Server, None) if manifest.renderer.is_some() => (),
            (WebRenderMode::Client | WebRenderMode::Prerender, Some(path)) => {
                let asset = manifest
                    .assets
                    .iter()
                    .find(|asset| &asset.path == path)
                    .ok_or_else(|| invalid("web-route-asset-missing"))?;
                if asset.media_type != "text/html" {
                    return Err(invalid("web-route-document-type"));
                }
            }
            _ => return Err(invalid("web-route-mode")),
        }
    }
    Ok(())
}

fn static_routing(manifest: &WebApplicationManifest) -> Result<(), PlatformError> {
    let Some(routing) = &manifest.static_routing else {
        return Ok(());
    };
    document(manifest, &routing.entry_document)?;
    document(manifest, &routing.directory_index_document)?;
    match (routing.fallback.mode, routing.fallback.document.as_ref()) {
        (StaticFallbackMode::None, None) => {}
        (StaticFallbackMode::Spa, Some(document_path)) => {
            document(manifest, document_path)?;
        }
        _ => return Err(invalid("web-static-fallback")),
    }
    if let Some(error) = &routing.error_document {
        error_document_path(&error.document)?;
        document(manifest, &error.document)?;
    }
    Ok(())
}

fn error_document_path(value: &str) -> Result<(), PlatformError> {
    for (index, part) in value.trim_start_matches('/').split('/').enumerate() {
        let part = part.to_ascii_lowercase();
        if part.starts_with('.')
            || (index == 0 && part == "_lsf")
            || matches!(
                part.as_str(),
                "server" | "ssr" | "private" | "secrets" | "credentials" | "node_modules"
            )
            || part.starts_with("server.")
            || part.starts_with("server-")
            || part.starts_with("credentials.")
            || part.starts_with("secret.")
            || part.contains(".server.")
        {
            return Err(invalid("web-static-error-document-path"));
        }
    }
    Ok(())
}

fn document(
    manifest: &WebApplicationManifest,
    document_path: &String,
) -> Result<(), PlatformError> {
    path(document_path)?;
    let asset = manifest
        .assets
        .iter()
        .find(|asset| &asset.path == document_path)
        .ok_or_else(|| invalid("web-static-document-missing"))?;
    if asset.media_type != "text/html" {
        return Err(invalid("web-static-document-type"));
    }
    Ok(())
}

fn path(path: &String) -> Result<(), PlatformError> {
    if path.capacity() > 240
        || !path.starts_with('/')
        || path.starts_with(super::IMMUTABLE_ASSET_PREFIX)
    {
        return Err(invalid("web-canonical-path"));
    }
    if path != "/" {
        validate_package_path(&path[1..], PackageLimits::default())?;
    }
    Ok(())
}

fn media_type(path: &str) -> Option<&'static str> {
    match path.rsplit('.').next()? {
        "html" => Some("text/html"),
        "js" | "mjs" => Some("text/javascript"),
        "css" => Some("text/css"),
        "json" => Some("application/json"),
        "xml" => Some("application/xml"),
        "txt" => Some("text/plain"),
        "svg" => Some("image/svg+xml"),
        "png" => Some("image/png"),
        "jpg" | "jpeg" => Some("image/jpeg"),
        "webp" => Some("image/webp"),
        "ico" => Some("image/x-icon"),
        "woff2" => Some("font/woff2"),
        _ => None,
    }
}

fn part(hash: &mut Sha256, value: &[u8]) {
    hash.update((value.len() as u64).to_le_bytes());
    hash.update(value);
}

fn finish(hash: Sha256) -> ArtifactBlobDigest {
    format!(
        "sha256:{:x}",
        latent_core::digest::HexDigest(hash.finalize())
    )
    .parse()
    .expect("SHA-256")
}
