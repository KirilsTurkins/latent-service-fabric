//! Retain one native timer across cancellation, Store destruction and cell reuse.
use super::*;

async fn shared_cell(root: &std::path::Path) -> Fixture {
    let caller = packages::activation_runtime(component::bytes());
    let callee = packages::callee(42);
    let primary = TenantId("tenant-b".into());
    let other = TenantId("tenant-a".into());
    let signers = package::Signers::for_tenant(latent_signing::PROVENANCE_BUILD_TYPE, &primary);
    let program = include_bytes!("component.rs").as_slice();
    let service = include_bytes!("../component.rs").as_slice();
    let uploads = [
        (&primary, &caller, program),
        (&primary, &callee, service),
        (&other, &caller, program),
    ]
    .map(|(tenant, bundle, source)| {
        let observation = runtime_observation(bundle, source);
        (
            tenant,
            signers.upload_for_tenant(bundle, &observation, tenant),
        )
    });
    let catalog = package::catalog(root, signers.policy, Some(packages::budget().memory_bytes));
    for (tenant, upload) in uploads {
        catalog
            .admit_package(tenant, upload, &mut |_| Ok(()))
            .await
            .unwrap();
    }
    Fixture::with_two_tenant_activation_runtime((catalog, caller, callee), limits(), 5000).await
}

fn memory(f: &Fixture) -> [u64; 4] {
    f.broker
        .inspect_node_usage()
        .unwrap()
        .retired_memory
        .unwrap()
}

#[tokio::test]
async fn late_native_timer_keeps_original_charge_and_cannot_complete_another_tenant() {
    let root = tempfile::tempdir().unwrap();
    let f = shared_cell(root.path()).await;
    let other = TenantId("tenant-a".into());
    let request = |name, mode| {
        let mut call = f.request(name, mode);
        call.target.tenant = other.clone();
        call.principal.tenant = Some(other.clone());
        call
    };
    assert_eq!(
        value(f.manager.start(request("foreign-warm", 0)).unwrap().await),
        42
    );
    f.idle().await;
    let [registered, released, reserved, confirmed] = memory(&f);
    assert_eq!((registered, released), (1, 1));
    f.read_wait.hold_next_timer();
    let id = ActivationId("original-sleep".into());
    let mut first = Box::pin(f.manager.start(f.request(&id.0, 8)).unwrap());
    pending_timer(first.as_mut(), &f).await;
    f.assert_single_cell_occupied_without_queue();
    f.manager
        .cancel_for(&TenantId("tenant-b".into()), &id, "stop-original")
        .unwrap();
    assert_eq!(failure(first.await).code, PlatformErrorCode::Cancelled);
    f.idle().await;
    let mut sleep = f.read_wait.take_timer();
    assert_eq!(memory(&f), [2, 1, reserved, confirmed]);

    let next = ActivationId("foreign-sleep".into());
    let mut second = Box::pin(f.manager.start(request(&next.0, 11)).unwrap());
    pending_timer(second.as_mut(), &f).await;
    let stores = f.backend.resource_snapshot().stores_created;
    tokio::time::timeout(Duration::from_secs(2), &mut sleep)
        .await
        .expect("the original node sleep must complete after its Store is gone");
    assert_eq!(memory(&f), [2, 1, reserved, confirmed]);
    drop(sleep);
    let [sessions, released, new_reserved, new_confirmed] = memory(&f);
    assert_eq!((sessions, released), (2, 2));
    assert!(new_reserved > reserved && new_confirmed > confirmed);
    // Re-poll the new Store after the stale wake and actual native release.
    pending_timer(second.as_mut(), &f).await;
    f.assert_single_cell_occupied_without_queue();
    assert_eq!(f.backend.resource_snapshot().stores_created, stores);
    f.manager.cancel_for(&other, &next, "stop-foreign").unwrap();
    assert_eq!(failure(second.await).code, PlatformErrorCode::Cancelled);
    f.idle().await;
    assert_eq!(
        value(
            f.manager
                .start(request("fresh-after-late", 0))
                .unwrap()
                .await
        ),
        42
    );
    f.idle().await;
    assert_eq!(&memory(&f)[..2], &[4, 4]);
}
