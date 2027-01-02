//! Source and complete component routing for the current owned-worker WASI HTTP profile.
#[cfg(not(rust_worker_u64_catalogue))]
use super::RustComponentRoutingReceipt;

#[cfg(rust_worker_u64_catalogue)]
mod current {
    use super::super::{
        MAX_COMPONENT_BYTES, MAX_ORIGINAL_BYTES, RustComponentRoutingReceipt,
        compare_combined_encoded_main, header, require_combined_wit, section,
    };
    use crate::rust_original_delta;
    use sha2::{Digest, Sha256};
    use wasmparser::{BinaryReader, Validator, WasmFeatures};

    // Hash the host-owned section framing, adapter modules and complete routing.
    // The single selected child's section is represented by its type and zero
    // length. Its actual extent is read and checked at that precise offset.
    struct Shell {
        offset: usize,
        kind: u8,
        bytes: usize,
        digest: [u8; 32],
    }

    // The current locked adapter contributes 338704 bytes. The forwarding
    // root and the application import order changed together.
    const OUTER: Shell = Shell {
        offset: 340588,
        kind: 4,
        bytes: 362971,
        digest: [
            0x01, 0xa2, 0xe1, 0xfb, 0x44, 0x87, 0x26, 0x70, 0x96, 0x1e, 0x78, 0x6c, 0x15, 0xdc,
            0x70, 0xea, 0xbe, 0x70, 0x41, 0x57, 0xdb, 0x97, 0x0b, 0xe8, 0x5a, 0x38, 0x6f, 0x0b,
            0x21, 0x75, 0x13, 0x3e,
        ],
    };

    const CURRENT_APPLICATION: Shell = Shell {
        digest: [
            0x3f, 0xa2, 0x29, 0xb1, 0xb4, 0x4d, 0xfa, 0x45, 0x88, 0xee, 0x17, 0x45, 0x9c, 0xe6,
            0xd7, 0x71, 0x63, 0x76, 0x3b, 0x18, 0xfd, 0x3f, 0x19, 0x2f, 0xd1, 0xb4, 0xd4, 0xe7,
            0x82, 0xb9, 0x8a, 0xb0,
        ],
        ..APPLICATION
    };

