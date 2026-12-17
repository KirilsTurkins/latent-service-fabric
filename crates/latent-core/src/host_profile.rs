//! Versioned data-only descriptions of host interfaces recognized by the runtime.
//!
//! A profile describes ABI recognition only. It does not grant a capability,
//! prove that a provider is configured, or allocate provider/runtime resources.

/// How a recognized host interface is supplied by the node.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HostInterfaceBinding {
    /// Implemented directly by the fixed node runtime.
    BuiltIn,
    /// Requires an explicitly configured shared provider before preparation.
    Provider,
}

/// One exact versioned host interface in an ABI profile.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct HostInterfaceSpec {
    pub interface: &'static str,
    pub package: &'static str,
    pub binding: HostInterfaceBinding,
    /// Authoritative immutable source, shared with bounded semantic validation.
    pub wit: &'static str,
    /// The interface contains selected freestanding async operations. Individual
    /// operation kinds remain fixed by its immutable WIT, including mixed interfaces.
    pub asynchronous: bool,
}

impl HostInterfaceSpec {
    /// Exact canonical function kind. Older interfaces are uniform; the V5
    /// runtime and stream interfaces also contain synchronous observations.
    #[must_use]
    pub fn operation_is_asynchronous(&self, operation: &str) -> bool {
        match self.interface {
            "latent:runtime/activation@0.1.0" => {
                matches!(operation, "wait-for" | "wait-until" | "timer-next")
            }
            "latent:runtime-native/threads@0.1.0" => false,
            "latent:network/streams@0.1.0" => operation != "inspect",
            _ => self.asynchronous,
        }
    }

    /// Only this exact pinned host interface admits owned resource handles.
    /// Its immutable source and profile identity bind their complete shapes.
    #[must_use]
    pub fn resource_types(&self) -> &'static [&'static str] {
        match self.interface {
            "latent:http/streaming@0.3.0" | "latent:http/phase-timing@0.4.0" => {
                &["upload", "body", "chunk"]
            }
            "latent:blob/blob@0.2.0" => &["chunk"],
            "latent:network/streams@0.1.0" => &["connection", "chunk"],
            "latent:network-named-ipv4/addresses@0.1.0" => &["connection", "connect-attempt"],
            "latent:network-nonblocking/streams@0.2.0" => {
                &["connection", "chunk", "connect-attempt"]
            }
            "latent:state/key-value@0.2.0" => &["transaction", "query-view", "page"],
            "latent:intents/staging@0.1.0"
            | crate::transaction_contract::RESULT_PAYLOAD_RETENTION => &["transaction"],
            _ => &[],
        }
    }
}

/// Immutable host ABI profile shared by inspection and execution preparation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct HostAbiProfile {
    pub id: &'static str,
    interfaces: &'static [HostInterfaceSpec],
}

impl HostAbiProfile {
    /// Returns every exact interface recognized by this profile.
    #[must_use]
    pub const fn interfaces(&self) -> &'static [HostInterfaceSpec] {
        self.interfaces
    }

    /// Resolve an exact versioned interface name. Same-name interfaces at a
    /// different version deliberately do not match.
    #[must_use]
    pub fn interface(&self, interface: &str) -> Option<&'static HostInterfaceSpec> {
        self.interfaces
            .iter()
            .find(|candidate| candidate.interface == interface)
    }

    /// Visit a canonical domain-separated identity without allocating or choosing
    /// a hash implementation. Native/prepared owners hash these bytes with SHA-256.
    /// Mutable grants and credentials deliberately do not enter this identity.
    pub fn visit_identity_bytes(&self, mut write: impl FnMut(&[u8])) {
        write(b"lsf-host-abi-profile-v1\0");
        write(&(self.id.len() as u64).to_le_bytes());
        write(self.id.as_bytes());
        write(&(self.interfaces.len() as u64).to_le_bytes());
        for item in self.interfaces {
            for value in [item.interface, item.package] {
                write(&(value.len() as u64).to_le_bytes());
                write(value.as_bytes());
            }
            write(&[
                match item.binding {
                    HostInterfaceBinding::BuiltIn => 0,
                    HostInterfaceBinding::Provider => 1,
                },
                u8::from(item.asynchronous),
            ]);
            write(&(item.wit.len() as u64).to_le_bytes());
            write(item.wit.as_bytes());
        }
    }
}

