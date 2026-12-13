use crate::*;
use latent_network::AddressPolicy;
use latent_policy::capability::{StreamEndpoint, StreamTransport};

#[cfg(unix)]
mod authority;
#[cfg(unix)]
mod currentness;
#[cfg(target_os = "linux")]
mod dns;
#[cfg(unix)]
pub(crate) mod fixture;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
mod kernel;
#[cfg(unix)]
mod lifecycle;
#[cfg(unix)]
mod maintenance;
#[cfg(target_os = "linux")]
mod named_ipv4;
#[cfg(all(unix, feature = "development-read-witness"))]
mod read_progress;
#[cfg(unix)]
mod rotation_install;
#[cfg(unix)]
mod sockets;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
pub(crate) mod tls;
#[cfg(unix)]
mod uncertainty;

pub(crate) fn config() -> StreamProviderConfig {
    StreamProviderConfig {
        format_version: 1,
        named_ipv4: false,
        profile: latent_capabilities::broker::network::STREAM_PROFILE.into(),
        destinations: vec![StreamDestination {
            tls: None,
            endpoint: StreamEndpoint {
                host: "127.0.0.1".into(),
                port: 25,
                transport: StreamTransport::Tcp,
            },
            addresses: AddressPolicy {
                networks: vec!["127.0.0.1/32".parse().unwrap()],
                special_addresses: vec!["127.0.0.1".parse().unwrap()],
            },
            resolution: StreamResolution::Static {
                addresses: vec!["127.0.0.1".parse().unwrap()],
            },
        }],
        limits: StreamLimits::default(),
    }
}

#[test]
fn connection_limits_preserve_default_encoding_and_refuse_invalid_counts() {
    let mut value = serde_json::to_value(StreamLimits::default()).unwrap();
    assert_eq!(value.as_object().unwrap().len(), 3);
    let mut configuration = config();
    for (name, maximum) in [
        ("maximumConnections", 32),
        ("maximumConnectionsPerTenant", 32),
        ("maximumConnectionsPerActivation", 2),
    ] {
        for invalid in [
            serde_json::Value::Null,
            serde_json::json!(true),
            serde_json::json!(-1),
        ] {
            value[name] = invalid;
            assert!(serde_json::from_value::<StreamLimits>(value.clone()).is_err());
        }
        for count in [0, maximum + 1, 1, maximum] {
            value[name] = serde_json::json!(count);
            configuration.limits = serde_json::from_value(value.clone()).unwrap();
            assert_eq!(
                configuration.validate().is_ok(),
                (1..=maximum).contains(&count)
            );
            let encoded = serde_json::to_value(configuration.limits).unwrap();
            assert_eq!(encoded.get(name).is_none(), count == maximum);
        }
    }
}

#[test]
fn opaque_transport_requires_exact_special_address_authority() {
    let mut config = config();
    assert!(config.validate().is_ok());
    config.destinations[0].addresses.special_addresses.clear();
    assert_eq!(
        config.validate().unwrap_err().code,
        StreamErrorCode::InvalidInput
    );
    config.destinations[0]
        .addresses
        .special_addresses
        .push("127.0.0.1".parse().unwrap());
    config.destinations[0].resolution = StreamResolution::Static {
        addresses: vec!["169.254.169.254".parse().unwrap()],
    };
    assert_eq!(
        config.validate().unwrap_err().code,
        StreamErrorCode::InvalidInput
    );
}

#[test]
fn unimplemented_host_tls_is_never_silently_replaced_with_tcp() {
    let mut config = config();
    config.destinations[0].endpoint.transport = StreamTransport::HostTls;
    assert_eq!(
        config.validate().unwrap_err().code,
        StreamErrorCode::Unsupported
    );
}

#[test]
fn snapshot_lock_errors_distinguish_contention_from_permanent_poison() {
    let state = std::sync::Mutex::new(0_u8);
    let held = state.lock().unwrap();
    assert_eq!(
        state
            .try_lock()
            .map_err(snapshot_lock_error)
            .unwrap_err()
            .code,
        StreamErrorCode::Exhausted
    );
    drop(held);
    assert!(std::panic::catch_unwind(|| {
        let _held = state.lock().unwrap();
        panic!("snapshot poison fixture");
    })
    .is_err());
    assert!(state.is_poisoned());
    assert_eq!(
        state
            .try_lock()
            .map_err(snapshot_lock_error)
            .unwrap_err()
            .code,
        StreamErrorCode::Revoked
    );
    assert!(state.is_poisoned());
}