    // Preserve the complete envelopes that earlier SDKs produced.
    const PREVIOUS_BETA_2_OUTER: Shell = Shell {
        offset: 340595,
        kind: 4,
        bytes: 362981,
        digest: [
            0xfd, 0x91, 0x41, 0x49, 0x48, 0x08, 0xd8, 0x9f, 0x80, 0xd6, 0xa0, 0x75, 0x1a, 0x9f,
            0xe4, 0xb5, 0xcf, 0xee, 0x44, 0x39, 0x28, 0xd1, 0x7a, 0x43, 0xdb, 0xdd, 0xa8, 0x28,
            0xcb, 0xa4, 0xfe, 0x1a,
        ],
    };
    const BINDGEN_064_PREVIEW: Shell = Shell {
        offset: 340588,
        kind: 4,
        bytes: 362974,
        digest: [
            0xe3, 0x4a, 0x02, 0xad, 0xc2, 0x91, 0xd2, 0xda, 0x14, 0x44, 0x68, 0x1b, 0xaf, 0x12,
            0x38, 0xde, 0x25, 0x8d, 0x9c, 0x14, 0x50, 0x18, 0x25, 0x73, 0xe1, 0x34, 0xed, 0xfe,
            0xc9, 0xe8, 0xf5, 0xdf,
        ],
    };
    const BETA_1_OUTER: Shell = Shell {
        offset: 339080,
        kind: 4,
        bytes: 361466,
        digest: [
            0x88, 0x62, 0xd1, 0xcb, 0xcb, 0x06, 0x62, 0xf9, 0x7b, 0x97, 0x3a, 0x9a, 0xd3, 0xec,
            0x3b, 0x28, 0x89, 0x0e, 0x36, 0x52, 0x31, 0xe0, 0x7c, 0x43, 0x2e, 0xa8, 0x57, 0x3f,
            0xe9, 0xb3, 0xd2, 0x56,
        ],
    };
    const BETA_0_OUTER: Shell = Shell {
        offset: 339039,
        kind: 4,
        bytes: 361425,
        digest: [
            0x0e, 0x08, 0x17, 0xf6, 0x33, 0x07, 0xa2, 0x04, 0x62, 0xab, 0x1c, 0x80, 0x41, 0x88,
            0xb5, 0xad, 0x02, 0xfc, 0x23, 0x43, 0x92, 0x67, 0x3d, 0x85, 0xb1, 0x92, 0x29, 0x10,
            0xcf, 0xf9, 0x34, 0x25,
        ],
    };
    // Retain the framing of packages signed with the preceding SDK.
    const PRE_BETA_OUTER: Shell = Shell {
        offset: 339070,
        kind: 4,
        bytes: 361456,
        digest: [
            0x42, 0x81, 0xde, 0xe6, 0xe3, 0x06, 0xbe, 0xa9, 0xe2, 0x9d, 0x61, 0x7b, 0xf1, 0xc5,
            0x5e, 0xb6, 0xab, 0x17, 0x64, 0xcf, 0xcb, 0x6c, 0xab, 0x3b, 0xae, 0x1b, 0xed, 0x42,
            0xc9, 0xd8, 0x2a, 0xe1,
        ],
    };
    // Packages built with the larger pre-update adapter remain readable.
    const LARGER_OUTER: Shell = Shell {
        offset: 339228,
        kind: 4,
        bytes: 361614,
        digest: [
            0xf0, 0x89, 0x8b, 0x0a, 0xaa, 0x44, 0x49, 0x4f, 0x9f, 0x36, 0xcc, 0x7f, 0xa5, 0xcb,
            0x8c, 0x0f, 0xf1, 0x60, 0xc9, 0xa3, 0x19, 0xe9, 0x47, 0x16, 0x6d, 0xc1, 0xcd, 0x29,
            0x0b, 0xb2, 0x25, 0x6d,
        ],
    };
    // Preserve packages built with the previous remapped Cargo adapter.
    const PREVIOUS_OUTER: Shell = Shell {
        offset: 339216,
        kind: 4,
        bytes: 361602,
        digest: [
            0x90, 0x93, 0xc9, 0x64, 0x54, 0x03, 0x68, 0x23, 0xa5, 0x54, 0x8e, 0xae, 0x51, 0xa1,
            0x06, 0x29, 0x27, 0x1c, 0x1c, 0xe3, 0xa7, 0x75, 0xe1, 0x31, 0xd1, 0x2a, 0x2a, 0xaf,
            0x7e, 0xa1, 0xdf, 0x4b,
        ],
    };
    // Keep the exact pre-remapping graph for already signed packages.
    const LEGACY_OUTER: Shell = Shell {
        offset: 339424,
        kind: 4,
        bytes: 361810,
        digest: [
            0x3c, 0xd0, 0xe4, 0x11, 0x54, 0xd5, 0xfc, 0x93, 0x53, 0x26, 0x52, 0xb5, 0x00, 0xb6,
            0xa1, 0x58, 0xc0, 0xe9, 0x0b, 0x12, 0x37, 0xc1, 0x91, 0xdd, 0x45, 0x2a, 0xeb, 0x49,
            0x8b, 0x5f, 0xba, 0x0d,
        ],
    };
    const APPLICATION: Shell = Shell {
        offset: 6067,
        kind: 1,
        bytes: 26624,
        digest: [
            0xc4, 0x53, 0xc0, 0x33, 0xd9, 0x45, 0x31, 0x5f, 0x4c, 0xd1, 0x37, 0x1c, 0xe6, 0x3d,
            0xad, 0xe3, 0xfb, 0x1e, 0x9b, 0x8c, 0x06, 0x65, 0x87, 0x04, 0x55, 0x76, 0x8c, 0x13,
            0xd6, 0x21, 0xfe, 0x47,
        ],
    };

    // The guard-progress std changes the original function import order in
    // the encoded application. Keep its exact shim and routing graph.
    const GUARD_APPLICATION: Shell = Shell {
        digest: [
            0x37, 0x77, 0xca, 0xc5, 0xf2, 0xb0, 0x09, 0x59, 0x73, 0x8c, 0x55, 0xf4, 0xff, 0x54,
            0xa1, 0xe7, 0xa1, 0x0d, 0x9e, 0xbf, 0xf2, 0x2b, 0x75, 0xdb, 0x4b, 0x9e, 0xb0, 0x92,
            0x3f, 0x57, 0x09, 0x7b,
        ],
        ..APPLICATION
    };