const PHASE3_V1_INTERFACES: [HostInterfaceSpec; 4] = [
    HostInterfaceSpec {
        interface: "latent:context/context@0.1.0",
        package: "latent:context",
        binding: HostInterfaceBinding::BuiltIn,
        wit: include_str!("../../../wit/platform/context/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:log/log@0.1.0",
        package: "latent:log",
        binding: HostInterfaceBinding::BuiltIn,
        wit: include_str!("../../../wit/platform/log/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:clock/monotonic@0.1.0",
        package: "latent:clock",
        binding: HostInterfaceBinding::BuiltIn,
        wit: include_str!("../../../wit/platform/clock/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:clock/wall@0.1.0",
        package: "latent:clock",
        binding: HostInterfaceBinding::BuiltIn,
        wit: include_str!("../../../wit/platform/clock/package.wit"),
        asynchronous: false,
    },
];

/// First Phase 3 host-compatibility profile. It intentionally freezes the
/// already implemented context/log/clock ABI before provider interfaces are
/// admitted in later Phase 3 slices.
pub const PHASE3_HOST_ABI_V1: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v1",
    interfaces: &PHASE3_V1_INTERFACES,
};

const PHASE3_V2_INTERFACES: [HostInterfaceSpec; 11] = [
    PHASE3_V1_INTERFACES[0],
    PHASE3_V1_INTERFACES[1],
    PHASE3_V1_INTERFACES[2],
    PHASE3_V1_INTERFACES[3],
    HostInterfaceSpec {
        interface: "latent:random/random@0.1.0",
        package: "latent:random",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/random/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:blob/blob@0.1.0",
        package: "latent:blob",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/blob/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:secrets/reader@0.1.0",
        package: "latent:secrets",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/secrets/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:events/publisher@0.2.0",
        package: "latent:events",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/events-v2/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:http/client@0.2.0",
        package: "latent:http",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/http-v2/package.wit"),
        asynchronous: true,
    },
    HostInterfaceSpec {
        interface: "latent:telemetry/custom@0.1.0",
        package: "latent:telemetry",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/telemetry/package.wit"),
        asynchronous: false,
    },
    HostInterfaceSpec {
        interface: "latent:service/invoke@0.1.0",
        package: "latent:service",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/invocation/package.wit"),
        asynchronous: true,
    },
];

/// Recognized Phase 3 provider contracts. Recognition is not provider availability:
/// production preparation still requires actual installed bindings and current grants.
pub const PHASE3_HOST_ABI_V2: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v2",
    interfaces: &PHASE3_V2_INTERFACES,
};

const PHASE3_V3_INTERFACES: [HostInterfaceSpec; 12] = [
    PHASE3_V2_INTERFACES[0],
    PHASE3_V2_INTERFACES[1],
    PHASE3_V2_INTERFACES[2],
    PHASE3_V2_INTERFACES[3],
    PHASE3_V2_INTERFACES[4],
    PHASE3_V2_INTERFACES[5],
    PHASE3_V2_INTERFACES[6],
    PHASE3_V2_INTERFACES[7],
    PHASE3_V2_INTERFACES[8],
    PHASE3_V2_INTERFACES[9],
    PHASE3_V2_INTERFACES[10],
    HostInterfaceSpec {
        interface: "latent:http/streaming@0.3.0",
        package: "latent:http",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/http-v3/package.wit"),
        asynchronous: true,
    },
];

/// Extends V2 with one explicitly owned HTTP resource interface. V1/V2 source
/// identities remain frozen; provider installation and permission are separate.
pub const PHASE3_HOST_ABI_V3: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v3",
    interfaces: &PHASE3_V3_INTERFACES,
};

const PHASE3_V4_INTERFACES: [HostInterfaceSpec; 13] = [
    PHASE3_V3_INTERFACES[0],
    PHASE3_V3_INTERFACES[1],
    PHASE3_V3_INTERFACES[2],
    PHASE3_V3_INTERFACES[3],
    PHASE3_V3_INTERFACES[4],
    PHASE3_V3_INTERFACES[5],
    PHASE3_V3_INTERFACES[6],
    PHASE3_V3_INTERFACES[7],
    PHASE3_V3_INTERFACES[8],
    PHASE3_V3_INTERFACES[9],
    PHASE3_V3_INTERFACES[10],
    PHASE3_V3_INTERFACES[11],
    HostInterfaceSpec {
        interface: "latent:blob/blob@0.2.0",
        package: "latent:blob",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/blob-v2/package.wit"),
        asynchronous: true,
    },
];
/// Adds immutable blobs with explicit uncertainty and owned range chunks. Prior
/// profile sources/identities are frozen; recognition grants no storage access.
pub const PHASE3_HOST_ABI_V4: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v4",
    interfaces: &PHASE3_V4_INTERFACES,
};
/// The single selected profile for current inspection, policy and execution.
pub const PHASE3_HOST_ABI_CURRENT: HostAbiProfile = PHASE3_HOST_ABI_V5;

