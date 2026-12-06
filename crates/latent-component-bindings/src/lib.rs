//! Generated Rust bindings for authoritative Component Model worlds.
//!
//! Bindings are generated into Cargo `OUT_DIR` from checked-in WIT. This crate
//! contains no engine, store, executor, listener, process, thread, or service
//! allocation; it is the shared code-generation boundary for host and guest code.

#![forbid(unsafe_code)]

#[cfg(all(
    target_arch = "wasm32",
    feature = "guest-activation",
    feature = "guest-transaction"
))]
compile_error!("select one capsule@0.5.0 guest profile: guest-activation or guest-transaction");

#[cfg(not(target_arch = "wasm32"))]
pub mod host {
    /// Separately installed physical native-thread ownership support.
    pub mod native {
        include!(concat!(env!("OUT_DIR"), "/native_host.rs"));
    }
    /// Invocation-local language-runtime support; recognition installs nothing.
    pub mod activation {
        include!(concat!(env!("OUT_DIR"), "/activation_host.rs"));
    }
    /// Buffered application export; trusted identity remains the context import.
    pub mod web {
        include!(concat!(env!("OUT_DIR"), "/web_host.rs"));
    }
    /// Host bindings for the aggregate `latent:platform/capsule` runtime world.
    pub mod runtime {
        include!(concat!(env!("OUT_DIR"), "/runtime_host.rs"));
    }

    /// Versioned Phase 3 provider contracts. Generated types install no provider.
    pub mod phase3 {
        include!(concat!(env!("OUT_DIR"), "/phase3_host.rs"));
    }

    /// Owned HTTP resources under the separate V3 compatibility profile.
    pub mod streaming {
        include!(concat!(env!("OUT_DIR"), "/streaming_host.rs"));
    }

    /// Optional nonblocking TCP operations over the original stream resources.
    pub mod network_nonblocking {
        include!(concat!(env!("OUT_DIR"), "/network_nonblocking_host.rs"));
    }

    /// Explicit phase operations over the original affine HTTP resources.
    pub mod http_phases {
        include!(concat!(env!("OUT_DIR"), "/http_phase_host.rs"));
    }

    /// Bounded immutable-blob resources and explicit storage outcomes.
    pub mod blob {
        include!(concat!(env!("OUT_DIR"), "/blob_host.rs"));
    }

    /// Phase 4 resource types install no storage or transaction authority.
    pub mod transaction {
        include!(concat!(env!("OUT_DIR"), "/transaction_host.rs"));
    }

    /// Optional result custody uses the existing nominal transaction resource.
    pub mod result_payload {
        include!(concat!(env!("OUT_DIR"), "/result_payload_host.rs"));
    }

    /// Host bindings for the maintained echo integration fixture.
    pub mod echo {
        include!(concat!(env!("OUT_DIR"), "/echo_host.rs"));
    }
}

#[cfg(all(target_arch = "wasm32", feature = "guest-activation"))]
pub mod activation_guest {
    include!(concat!(env!("OUT_DIR"), "/activation_guest.rs"));
}

#[cfg(target_arch = "wasm32")]
pub mod guest {
    /// Guest bindings for the aggregate `latent:platform/capsule` runtime world.
    pub mod runtime {
        include!(concat!(env!("OUT_DIR"), "/runtime_guest.rs"));
    }
}

#[cfg(target_arch = "wasm32")]
pub mod phase3_guest {
    //! Guest bindings for the exact Phase 3 ABI. Provider availability is separate.
    include!(concat!(env!("OUT_DIR"), "/phase3_guest.rs"));
}

#[cfg(target_arch = "wasm32")]
pub mod streaming_guest {
    //! Explicitly owned HTTP streams; no provider or authority is installed here.
    include!(concat!(env!("OUT_DIR"), "/streaming_guest.rs"));
}

#[cfg(target_arch = "wasm32")]
pub mod blob_guest {
    //! Immutable blob handles and owned bounded range results.
    include!(concat!(env!("OUT_DIR"), "/blob_guest.rs"));
}

#[cfg(all(target_arch = "wasm32", feature = "guest-transaction"))]
pub mod transaction_guest {
    //! Exact opt-in transaction/query/intent imports; commitment is host-owned.
    include!(concat!(env!("OUT_DIR"), "/transaction_guest.rs"));
}

#[cfg(all(target_arch = "wasm32", feature = "guest-result-payload"))]
pub mod result_payload_guest {
    //! Optional result retention borrows the existing nominal transaction resource.
    include!(concat!(env!("OUT_DIR"), "/result_payload_guest.rs"));
}

#[cfg(target_arch = "wasm32")]
pub mod web_guest {
    //! Exact inbound application records and the existing trusted context API.
    include!(concat!(env!("OUT_DIR"), "/web_guest.rs"));
}
