//! Exact web-package associations. Checked layout is historical metadata, never
//! a publisher proof, tenant admission, renderer permit or permission to serve.

mod admission;
mod build_outputs;
pub(crate) mod codec;
mod eligibility;
mod lifecycle;
mod model;
mod read;
#[cfg(test)]
mod tests;
#[cfg(test)]
pub(crate) use tests::browser_test_upload;
#[cfg(all(test, target_os = "linux"))]
pub(crate) use tests::renderer_test_upload;
mod validate;

pub use admission::{VerifiedWebAdmission, WebAdmissionBinding, WebAdmissionGrant};
pub use build_outputs::{web_build_outputs, WebBuildOutputs};
pub use eligibility::WebUseEligibility;
pub(crate) use eligibility::{WebEpoch, WebGeneration};
pub use lifecycle::{
    WebLifecycleRecord, WebMutationResult, WebOperationReceipt, WebPublicationStatus,
};
pub use model::{
    CheckedWebLayout, StaticDirectoryIndexMode, StaticFallbackMode, StaticWebErrorDocument,
    StaticWebErrorDocumentProfile, StaticWebFallback, StaticWebRouting, StaticWebRoutingProfile,
    WebApplicationManifest, WebAsset, WebBackendProfile, WebRenderMode, WebRenderer,
    WebRendererProfile, WebRoute,
};
pub use read::{WebBlobRead, WebReadLimits, WebReadSnapshot, WebSelection};
pub(crate) use read::{WebReadBudget, WebReadPermit};
pub use validate::{asset_tree_digest, inspect_web_layout, renderer_profile_digest};

use latent_core::{PlatformError, PlatformErrorCode};

pub const WEB_MANIFEST_PATH: &str = "metadata/web-application.json";
pub const WEB_RELEASE_PROFILE: &str = "lsf.web-release.v1";
pub const STATIC_SITE_PROFILE: &str = "static-site-v1";
pub const WEB_CONTRACT: &str = "latent:web/application@0.1.0";
pub const WEB_WORLD: &str = "latent:web/application-service@0.1.0";
pub const WEB_HTTP_WORLD: &str = "latent:web-http/application-service@0.1.0";
pub const WEB_HTTP_CONTRACT: &str = "latent:http/client@0.2.0";
pub const IMMUTABLE_ASSET_PREFIX: &str = "/_lsf/assets/";
pub const MAX_WEB_MANIFEST_BYTES: usize = 256 * 1024;
/// Four of the package's 256 layers remain available for capture metadata,
/// embedded SBOM and its input receipt.
pub const MAX_WEB_ASSETS: usize = 252;
/// Deserialization may round vector allocation up to the next power of two.
/// Logical admission is independently bounded by MAX_WEB_ASSETS.
pub const MAX_WEB_ASSET_CAPACITY: usize = 256;
pub const MAX_WEB_ROUTES: usize = 128;
pub const MAX_WEB_STYLE_HASHES: usize = 64;
pub const MAX_WEB_ASSET_BYTES: u64 = 8 * 1024 * 1024;
pub const MAX_WEB_ASSET_TREE_BYTES: u64 = 16 * 1024 * 1024;
pub const MAX_WEB_RENDERER_BYTES: u64 = 32 * 1024 * 1024;
pub const WEB_RENDERER_PROFILE_DIGEST_MISMATCH: &str = "web-renderer-profile-digest-mismatch";

fn invalid(reason: &'static str) -> PlatformError {
    failure(PlatformErrorCode::InvalidArgument, reason)
}

fn exhausted() -> PlatformError {
    failure(PlatformErrorCode::ResourceExhausted, "web-profile-limit")
}

pub(crate) fn incompatible() -> PlatformError {
    failure(
        PlatformErrorCode::IncompatibleContract,
        "web-profile-incompatible",
    )
}

fn renderer_profile_digest_mismatch() -> PlatformError {
    failure(
        PlatformErrorCode::IncompatibleContract,
        WEB_RENDERER_PROFILE_DIGEST_MISMATCH,
    )
}

fn failure(code: PlatformErrorCode, reason: &'static str) -> PlatformError {
    PlatformError {
        code,
        message: reason.into(),
        retryable: false,
        details: Vec::new(),
    }
}
