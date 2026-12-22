use latent_artifacts::content_digest;
use latent_core::{ContractId, FunctionId, PlatformErrorCode, ServiceId, TenantId};
use latent_routing::InvocationTarget;

use super::super::{search::selection_hash, DirectoryDeploymentRepositoryConfig};
use super::fixtures::*;

// The previous implementation allocated the complete frame then parsed its
// hexadecimal SHA-256 prefix. Keep that independent oracle in tests only.
fn legacy_hash(target: &InvocationTarget, key: &str) -> u64 {
    let mut framed = b"lsf-route-selection-v1\0".to_vec();
    for value in [
        target.tenant.0.as_str(),
        target.service.0.as_str(),
        target.route.as_deref().unwrap_or("default"),
        target.contract.0.as_str(),
        target.function.0.as_str(),
        key,
    ] {
        framed.extend_from_slice(&(value.len() as u64).to_be_bytes());
        framed.extend_from_slice(value.as_bytes());
    }
    let digest = content_digest(&framed);
    u64::from_str_radix(&digest.0[7..23], 16).unwrap()
}

#[test]
fn streamed_selection_preserves_original_framing_unicode_and_empty_keys() {
    for tenant in ["alice", "a:b", "\u{03bb}\u{4e16}"] {
        for service in ["echo", "service|name", "\u{00e9}"] {
            for route in [None, Some("default"), Some("named"), Some("a:b|c")] {
                let mut target = target(tenant, route);
                target.service = ServiceId(service.to_owned());
                for key in ["", "stable", "a\0b", "a:b|c", "\u{00e9}\u{03bb}"] {
                    assert_eq!(selection_hash(&target, key), legacy_hash(&target, key));
                }
                target.contract = ContractId("other:api/api@1.0.0".to_owned());
                target.function = FunctionId("other-function".to_owned());
                assert_eq!(
                    selection_hash(&target, "stable"),
                    legacy_hash(&target, "stable")
                );
            }
        }
    }
}

#[test]
fn packed_weighted_routes_match_reference_and_cover_each_bucket_boundary() {
    let releases = Releases::default();
    let first = releases.add("first");
    let second = releases.add("second");
    let mut desired = vec![
        deployment("zulu", "alice", &first),
        deployment("alpha", "alice", &second),
        deployment("middle", "alice", &first),
    ];
    for (item, weight) in desired.iter_mut().zip([2, 7, 11]) {
        item.route_weight = weight;
    }
    let catalog = compile(&releases, desired, 1, None).unwrap();
    let mut saw_bucket = [false; 20];
    let target = target("alice", None);
    let route = catalog
        .route_views()
        .find(|route| route.id() == "default")
        .unwrap();
    let records = route.revisions().collect::<Vec<_>>();
    assert!(records
        .windows(2)
        .all(|pair| pair[0].revision < pair[1].revision));
    for number in 0..512 {
        let key = format!("routing-{number}");
        let bucket = legacy_hash(&target, &key) % 20;
        saw_bucket[usize::try_from(bucket).unwrap()] = true;
        let mut total = 0;
        let expected = records
            .iter()
            .find(|record| {
                total += u64::from(record.deployment.route_weight);
                bucket < total
            })
            .unwrap();
        let actual = catalog
            .resolve(
                &target,
                Some(&key),
                DirectoryDeploymentRepositoryConfig::default(),
            )
            .unwrap();
        assert_eq!(actual.revision, expected.revision);
        assert_eq!(actual.release, expected.deployment.release);
        assert_eq!(actual.attributes, expected.attributes);
    }
    assert!(saw_bucket.into_iter().all(|seen| seen));
    assert_eq!(
        catalog
            .resolve(
                &target,
                None,
                DirectoryDeploymentRepositoryConfig::default()
            )
            .unwrap(),
        catalog
            .resolve(
                &target,
                Some(""),
                DirectoryDeploymentRepositoryConfig::default()
            )
            .unwrap()
    );
    for record in &catalog.records {
        let named = target_named(&record.deployment.id.0);
        assert_eq!(
            catalog
                .resolve(
                    &named,
                    Some("any"),
                    DirectoryDeploymentRepositoryConfig::default()
                )
                .unwrap()
                .revision,
            record.revision
        );
    }
}

fn target_named(name: &str) -> InvocationTarget {
    target("alice", Some(name))
}