const PHASE3_V5_INTERFACES: [HostInterfaceSpec; 15] = [
    PHASE3_V4_INTERFACES[0],
    PHASE3_V4_INTERFACES[1],
    PHASE3_V4_INTERFACES[2],
    PHASE3_V4_INTERFACES[3],
    PHASE3_V4_INTERFACES[4],
    PHASE3_V4_INTERFACES[5],
    PHASE3_V4_INTERFACES[6],
    PHASE3_V4_INTERFACES[7],
    PHASE3_V4_INTERFACES[8],
    PHASE3_V4_INTERFACES[9],
    PHASE3_V4_INTERFACES[10],
    PHASE3_V4_INTERFACES[11],
    PHASE3_V4_INTERFACES[12],
    HostInterfaceSpec {
        interface: "latent:runtime/activation@0.1.0",
        package: "latent:runtime",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/activation-runtime/package.wit"),
        asynchronous: true,
    },
    HostInterfaceSpec {
        interface: "latent:network/streams@0.1.0",
        package: "latent:network",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/network/package.wit"),
        asynchronous: true,
    },
];
/// Recognizes activation-local logical ownership/waits. Installation, measured
/// language profile selection and exact capability grants remain independent.
pub const PHASE3_HOST_ABI_V5: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v5",
    interfaces: &PHASE3_V5_INTERFACES,
};

const PHASE3_V6_INTERFACES: [HostInterfaceSpec; 16] = [
    PHASE3_V5_INTERFACES[0],
    PHASE3_V5_INTERFACES[1],
    PHASE3_V5_INTERFACES[2],
    PHASE3_V5_INTERFACES[3],
    PHASE3_V5_INTERFACES[4],
    PHASE3_V5_INTERFACES[5],
    PHASE3_V5_INTERFACES[6],
    PHASE3_V5_INTERFACES[7],
    PHASE3_V5_INTERFACES[8],
    PHASE3_V5_INTERFACES[9],
    PHASE3_V5_INTERFACES[10],
    PHASE3_V5_INTERFACES[11],
    PHASE3_V5_INTERFACES[12],
    PHASE3_V5_INTERFACES[13],
    PHASE3_V5_INTERFACES[14],
    HostInterfaceSpec {
        interface: "latent:runtime-native/threads@0.1.0",
        package: "latent:runtime-native",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/native-runtime/package.wit"),
        asynchronous: false,
    },
];
/// Explicit native-thread support profile. The ordinary CURRENT profile stays
/// V5; selecting V6 installs no provider and grants no capability by itself.
pub const PHASE3_HOST_ABI_V6: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v6",
    interfaces: &PHASE3_V6_INTERFACES,
};

const PHASE3_V7_INTERFACES: [HostInterfaceSpec; 17] = [
    PHASE3_V6_INTERFACES[0],
    PHASE3_V6_INTERFACES[1],
    PHASE3_V6_INTERFACES[2],
    PHASE3_V6_INTERFACES[3],
    PHASE3_V6_INTERFACES[4],
    PHASE3_V6_INTERFACES[5],
    PHASE3_V6_INTERFACES[6],
    PHASE3_V6_INTERFACES[7],
    PHASE3_V6_INTERFACES[8],
    PHASE3_V6_INTERFACES[9],
    PHASE3_V6_INTERFACES[10],
    PHASE3_V6_INTERFACES[11],
    PHASE3_V6_INTERFACES[12],
    PHASE3_V6_INTERFACES[13],
    PHASE3_V6_INTERFACES[14],
    PHASE3_V6_INTERFACES[15],
    HostInterfaceSpec {
        interface: "latent:http/phase-timing@0.4.0",
        package: "latent:http",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/http-phases/package.wit"),
        asynchronous: true,
    },
];
/// Explicit HTTP phase-timing profile. Every earlier interface remains frozen;
/// CURRENT stays V5 and actual provider installation is independently required.
pub const PHASE3_HOST_ABI_V7: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v7",
    interfaces: &PHASE3_V7_INTERFACES,
};