    fn child<'a>(component: &'a [u8], shell: &Shell) -> Result<&'a [u8], &'static str> {
        if component.len() > MAX_COMPONENT_BYTES {
            return Err("rust-worker-http-component-bound");
        }
        header(component, true)?;
        let (prefix, rest) = component
            .split_at_checked(shell.offset)
            .ok_or("rust-worker-http-shell-size")?;
        let mut reader = BinaryReader::new(rest, 0);
        let selected = section(&mut reader)?;
        let suffix = &rest[selected.whole.len()..];
        let length =
            u32::try_from(selected.payload.len()).map_err(|_| "rust-worker-http-section-size")?;
        let length_bytes = (u32::BITS - length.leading_zeros()).div_ceil(7).max(1) as usize;
        if selected.kind != shell.kind
            || selected.whole.len() != 1 + length_bytes + selected.payload.len()
            || prefix.len() + 2 + suffix.len() != shell.bytes
        {
            return Err("rust-worker-http-section-framing");
        }
        let mut actual = Sha256::new();
        actual.update(prefix);
        actual.update([shell.kind, 0]);
        actual.update(suffix);
        let digest: [u8; 32] = actual.finalize().into();
        if digest != shell.digest {
            return Err("rust-worker-http-shell-mismatch");
        }
        Ok(selected.payload)
    }

    fn routed_main(component: &[u8]) -> Result<(&[u8], bool), &'static str> {
        // The new adapter accepts only the matching application import shim.
        if let Ok(application) = child(component, &OUTER) {
            return child(application, &CURRENT_APPLICATION).map(|main| (main, true));
        }
        let application = child(component, &PREVIOUS_BETA_2_OUTER)
            .or_else(|_| child(component, &BINDGEN_064_PREVIEW))
            .or_else(|_| child(component, &BETA_1_OUTER))
            .or_else(|_| child(component, &BETA_0_OUTER))
            .or_else(|_| child(component, &PRE_BETA_OUTER))
            .or_else(|_| child(component, &LARGER_OUTER))
            .or_else(|_| child(component, &PREVIOUS_OUTER))
            .or_else(|_| child(component, &LEGACY_OUTER))?;
        match child(application, &APPLICATION) {
            Ok(main) => Ok((main, false)),
            Err(_) => child(application, &GUARD_APPLICATION).map(|main| (main, true)),
        }
    }

    /// The caller reserves verification work before entering this operation.
    pub fn verify(wrapped: &[u8]) -> Result<RustComponentRoutingReceipt, &'static str> {
        let (component, delta) = rust_original_delta::split_unverified(wrapped)?;
        let (main, requires_guard_progress) = routed_main(component)?;
        if main.len() > MAX_ORIGINAL_BYTES {
            return Err("rust-worker-http-main-bound");
        }
        let original = rust_original_delta::reconstruct(component, delta)?;
        require_combined_wit(&original)?;
        let (derived, proof) = crate::rust_objects::derive_combined_preview_core(
            &original,
            super::super::PUBLIC,
            super::super::POST,
            crate::admission::returns_start_error(main),
        )?;
        if requires_guard_progress && !proof.uses_guard_progress() {
            return Err("rust-worker-http-guard-shell-source");
        }
        if derived.len() > MAX_ORIGINAL_BYTES {
            return Err("rust-worker-http-derived-bound");
        }
        compare_combined_encoded_main(&derived, main)?;
        Validator::new_with_features(WasmFeatures::all())
            .validate_all(component)
            .map_err(|_| "rust-worker-http-invalid-component")?;
        Ok(RustComponentRoutingReceipt {
            component_digest: Sha256::digest(wrapped).into(),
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

    pub fn attach(
        original: &[u8],
        component: &[u8],
        delta: &[u8],
    ) -> Result<Vec<u8>, &'static str> {
        if original.len() > MAX_ORIGINAL_BYTES {
            return Err("rust-worker-http-original-bound");
        }
        let wrapped = rust_original_delta::attach_unverified(component, delta)?;
        let proof = verify(&wrapped)?;
        let expected: [u8; 32] = Sha256::digest(original).into();
        if proof.original_core_digest != expected {
            return Err("rust-worker-http-original-mismatch");
        }
        Ok(wrapped)
    }
}

#[cfg(rust_worker_u64_catalogue)]
pub use current::{attach, verify};

#[cfg(not(rust_worker_u64_catalogue))]
pub fn verify(_: &[u8]) -> Result<RustComponentRoutingReceipt, &'static str> {
    Err("rust-combined-current-worker-catalogue-required")
}

#[cfg(not(rust_worker_u64_catalogue))]
pub fn attach(_: &[u8], _: &[u8], _: &[u8]) -> Result<Vec<u8>, &'static str> {
    Err("rust-combined-current-worker-catalogue-required")
}
