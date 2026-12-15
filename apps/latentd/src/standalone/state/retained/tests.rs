//! Run the actual kernel once and inspect the same stopped owners.
use super::*;
use crate::standalone::state::{kernel::tests::Fixture, AdapterClock, StateKernel};
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::time::{Duration, Instant};

#[test]
fn two_empty_roots_are_not_an_installed_history_even_with_creation_enabled() {
    let mut fixture = Fixture::new();
    fixture.settings.create_if_missing = true;
    fixture.settings.store.create_if_missing = true;
    assert!(check_installation(&fixture.settings, fixture.root(), None).is_err());
    for path in [
        &fixture.settings.store.root,
        &fixture.settings.checkpoint_root,
    ] {
        assert_eq!(fs::read_dir(path).unwrap().count(), 0);
    }
}

async fn installation(durable: bool) -> (Fixture, BlobInstallation) {
    let fixture = Fixture::new();
    let mut bootstrap = fixture.bootstrap();
    let blob = BlobInstallation {
        identity: crate::config::ProviderIdentity {
            id: "local".into(),
            tenant: "tenant".into(),
            service: "blob".into(),
            epoch: 1,
        },
        namespace: "private".into(),
        durable_retention: durable,
    };
    let root = fixture.root().join("provider-blobs-local");
    fs::create_dir(&root).unwrap();
    fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();
    let owner = LocalBlobStore::open(&root, &blob.namespace, LocalBlobLimits::default()).unwrap();
    let owner = bootstrap
        .open_store_with_local_payloads(
            &fixture.settings,
            owner,
            blob.identity.clone(),
            root,
            durable,
        )
        .await
        .unwrap();
    let (kernel, mut effects) = StateKernel::start(
        bootstrap,
        &fixture.settings,
        fixture.authority.clone(),
        Vec::new(),
        &AdapterClock::default(),
        tokio::runtime::Handle::current(),
    )
    .await
    .unwrap();
    let deadline = Instant::now() + Duration::from_secs(20);
    assert!(effects.shutdown(deadline).await.unwrap().clean);
    drop(effects);
    drop(owner);
    assert!(kernel.shutdown(deadline).await.unwrap().clean);
    (fixture, blob)
}

#[tokio::test]
async fn retained_check_requires_the_exact_durable_owner_and_never_replaces_its_lock() {
    let (fixture, mut blob) = installation(true).await;
    let check = |provider: &BlobInstallation| {
        check_installation(&fixture.settings, fixture.root(), Some(provider))
    };
    let path = fixture.root().join("provider-blobs-local");
    let mode = fs::read(path.join("DURABLE.json")).unwrap();
    let checkpoint = fs::read(fixture.checkpoint()).unwrap();
    check(&blob).unwrap();
    let held = LocalBlobStore::reopen_with_checkpoint(
        &path,
        &blob.namespace,
        LocalBlobLimits::default(),
        &|| Ok(()),
    )
    .unwrap();
    assert!(check(&blob).is_err());
    drop(held);
    let mut wrong = blob.clone();
    wrong.namespace = "different".into();
    assert!(check(&wrong).is_err());

    // A durable mode still binds the original root and engine when the
    // operator disables new retention. Never silently remount ordinary data.
    blob.durable_retention = false;
    check(&blob).unwrap();
    fs::remove_file(path.join("LOCK")).unwrap();
    assert!(check(&blob).is_err());
    assert!(!path.join("LOCK").exists());
    assert_eq!(fs::read(path.join("DURABLE.json")).unwrap(), mode);
    assert_eq!(fs::read(fixture.checkpoint()).unwrap(), checkpoint);
}

#[tokio::test]
async fn retained_check_cannot_create_or_promote_an_ordinary_provider() {
    let (fixture, mut blob) = installation(false).await;
    let root = fixture.root().join("provider-blobs-local");
    check_installation(&fixture.settings, fixture.root(), Some(&blob)).unwrap();
    blob.durable_retention = true;
    assert!(check_installation(&fixture.settings, fixture.root(), Some(&blob)).is_err());
    assert!(!root.join("DURABLE.json").exists());
    blob.identity.id = "missing".into();
    assert!(check_installation(&fixture.settings, fixture.root(), Some(&blob)).is_err());
    assert!(!fixture.root().join("provider-blobs-missing").exists());
}