const PHASE3_V8_INTERFACES: [HostInterfaceSpec; 18] = [
    PHASE3_V7_INTERFACES[0],
    PHASE3_V7_INTERFACES[1],
    PHASE3_V7_INTERFACES[2],
    PHASE3_V7_INTERFACES[3],
    PHASE3_V7_INTERFACES[4],
    PHASE3_V7_INTERFACES[5],
    PHASE3_V7_INTERFACES[6],
    PHASE3_V7_INTERFACES[7],
    PHASE3_V7_INTERFACES[8],
    PHASE3_V7_INTERFACES[9],
    PHASE3_V7_INTERFACES[10],
    PHASE3_V7_INTERFACES[11],
    PHASE3_V7_INTERFACES[12],
    PHASE3_V7_INTERFACES[13],
    PHASE3_V7_INTERFACES[14],
    PHASE3_V7_INTERFACES[15],
    PHASE3_V7_INTERFACES[16],
    HostInterfaceSpec {
        interface: "latent:network-nonblocking/streams@0.2.0",
        package: "latent:network-nonblocking",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/network-nonblocking/package.wit"),
        asynchronous: true,
    },
];
/// Explicit nonblocking stream profile. The companion shares V5 resource owners.
pub const PHASE3_HOST_ABI_V8: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v8",
    interfaces: &PHASE3_V8_INTERFACES,
};

const PHASE3_V9_INTERFACES: [HostInterfaceSpec; 19] = [
    PHASE3_V8_INTERFACES[0],
    PHASE3_V8_INTERFACES[1],
    PHASE3_V8_INTERFACES[2],
    PHASE3_V8_INTERFACES[3],
    PHASE3_V8_INTERFACES[4],
    PHASE3_V8_INTERFACES[5],
    PHASE3_V8_INTERFACES[6],
    PHASE3_V8_INTERFACES[7],
    PHASE3_V8_INTERFACES[8],
    PHASE3_V8_INTERFACES[9],
    PHASE3_V8_INTERFACES[10],
    PHASE3_V8_INTERFACES[11],
    PHASE3_V8_INTERFACES[12],
    PHASE3_V8_INTERFACES[13],
    PHASE3_V8_INTERFACES[14],
    PHASE3_V8_INTERFACES[15],
    PHASE3_V8_INTERFACES[16],
    PHASE3_V8_INTERFACES[17],
    HostInterfaceSpec {
        interface: "latent:network-named-ipv4/addresses@0.1.0",
        package: "latent:network-named-ipv4",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/network-named-ipv4/package.wit"),
        asynchronous: true,
    },
];
/// Explicit IPv4 lookup and pinned connect over the installed stream provider.
pub const PHASE3_HOST_ABI_V9: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase3-v9",
    interfaces: &PHASE3_V9_INTERFACES,
};

/// Explicit transaction definition profile. Selection requires a separately
/// installed engine and current authority; ordinary Phase3 selection stays separate.
pub const PHASE4_HOST_ABI_V1: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase4-v1",
    interfaces: &[
        PHASE3_V2_INTERFACES[0],
        PHASE3_V2_INTERFACES[1],
        PHASE3_V2_INTERFACES[2],
        PHASE3_V2_INTERFACES[3],
        PHASE3_V2_INTERFACES[4],
        HostInterfaceSpec {
            interface: "latent:state/key-value@0.2.0",
            package: "latent:state",
            binding: HostInterfaceBinding::Provider,
            wit: include_str!("../../../wit/platform/state/package.wit"),
            asynchronous: true,
        },
        HostInterfaceSpec {
            interface: "latent:intents/staging@0.1.0",
            package: "latent:intents",
            binding: HostInterfaceBinding::Provider,
            wit: include_str!("../../../wit/platform/intents/package.wit"),
            asynchronous: true,
        },
    ],
};