#[test]
fn route_members_are_independent_of_endpoint_members_and_errors_keep_their_order() {
    let releases = Releases::default();
    let first = releases.add("first");
    let second = releases.add("second");
    let extra = ContractId("example:extra/api@1.0.0".to_owned());
    {
        let mut values = releases.values.write().unwrap();
        let artifact = values.get_mut(&second).unwrap();
        artifact.manifest.exports[0].contract = extra.clone();
        artifact.contracts[0].id = extra.clone();
        artifact.contracts[0].package_name = "example:extra".to_owned();
    }
    let catalog = compile(
        &releases,
        vec![
            deployment("blue", "alice", &first),
            deployment("green", "alice", &second),
            deployment("bob", "bob", &first),
        ],
        1,
        None,
    )
    .unwrap();
    let route = catalog
        .tenant_routes(&TenantId("alice".to_owned()))
        .find(|route| route.id() == "default")
        .unwrap();
    assert_eq!(route.revisions().len(), 2);
    let mut requested = target("alice", None);
    requested.contract = extra;
    assert_eq!(
        catalog
            .resolve(
                &requested,
                None,
                DirectoryDeploymentRepositoryConfig::default()
            )
            .unwrap()
            .release,
        second
    );
    for (route, service, function, code, message) in [
        (
            Some("blue"),
            "echo",
            "echo",
            PlatformErrorCode::IncompatibleContract,
            "contract-or-function-not-exported",
        ),
        (
            Some("absent"),
            "echo",
            "echo",
            PlatformErrorCode::RouteUnavailable,
            "route-not-found",
        ),
        (
            None,
            "missing",
            "echo",
            PlatformErrorCode::RouteUnavailable,
            "route-not-found",
        ),
        (
            None,
            "missing",
            "",
            PlatformErrorCode::InvalidArgument,
            "invalid-invocation-target",
        ),
    ] {
        requested.route = route.map(str::to_owned);
        requested.service = ServiceId(service.to_owned());
        requested.function = FunctionId(function.to_owned());
        let error = catalog
            .resolve(
                &requested,
                None,
                DirectoryDeploymentRepositoryConfig::default(),
            )
            .unwrap_err();
        assert_eq!((error.code, error.message.as_str()), (code, message));
    }
}

#[cfg(target_pointer_width = "64")]
#[test]
fn route_shortcuts_are_snapshot_local_and_never_authoritative() {
    let releases = Releases::default();
    let blue = releases.add("blue");
    let mut desired: Vec<_> = (0..128)
        .map(|i| deployment(&format!("route-{i:03}"), "alice", &blue))
        .collect();
    let first = compile(&releases, desired.clone(), 1, None).unwrap();
    desired.remove(15);
    desired.push(deployment("a-new", "alice", &blue));
    desired[70].route_weight = 3;
    let mut next = compile(&releases, desired, 2, Some(&first)).unwrap();
    let retired = target("alice", Some("route-015"));
    assert!(first.find_route(&retired).is_some());
    assert!(next.find_route(&retired).is_none());
    assert!(first.find_route(&target("alice", Some("a-new"))).is_none());

    let keys: Vec<_> = next
        .routes
        .iter()
        .map(|row| {
            let (tenant, _, name) = next.route_key(row);
            target(tenant, Some(name))
        })
        .collect();
    let hits = next
        .routes
        .iter()
        .filter(|row| next.indexed_route(next.route_key(row)).is_some())
        .count();
    assert!(hits > keys.len() / 2);
    // Keep the correct fingerprints but place every hint on a wrong row.
    // Even a full set of false positives must be equivalent to no shortcuts.
    for corrupt in [false, true, false] {
        for (row, key) in next.routes.iter().zip(&keys) {
            assert!(std::ptr::eq(next.find_route(key).unwrap(), row));
            let mut other = key.clone();
            other.tenant = TenantId("bob".to_owned());
            assert!(next.find_route(&other).is_none());
        }
        assert!(next.find_route(&retired).is_none());
        for slot in &mut next.routes {
            slot.lookup = if corrupt {
                None
            } else {
                std::num::NonZeroU32::new(1)
            };
        }
    }
    assert!(first.find_route(&retired).is_some());
}

#[cfg(target_pointer_width = "64")]
#[test]
#[ignore = "release diagnostic for the route comparison, with no RPC or authorization work"]
fn compare_route_searches() {
    use std::{hint::black_box, time::Instant};

    let releases = Releases::default();
    let blue = releases.add("blue");
    for count in [32, 10_000, 100_000] {
        let desired = (0..count)
            .map(|i| deployment(&format!("route-{i:06}"), "alice", &blue))
            .collect();
        // Match the explicit large-catalog profile on both paths. The
        // encoded 100k table alone exceeds the default 64 MiB ceiling.
        let limits = DirectoryDeploymentRepositoryConfig {
            max_state_bytes: 512 * 1024 * 1024,
            ..Default::default()
        };
        let catalog = compile_with(&releases, desired, 1, None, limits).unwrap();
        let lookups: Vec<_> = (0..50_000_usize)
            .map(|i| target("alice", Some(&format!("route-{:06}", (i * 73_271) % count))))
            .collect();
        for case in ["named", "default", "other-tenant"] {
            let inputs: Vec<_> = lookups
                .iter()
                .map(|key| match case {
                    "named" => key.clone(),
                    "default" => target("alice", None),
                    _ => target("bob", key.route.as_deref()),
                })
                .collect();
            for key in &inputs {
                let sorted = catalog.find_route_sorted(route_key(key));
                assert_eq!(
                    sorted.map(std::ptr::from_ref),
                    catalog.find_route(key).map(std::ptr::from_ref)
                );
                assert_eq!(sorted.is_some(), case != "other-tenant");
            }
            for round in 0..5 {
                for indexed in [round % 2 == 0, round % 2 != 0] {
                    let started = Instant::now();
                    if indexed {
                        for key in &inputs {
                            black_box(catalog.find_route(black_box(key)));
                        }
                    } else {
                        for key in &inputs {
                            black_box(catalog.find_route_sorted(route_key(black_box(key))));
                        }
                    }
                    let ns = started.elapsed().as_nanos() / inputs.len() as u128;
                    println!("route-search count={count} case={case} round={round} indexed={indexed} ns={ns}");
                }
            }
        }
    }
    fn route_key(target: &InvocationTarget) -> (&str, &str, &str) {
        (
            &target.tenant.0,
            &target.service.0,
            target.route.as_deref().unwrap_or("default"),
        )
    }
}