/// Optional companion for a command using the original scoped blob binding.
pub const PHASE4_RESULT_PAYLOAD_ABI: HostAbiProfile = HostAbiProfile {
    id: "lsf-host-abi-phase4-result-payload-v1",
    interfaces: &[HostInterfaceSpec {
        interface: crate::transaction_contract::RESULT_PAYLOAD_RETENTION,
        package: "latent:payloads",
        binding: HostInterfaceBinding::Provider,
        wit: include_str!("../../../wit/platform/payload-retention/package.wit"),
        asynchronous: true,
    }],
};

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    #[test]
    fn current_v4_preserves_every_frozen_v3_interface_and_adds_only_blob_v2() {
        for old in PHASE3_HOST_ABI_V3.interfaces() {
            assert_eq!(PHASE3_HOST_ABI_V4.interface(old.interface), Some(old));
        }
        assert_eq!(
            PHASE3_HOST_ABI_V4.interfaces().len(),
            PHASE3_HOST_ABI_V3.interfaces().len() + 1
        );
        let blob = PHASE3_HOST_ABI_V4
            .interface("latent:blob/blob@0.2.0")
            .unwrap();
        assert_eq!(blob.resource_types(), &["chunk"]);
        assert!(blob.asynchronous);
        assert!(PHASE3_HOST_ABI_V3.interface(blob.interface).is_none());
    }

    #[test]
    fn current_v5_preserves_v4_and_recognizes_only_exact_opt_in_runtime_and_streams() {
        assert_eq!(PHASE3_HOST_ABI_CURRENT, PHASE3_HOST_ABI_V5);
        for old in PHASE3_HOST_ABI_V4.interfaces() {
            assert_eq!(PHASE3_HOST_ABI_V5.interface(old.interface), Some(old));
        }
        assert_eq!(
            PHASE3_HOST_ABI_V5.interfaces().len(),
            PHASE3_HOST_ABI_V4.interfaces().len() + 2
        );
        for (name, resources) in [
            ("latent:runtime/activation@0.1.0", &[][..]),
            ("latent:network/streams@0.1.0", &["connection", "chunk"][..]),
        ] {
            let spec = PHASE3_HOST_ABI_V5.interface(name).unwrap();
            assert_eq!(spec.binding, HostInterfaceBinding::Provider);
            assert!(spec.asynchronous);
            assert_eq!(spec.resource_types(), resources);
            assert!(PHASE3_HOST_ABI_V4.interface(name).is_none());
        }
        assert!(PHASE3_HOST_ABI_V5
            .interface("latent:runtime/activation@0.2.0")
            .is_none());
        assert!(PHASE3_HOST_ABI_V5
            .interface("latent:network/streams@0.2.0")
            .is_none());
    }

    #[test]
    fn explicit_v6_adds_only_exact_native_retirement_and_keeps_v5_default() {
        assert_eq!(PHASE3_HOST_ABI_CURRENT, PHASE3_HOST_ABI_V5);
        for old in PHASE3_HOST_ABI_V5.interfaces() {
            assert_eq!(PHASE3_HOST_ABI_V6.interface(old.interface), Some(old));
        }
        assert_eq!(
            PHASE3_HOST_ABI_V6.interfaces().len(),
            PHASE3_HOST_ABI_V5.interfaces().len() + 1
        );
        let native = PHASE3_HOST_ABI_V6
            .interface("latent:runtime-native/threads@0.1.0")
            .unwrap();
        assert_eq!(native.binding, HostInterfaceBinding::Provider);
        assert!(native.resource_types().is_empty());
        assert!(!native.operation_is_asynchronous("start"));
        assert!(PHASE3_HOST_ABI_V5.interface(native.interface).is_none());
        assert!(PHASE3_HOST_ABI_V6
            .interface("latent:runtime-native/threads@0.2.0")
            .is_none());
    }

    #[test]
    fn phase3_v1_is_exact_versioned_and_unique() {
        let mut seen = BTreeSet::new();
        for interface in PHASE3_HOST_ABI_V1.interfaces() {
            assert!(interface.interface.contains('@'));
            assert!(seen.insert(interface.interface));
            assert_eq!(interface.binding, HostInterfaceBinding::BuiltIn);
        }
        assert_eq!(seen.len(), 4);
    }

    #[test]
    fn lookup_does_not_accept_wrong_or_missing_versions() {
        assert!(PHASE3_HOST_ABI_V1
            .interface("latent:context/context@0.1.0")
            .is_some());
        assert!(PHASE3_HOST_ABI_V1
            .interface("latent:context/context@0.2.0")
            .is_none());
        assert!(PHASE3_HOST_ABI_V1
            .interface("latent:context/context")
            .is_none());
        assert!(PHASE3_HOST_ABI_V1
            .interface("latent:http/client@0.1.0")
            .is_none());
    }

    #[test]
    fn v2_preserves_every_builtin_and_selects_only_explicit_async_interfaces() {
        for old in PHASE3_HOST_ABI_V1.interfaces() {
            assert_eq!(PHASE3_HOST_ABI_V2.interface(old.interface), Some(old));
        }
        let names: BTreeSet<_> = PHASE3_HOST_ABI_V2
            .interfaces()
            .iter()
            .map(|s| s.interface)
            .collect();
        assert_eq!(names.len(), PHASE3_HOST_ABI_V2.interfaces().len());
        let asynchronous: Vec<_> = PHASE3_HOST_ABI_V2
            .interfaces()
            .iter()
            .filter(|s| s.asynchronous)
            .map(|s| s.interface)
            .collect();
        assert_eq!(
            asynchronous,
            ["latent:http/client@0.2.0", "latent:service/invoke@0.1.0"]
        );
        for unsupported in [
            "latent:http/client@0.1.0",
            "latent:events/publisher@0.1.0",
            "latent:state/key-value@0.1.0",
            "wasi:filesystem/types@0.2.0",
        ] {
            assert!(PHASE3_HOST_ABI_V2.interface(unsupported).is_none());
        }
    }

    #[test]
    fn v3_preserves_v2_and_limits_resources_to_the_exact_streaming_interface() {
        for previous in PHASE3_HOST_ABI_V2.interfaces() {
            assert_eq!(
                PHASE3_HOST_ABI_V3.interface(previous.interface),
                Some(previous)
            );
            assert!(previous.resource_types().is_empty());
        }
        let streaming = PHASE3_HOST_ABI_V3
            .interface("latent:http/streaming@0.3.0")
            .unwrap();
        assert_eq!(streaming.resource_types(), &["upload", "body", "chunk"]);
        assert!(streaming.asynchronous);
        assert_eq!(streaming.binding, HostInterfaceBinding::Provider);
        assert!(PHASE3_HOST_ABI_V2.interface(streaming.interface).is_none());
        assert!(PHASE3_HOST_ABI_V3
            .interface("latent:http/streaming@0.2.0")
            .is_none());
    }

    #[test]
    fn canonical_identity_changes_with_version_and_bounds_its_data() {
        let identity = |profile: HostAbiProfile| {
            let mut bytes = Vec::new();
            profile.visit_identity_bytes(|part| bytes.extend_from_slice(part));
            bytes
        };
        let current = identity(PHASE3_HOST_ABI_V2);
        assert!(current.len() < 32 * 1024);
        assert_ne!(current, identity(PHASE3_HOST_ABI_V1));
        let mut renamed = PHASE3_HOST_ABI_V2;
        renamed.id = "lsf-host-abi-phase3-v3";
        assert_ne!(current, identity(renamed));
    }
}

#[cfg(test)]
mod phase_timing_tests {
    use super::*;
    #[test]
    fn v7_is_additive_and_never_changes_any_prior_profile_or_current_default() {
        assert_eq!(PHASE3_HOST_ABI_CURRENT, PHASE3_HOST_ABI_V5);
        assert_eq!(
            PHASE3_HOST_ABI_V7.interfaces().len(),
            PHASE3_HOST_ABI_V6.interfaces().len() + 1
        );
        for previous in PHASE3_HOST_ABI_V6.interfaces() {
            assert_eq!(
                PHASE3_HOST_ABI_V7.interface(previous.interface),
                Some(previous)
            );
        }
        let name = "latent:http/phase-timing@0.4.0";
        assert!(PHASE3_HOST_ABI_V6.interface(name).is_none());
        let phase = PHASE3_HOST_ABI_V7.interface(name).unwrap();
        assert_eq!(phase.binding, HostInterfaceBinding::Provider);
        assert!(phase.asynchronous);
        assert_eq!(phase.resource_types(), &["upload", "body", "chunk"]);
        assert!(PHASE3_HOST_ABI_V7
            .interface("latent:http/phase-timing@0.3.0")
            .is_none());
        for operation in ["open", "finish", "read"] {
            assert!(phase.operation_is_asynchronous(operation));
        }
    }
}
