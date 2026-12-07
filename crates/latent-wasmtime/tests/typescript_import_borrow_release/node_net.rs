//! A second closed programme inside the existing signed stream owner/harness.
use super::*;

const MAIN: &[u8] = include_bytes!("../../../../sdk/typescript-guest/probes/node-net/main.ts");
const WIT: &[u8] = include_bytes!("../../../../sdk/typescript-guest/probes/node-net/world.wit");
const CONTRACT: &str = "tenant-a:typescript-node-net/api@1.0.0";
const REFERENCE_PROFILE: &str = "node-net-reference-t32-q32-n128-v1";

async fn configured_socket(
    root: &Path,
    port: u16,
    source: &[u8],
) -> (Fixture, latent_core::ResourceBudget, Value) {
    let prepared =
        std::path::PathBuf::from(std::env::var_os("LSF_TYPESCRIPT_BORROW_FIXTURE").unwrap());
    assert_eq!(
        read(&prepared.join("project/src/main.ts"), 256 * 1024),
        source
    );
    assert_eq!(
        read(&prepared.join("project/wit/world.wit"), 256 * 1024),
        WIT
    );
    let artifact = prepared.join("typescript-node-net-service");
    let observed = package::observation("typescript-node-net-service");
    assert_eq!(
        observed.build_type,
        latent_signing::TYPESCRIPT_CAPSULE_BUILD_TYPE
    );
    let caller = package::bundle(&artifact);
    assert_eq!(
        caller.blob("component.wasm").unwrap(),
        read(&artifact.join("component.wasm"), 64 * 1024 * 1024)
    );
    assert_eq!(
        caller.blob("typescript-net-selection.json").unwrap(),
        read(&artifact.join("typescript-net-selection.json"), 65536)
    );
    let selected: Value =
        serde_json::from_slice(caller.blob("typescript-net-selection.json").unwrap()).unwrap();
    assert_eq!(selected["profile"], "lsf-node-net-tcp-v1");
    assert_eq!(selected["qualification"], "unknown");
    assert_eq!(selected["automaticCloseDrain"], true);
    assert_eq!(selected["closeDrain"], "accepted-terminal-intent-only-v1");
    assert_eq!(selected["maximumRootCloseWaiters"], 1);
    assert_eq!(selected["pausedEndRead"], "one-window-until-resume");
    assert_eq!(selected["maximumTransferWindowBytes"], 16 * 1024);
    assert_eq!(selected["maximumPendingIteratorRequests"], 16);
    assert_eq!(selected["maximumPipeRegistrations"], 16);
    assert_eq!(selected["maximumDecoderCarryBytes"], 3);
    assert_eq!(
        selected["readEncodings"],
        json!([
            "ascii",
            "base64",
            "base64url",
            "hex",
            "latin1",
            "utf16le",
            "utf8"
        ])
    );
    let callee = packages::callee(42);
    let signers = package::Signers::typescript_with_echo_fixture();
    let tenant = TenantId("tenant-a".into());
    let caller_manifest: Value =
        serde_json::from_slice(caller.blob("capsule.json").unwrap()).unwrap();
    assert_eq!(
        caller_manifest["metadata"]["tenant"].as_str(),
        Some(tenant.0.as_str())
    );
    let caller_upload = signers.upload_for_tenant(&caller, &observed, &tenant);
    let mut callee_observation = provenance::observation();
    callee_observation.source.repository =
        "https://github.com/KirilsTurkins/latent-service-fabric".into();
    callee_observation.component_digest = packages::release(&callee).0;
    callee_observation.component_size = callee.blob("component.wasm").unwrap().len() as u64;
    let callee_upload = signers.upload_for_tenant(&callee, &callee_observation, &tenant);
    let release = packages::release(&caller);
    let catalog = package::catalog(root, signers.policy, Some(128 * 1024 * 1024));
    for upload in [caller_upload, callee_upload] {
        catalog
            .admit_package(&tenant, upload, &mut |_| Ok(()))
            .await
            .unwrap();
    }
    // Separate operator funding, not a repair/relabel of either failed profile.
    let limits = latent_core::activation_runtime::RuntimeLimits {
        tasks: 32,
        executors: 2,
        queued_work: 32,
        waits: 8,
        timers: 8,
        results: 8,
        native_owners: 128,
    };
    let f = Fixture::with_runtime_outbound_streams_and_numeric_trap_observation(
        (catalog, caller, callee),
        limits,
        configuration(port),
    )
    .await;
    let publication = f
        .catalog
        .execution_eligibility_selected(&release, None)
        .unwrap()
        .unwrap()
        .publication()
        .clone();
    let mut key = f.backend.preparation_key(&release).unwrap();
    key.publication = Some(publication.clone());
    let ready = tokio::time::timeout(
        Duration::from_secs(600),
        f.backend
            .prepare_ready_from_repository(f.catalog.clone(), key),
    )
    .await
    .unwrap()
    .unwrap();
    let profile = f.engine_profile();
    let configured_limits = &profile.configuration["activation-runtime-limits"];
    assert_eq!(configured_limits, &format!("{limits:?}"));
    assert_eq!(
        profile.configuration["activation-runtime-profile"],
        latent_core::activation_runtime::PROFILE
    );
    let descriptor = ready.descriptor();
    let actual_key = &descriptor.key;
    assert_eq!(actual_key.release, release);
    assert_eq!(actual_key.publication.as_ref(), Some(&publication));
    assert_eq!(
        actual_key.engine_configuration_digest,
        profile.configuration["configuration-digest"]
    );
    assert_eq!(actual_key.engine_version, profile.wasmtime_version);
    assert_eq!(actual_key.target_triple, profile.target_triple);
    assert_eq!(actual_key.cpu_feature_set, profile.cpu_feature_set);
    assert_eq!(descriptor.backend, profile.id);
    let reference = json!({
        "name":REFERENCE_PROFILE,
        "runtimeLimits":{"tasks":limits.tasks,"executors":limits.executors,"queuedWork":limits.queued_work,
            "waits":limits.waits,"timers":limits.timers,"results":limits.results,"native":limits.native_owners},
        "activationRuntimeProfile":profile.configuration["activation-runtime-profile"],
        "runtimeLimitsConfiguration":configured_limits,
        "preparation":{"backend":descriptor.backend,"release":actual_key.release.0,
            "publication":actual_key.publication.as_ref().unwrap().as_str(),
            "componentDigest":descriptor.metadata["component-digest"],
            "engineConfigurationDigest":actual_key.engine_configuration_digest,
            "engineVersion":actual_key.engine_version,"targetTriple":actual_key.target_triple,
            "cpuFeatureSet":actual_key.cpu_feature_set}
    });
    drop(f.backend.materialize_ready(ready).unwrap());
    f.idle().await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 0);
    let budget = f
        .catalog
        .fetch(&release)
        .await
        .unwrap()
        .manifest
        .execution
        .resource_budget_ceiling;
    (f, budget, reference)
}

pub(super) async fn run() {
    let listener = Arc::new(TcpListener::bind("127.0.0.1:0").await.unwrap());
    let alternate = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let denied_port = alternate.local_addr().unwrap().port();
    let directory = tempfile::tempdir().unwrap();
    let (mut f, budget, reference) = configured_socket(directory.path(), port, MAIN).await;
    let observer = f.backend.arm_development_trap_observation().unwrap();
    for (index, (mode, label)) in [
        (0, "node-net-echo"),
        (1, "node-net-sibling"),
        (2, "node-net-denied"),
        (3, "node-net-destroy"),
        (4, "node-net-unclosed"),
        (0, "node-net-fresh"),
        (5, "node-net-published-granted"),
        (6, "node-net-published-denied"),
    ]
    .into_iter()
    .enumerate()
    {
        let before = observer.snapshot().unwrap();
        let mut request = f.request(label, mode);
        request.target.contract = ContractId(CONTRACT.into());
        request.input = serde_json::to_vec(&json!([
            mode,
            if matches!(mode, 2 | 6) {
                denied_port
            } else {
                port
            }
        ]))
        .unwrap();
        // The normal package's actual lower grant, not the generic fixture10b ceiling.
        request.budget = budget.clone();
        assert_eq!(request.budget.cpu_fuel, 1_000_000_000);
        assert_eq!(request.budget.memory_bytes, 128 * 1024 * 1024);
        assert_eq!(request.budget.wall_time_limit_millis, Some(120_000));
        assert_eq!(request.budget.outbound_requests, 8);
        assert_eq!(request.budget.child_calls, 0);
        assert_eq!(request.budget.log_bytes, 0);
        assert_eq!(request.budget.effect_count, 0);
        let granted = request.budget.clone();
        let (entered_tx, entered_rx) = oneshot::channel();
        let (permit_tx, permit_rx) = oneshot::channel();
        let (closed_tx, mut closed_rx) = oneshot::channel();
        let (release_tx, release_rx) = oneshot::channel();
        let peer_listener = Arc::clone(&listener);
        let peer = tokio::spawn(async move {
            if matches!(mode, 2 | 6) {
                return;
            }
            let (mut primary, _) = peer_listener.accept().await.unwrap();
            if mode == 5 {
                // The published client uses ordinary end(), not destroy().
                // Require actual FIN; the old destroy helper also accepts RST.
                let mut byte = [0_u8; 1];
                assert_eq!(
                    tokio::time::timeout(Duration::from_secs(2), primary.read(&mut byte))
                        .await
                        .unwrap()
                        .unwrap(),
                    0,
                    "published client did not send a real FIN"
                );
                entered_tx.send(()).unwrap();
                release_rx.await.unwrap();
                primary.shutdown().await.unwrap();
                return;
            }
            if mode == 0 {
                expect_bytes(&mut primary, b"q").await;
                eof(&mut primary).await;
                primary.write_all(b"q").await.unwrap();
                primary.shutdown().await.unwrap();
                return;
            }
            let (mut control, _) = peer_listener.accept().await.unwrap();
            entered_tx.send(()).unwrap();
            permit_rx.await.unwrap();
            control.write_all(b"p").await.unwrap();
            if mode == 1 {
                expect_bytes(&mut primary, b"s").await;
                eof(&mut primary).await;
                eof(&mut control).await;
            } else if mode == 3 {
                eof(&mut primary).await;
                expect_bytes(&mut control, b"a").await;
                eof(&mut control).await;
            } else {
                eof(&mut control).await;
                closed_tx.send(()).unwrap();
                release_rx.await.unwrap();
                // Real release only after terminal observation/retained-owner sample.
                let _ = primary.write_all(b"p").await;
                drop(primary);
            }
        });
        let mut held_owner = None;
        let mut accepted_close_before_eof = None;
        let mut control_peer_eof = false;
        let mut primary_released_after_observation = false;
        let mut invocation = Box::pin(f.manager.start(request).unwrap());
        let receipt = if mode == 5 {
            marker(&mut invocation, entered_rx, "published-client-real-fin").await;
            read_admitted(
                &f,
                &mut invocation,
                1,
                32768,
                "published-client-original-read-before-eof",
            )
            .await;
            // Poll the actual invocation once while the peer still withholds
            // EOF. A timer/delay cannot stand in for this Pending witness.
            std::future::poll_fn(|context| match invocation.as_mut().poll(context) {
                std::task::Poll::Ready(receipt) => panic!(
                    "published root completed before peer EOF: {:?}",
                    receipt.outcome
                ),
                std::task::Poll::Pending => std::task::Poll::Ready(()),
            })
            .await;
            let held = sample(&f, "published-client-accepted-close-before-eof");
            for field in [
                "owners",
                "connections",
                "pendingOperations",
                "retainedChunks",
            ] {
                assert_eq!(held["stream"][field], 1, "held original stream {field}");
            }
            for field in ["poolConnections", "liveStores", "activeActivations"] {
                assert_eq!(held[field], 1, "held original root {field}");
            }
            assert_eq!(held["io"]["calls"], 1);
            assert_eq!(held["io"]["streams"], 1);
            assert_eq!(held["io"]["stagedBytes"], 32768);
            assert_eq!(held["io"]["buffers"], 2);
            accepted_close_before_eof = Some(held);
            release_tx.send(()).unwrap();
            invocation.await
        } else if mode == 0 || matches!(mode, 2 | 6) {
            invocation.await
        } else {
            marker(&mut invocation, entered_rx, "node-net-two-real-connections").await;
            read_admitted(
                &f,
                &mut invocation,
                2,
                65536,
                "node-net-two-real-read-barrier",
            )
            .await;
            // Original two admitted reads and owners exist BEFORE any peer
            // permission, application completion, or root teardown.
            held_owner = Some(sample(&f, "node-net-before-peer-permit"));
            permit_tx.send(()).unwrap();
            if mode != 4 {
                invocation.await
            } else {
                let early = tokio::select! {
                    value = &mut closed_rx => {value.unwrap();None},
                    value = invocation.as_mut() => {
                        tokio::time::timeout(Duration::from_millis(500), closed_rx).await.unwrap().unwrap();Some(value)
                    }
                };
                control_peer_eof = true;
                let completed = match early {
                    Some(value) => Some(value),
                    None => tokio::time::timeout(Duration::from_millis(150), invocation.as_mut())
                        .await
                        .ok(),
                };
                let retained = f
                    .streams
                    .as_ref()
                    .unwrap()
                    .lifecycle
                    .status()
                    .unwrap()
                    .usage
                    .owners
                    > 0
                    || f.streams.as_ref().unwrap().io.snapshot()
                        != latent_capabilities::broker::io::IoSnapshot::default();
                assert!(
                    completed.is_some() || retained,
                    "pending original work cannot lose all real owners"
                );
                sample(
                    &f,
                    if retained {
                        "node-net-unclosed-owners-retained"
                    } else {
                        "node-net-unclosed-owners-retired"
                    },
                );
                release_tx.send(()).unwrap();
                primary_released_after_observation = true;
                match completed {
                    Some(value) => value,
                    None => tokio::time::timeout(Duration::from_secs(3), invocation.as_mut())
                        .await
                        .unwrap(),
                }
            }
        };
        peer.await.unwrap();
        if matches!(mode, 1 | 3) {
            control_peer_eof = true;
        }
        let diagnostic = observer.snapshot().unwrap();
        if diagnostic.observed_errors != 0 || diagnostic.borrow_admission_refusal.is_some() {
            let raw = serde_json::to_string(&diagnostic).unwrap();
            assert!(raw.len() <= 8192);
            println!("TYPESCRIPT_NODE_NET_ORIGINAL_ERROR {raw}");
        }
        if diagnostic.borrow_admission_refusal.is_some() {
            // Failure-only projection of existing receipt/provider facts. This
            // does not identify the denied native operation or qualify a case.
            let original = match &receipt.outcome {
                ActivationOutcome::Failed {
                    error, consumption, ..
                } => json!({
                    "status":"failed","publicCode":error.code.wire_code(),
                    "outboundRequests":consumption.outbound_requests,
                    "cpuFuel":consumption.cpu_fuel,"peakMemoryBytes":consumption.peak_memory_bytes}),
                ActivationOutcome::Succeeded(success) => json!({
                    "status":"succeeded","outboundRequests":success.consumption.outbound_requests,
                    "cpuFuel":success.consumption.cpu_fuel,"peakMemoryBytes":success.consumption.peak_memory_bytes}),
                _ => json!({"status":"other"}),
            };
            let raw = serde_json::to_string(&json!({"case":label,"mode":mode,"index":index,
                "originalReceipt":original,"postRoot":sample(&f,"node-net-refusal-post-root")}))
            .unwrap();
            assert!(raw.len() <= 8192);
            println!("TYPESCRIPT_NODE_NET_REFUSAL_CONTEXT {raw}");
        }
        // A quota refusal must not masquerade as the deliberately unclosed root.
        assert!(
            diagnostic.borrow_admission_refusal.is_none(),
            "actual first original admission failure"
        );
        let (status, used, public_code, public_trap) = match receipt.outcome {
            ActivationOutcome::Succeeded(success) => {
                let expected = match mode {
                    0 => "node-net:echo:pass",
                    1 => "node-net:sibling:pass",
                    2 => "node-net:denied:EACCES",
                    3 => "node-net:destroy:pass",
                    5 => "node-net:published:true",
                    6 => "node-net:published:false",
                    _ => panic!("unclosed root escaped"),
                };
                assert_eq!(
                    serde_json::from_slice::<Vec<String>>(&success.output).unwrap(),
                    [expected]
                );
                assert_eq!(diagnostic.observed_errors, before.observed_errors);
                ("succeeded", success.consumption, "none".to_owned(), None)
            }
            ActivationOutcome::Failed {
                error, consumption, ..
            } => {
                assert_eq!(mode, 4);
                assert_eq!(error.code, PlatformErrorCode::GuestTrap);
                let public_trap = public_unknown_failure(&error);
                println!(
                    "TYPESCRIPT_NODE_NET_FAILURE {}",
                    json!({"case":label,"code":error.code.wire_code(),"trap":public_trap})
                );
                // Original JS text is intentionally erased at the public
                // error boundary. Observe cleanup failure with the required
                // source-bound owner/protocol/paired-positive/fresh conditions;
                // do not claim that this identifies the throwing instruction.
                assert!(held_owner.is_some());
                assert!(control_peer_eof && primary_released_after_observation);
                (
                    "failed-with-unclosed-stream-owners",
                    consumption,
                    error.code.wire_code().to_owned(),
                    Some(public_trap),
                )
            }
            other => panic!("unexpected actual outcome: {other:?}"),
        };
        assert!(used.outbound_requests <= 8);
        if mode == 5 {
            assert_eq!(used.outbound_requests, 1);
        } else if mode == 6 {
            assert_eq!(used.outbound_requests, 0);
        }
        assert!(used.cpu_fuel <= granted.cpu_fuel);
        assert!(used.peak_memory_bytes <= granted.memory_bytes);
        assert_eq!(used.child_calls, 0);
        assert_eq!(used.log_bytes, 0);
        assert_eq!(used.effect_count, 0);
        assert!(
            tokio::time::timeout(Duration::from_millis(50), alternate.accept())
                .await
                .is_err(),
            "denied endpoint had actual contact"
        );
        idle(&f, label).await;
        let post_root = sample(&f, "node-net-post-root-idle");
        println!(
            "TYPESCRIPT_NODE_NET_CASE {}",
            json!({"case":label,"mode":mode,"index":index,"status":status,
            "outboundRequests":used.outbound_requests,"cpuFuel":used.cpu_fuel,"peakMemoryBytes":used.peak_memory_bytes,
            "grantFuel":granted.cpu_fuel,"grantMemoryBytes":granted.memory_bytes,"grantWallTimeMillis":granted.wall_time_limit_millis,
            "outboundCeiling":8,"referenceProfile":reference,"sameBackend":true,"kernelRetirementQualified":false,"publicErrorCode":public_code,"publicTrap":public_trap,
            "heldOwnerBeforePermit":held_owner,"controlPeerEOF":control_peer_eof,"recordedAdmissionRefusal":diagnostic.borrow_admission_refusal.is_some(),
            "acceptedCloseBeforeEOF":accepted_close_before_eof,
            "primaryReleasedAfterObservation":primary_released_after_observation,"postRoot":post_root,
            "originalFailureCause":if mode==4 {"unknown"} else {"not-applicable"},
            "guardAttribution":if mode==4 {"source-only"} else {"not-applicable"}})
        );
    }
    assert_eq!(f.backend.resource_snapshot().stores_created, 8);
    let paused = held_paused_payload(&f, &listener, &budget).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 9);
    println!("TYPESCRIPT_NODE_NET_PAUSED_PAYLOAD {paused}");
    let pressure = shared_write_budget(&f, &listener, &budget).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 10);
    println!("TYPESCRIPT_NODE_NET_SHARED_WRITE {pressure}");
    let addresses = address_literals(&f, &listener, &budget).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 11);
    println!("TYPESCRIPT_NODE_NET_ADDRESS_LITERALS {addresses}");
    let terminal = terminal_write(&f, &listener, &budget, 10).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 12);
    println!("TYPESCRIPT_NODE_NET_TERMINAL_WRITE {terminal}");
    let read = read_exchange(&f, &listener, &budget, 11).await;
    let early = read_exchange(&f, &listener, &budget, 12).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 14);
    println!(
        "TYPESCRIPT_NODE_NET_ASYNC_ITERATION {}",
        json!({"readToEnd":read,"earlyReturn":early})
    );
    let events = read_exchange(&f, &listener, &budget, 13).await;
    let strings = read_exchange(&f, &listener, &budget, 14).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 16);
    println!(
        "TYPESCRIPT_NODE_NET_ENCODED_READ {}",
        json!({"events":events,"iterator":strings})
    );
    drop(observer);
    f.streams.take().unwrap().shutdown().await;
    println!(
        "TYPESCRIPT_NODE_NET_COMPLETE {}",
        json!({"cases":8,"guestComponents":1,"gateComponent":false,"wholeAC7":false,"wholeCostQualification":false,"productionEnablement":false,"referenceProfile":reference})
    );
}

// The peer releases the control byte only after the first read window leaves
// the native provider. The guest checks bytesRead while its primary socket
// still has no data listener, then resumes and receives that exact payload.
async fn held_paused_payload(
    f: &Fixture,
    listener: &TcpListener,
    budget: &latent_core::ResourceBudget,
) -> Value {
    let mut request = f.request("node-net-paused-payload", 7);
    request.target.contract = ContractId(CONTRACT.into());
    request.input = serde_json::to_vec(&json!([7, listener.local_addr().unwrap().port()])).unwrap();
    request.budget = budget.clone();
    let mut invocation = Box::pin(f.manager.start(request).unwrap());
    let (both_tx, both_rx) = oneshot::channel();
    let (write_tx, write_rx) = oneshot::channel();
    let (resume_tx, resume_rx) = oneshot::channel();
    let peer = async {
        let (mut primary, _) = listener.accept().await.unwrap();
        let (mut control, _) = listener.accept().await.unwrap();
        let mut byte = [0; 1];
        assert_eq!(primary.read(&mut byte).await.unwrap(), 0, "expected FIN");
        both_tx.send(()).unwrap();
        write_rx.await.unwrap();
        primary.write_all(b"Q").await.unwrap();
        primary.shutdown().await.unwrap();
        resume_rx.await.unwrap();
        control.write_all(b"r").await.unwrap();
        eof(&mut control).await;
    };
    let host = async {
        marker(&mut invocation, both_rx, "paused-payload-real-fin").await;
        read_admitted(f, &mut invocation, 2, 65536, "paused-payload-two-reads").await;
        write_tx.send(()).unwrap();
        let paused = pending_reads(
            f,
            &mut invocation,
            2,
            1,
            32768,
            "paused-payload-before-resume",
        )
        .await;
        resume_tx.send(()).unwrap();
        let receipt = invocation.await;
        let ActivationOutcome::Succeeded(success) = receipt.outcome else {
            panic!(
                "paused data and EOF did not complete: {:?}",
                receipt.outcome
            );
        };
        assert_eq!(
            serde_json::from_slice::<Vec<String>>(&success.output).unwrap(),
            ["node-net:paused-payload:pass"]
        );
        let used = success.consumption;
        assert_eq!(used.outbound_requests, 2);
        assert!(used.cpu_fuel <= budget.cpu_fuel && used.peak_memory_bytes <= budget.memory_bytes);
        assert_eq!(
            (used.child_calls, used.log_bytes, used.effect_count),
            (0, 0, 0)
        );
        idle(f, "paused-payload-idle").await;
        json!({"case":"node-net-paused-payload","guestResult":"node-net:paused-payload:pass",
            "beforeResume":paused,"outboundRequests":used.outbound_requests,"cpuFuel":used.cpu_fuel,
            "peakMemoryBytes":used.peak_memory_bytes,"postRoot":sample(f,"paused-payload-post-root")})
    };
    let ((), result) = tokio::time::timeout(
        Duration::from_millis(budget.wall_time_limit_millis.unwrap()),
        async { tokio::join!(peer, host) },
    )
    .await
    .expect("paused socket did not finish under the original root deadline");
    result
}

// Only the two authenticated loopback streams can supply these observations.
async fn shared_write_budget(
    f: &Fixture,
    listener: &TcpListener,
    budget: &latent_core::ResourceBudget,
) -> Value {
    let mut request = f.request("node-net-shared-write-budget", 8);
    request.target.contract = ContractId(CONTRACT.into());
    request.input = serde_json::to_vec(&json!([8, listener.local_addr().unwrap().port()])).unwrap();
    request.budget = budget.clone();
    let invocation = f.manager.start(request).unwrap();
    let peer = async {
        let (mut primary, _) = listener.accept().await.unwrap();
        let (mut sibling, _) = listener.accept().await.unwrap();
        let mut payload = vec![0; 65535];
        primary.read_exact(&mut payload).await.unwrap();
        assert!(payload.iter().all(|byte| *byte == 90));
        let mut byte = [0; 1];
        sibling.read_exact(&mut byte).await.unwrap();
        assert_eq!(byte, *b"a");
        // A user-requested destroy may deliver FIN or reset after the write callback.
        eof(&mut primary).await;
        eof(&mut sibling).await;
    };
    let host = async {
        let receipt = invocation.await;
        let ActivationOutcome::Succeeded(success) = receipt.outcome else {
            panic!(
                "shared write budget did not complete: {:?}",
                receipt.outcome
            );
        };
        assert_eq!(
            serde_json::from_slice::<Vec<String>>(&success.output).unwrap(),
            ["node-net:shared-write-budget:pass"]
        );
        let used = success.consumption;
        assert_eq!(used.outbound_requests, 2);
        assert!(used.cpu_fuel <= budget.cpu_fuel && used.peak_memory_bytes <= budget.memory_bytes);
        assert_eq!(
            (used.child_calls, used.log_bytes, used.effect_count),
            (0, 0, 0)
        );
        idle(f, "shared-write-budget-idle").await;
        json!({"case":"node-net-shared-write-budget","guestResult":"node-net:shared-write-budget:pass",
            "peerBytes":[65535,1],"outboundRequests":used.outbound_requests,"cpuFuel":used.cpu_fuel,
            "peakMemoryBytes":used.peak_memory_bytes,"postRoot":sample(f,"shared-write-budget-post-root")})
    };
    let ((), result) = tokio::time::timeout(
        Duration::from_millis(budget.wall_time_limit_millis.unwrap()),
        async { tokio::join!(peer, host) },
    )
    .await
    .expect("shared write budget exceeded the original deadline");
    result
}

// Read ONLY the node's original, closed public diagnostic projection. Do not
// recover private JS text or reinterpret known resource/stop failures as cleanup.
fn public_unknown_failure(error: &latent_core::PlatformError) -> Value {
    use latent_core::error::GuestTrapKind;
    assert_eq!(
        error.details.len(),
        2,
        "extra/ambiguous original failure diagnostics"
    );
    let mut kinds = error
        .details
        .iter()
        .filter(|d| d.kind == "activation.guest-trap-kind");
    let selected = kinds.next().expect("original public trap kind required");
    assert!(kinds.next().is_none());
    assert!(
        selected
            .fields
            .keys()
            .all(|key| matches!(key.as_str(), "kind" | "phase"))
    );
    let kind = GuestTrapKind::from_wire_name(selected.fields.get("kind").unwrap()).unwrap();
    assert!(
        matches!(
            kind,
            GuestTrapKind::RuntimeError | GuestTrapKind::UnreachableCode
        ),
        "known/non-matching trap classification: {}",
        kind.wire_name()
    );
    let mut classes = error
        .details
        .iter()
        .filter(|d| d.kind == "activation.guest-trap");
    let original = classes.next().expect("original public trap class required");
    assert!(classes.next().is_none());
    let code = original.fields.get("code").unwrap();
    let phase = selected.fields.get("phase").map(String::as_str);
    match kind {
        GuestTrapKind::RuntimeError => {
            assert_eq!(code, "guest-runtime-error");
            assert!(phase.is_none() || phase == Some("call-and-postreturn"));
            assert_eq!(error.message, "guest execution failed");
        }
        GuestTrapKind::UnreachableCode => {
            assert_eq!(code, "guest-trap");
            assert!(phase.is_none());
            assert_eq!(error.message, "guest trapped: unreachable-code");
        }
        _ => unreachable!(),
    }
    json!({"code":code,"kind":kind.wire_name(),"phase":phase,"message":error.message})
}

pub(super) async fn pipes() {
    const SOURCE: &[u8] =
        include_bytes!("../../../../sdk/typescript-guest/probes/node-net/pipe.ts");
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let directory = tempfile::tempdir().unwrap();
    let port = listener.local_addr().unwrap().port();
    let (mut f, budget, reference) = configured_socket(directory.path(), port, SOURCE).await;
    let limited = pipe_fuel_limit(&f, &listener, &budget).await;
    let automatic_end = read_exchange(&f, &listener, &budget, 15).await;
    let detached = read_exchange(&f, &listener, &budget, 16).await;
    let retained = read_exchange(&f, &listener, &budget, 17).await;
    let disposed = read_exchange(&f, &listener, &budget, 18).await;
    let graceful = terminal_write(&f, &listener, &budget, 19).await;
    assert_eq!(f.backend.resource_snapshot().stores_created, 6);
    f.streams.take().unwrap().shutdown().await;
    println!(
        "TYPESCRIPT_NODE_NET_PIPE {}",
        json!({"end":automatic_end,"detach":detached,"retained":retained,"disposed":disposed,
            "gracefulWrites":graceful,"limited":limited,"referenceProfile":reference})
    );
}

async fn pipe_fuel_limit(
    f: &Fixture,
    listener: &TcpListener,
    package_budget: &latent_core::ResourceBudget,
) -> Value {
    let name = "node-net-pipe-limited";
    let mut request = f.request(name, 15);
    request.target.contract = ContractId(CONTRACT.into());
    request.input =
        serde_json::to_vec(&json!([15, listener.local_addr().unwrap().port()])).unwrap();
    request.budget = package_budget.clone();
    assert_eq!(request.budget.cpu_fuel, 2_000_000_000);
    request.budget.cpu_fuel = 1_000_000_000;
    let invocation = f.manager.start(request).unwrap();
    let peer = async {
        let (mut socket, _) = listener.accept().await.unwrap();
        socket.write_all(b"a").await.unwrap();
        let mut received = Vec::new();
        // One optional acknowledgement and one terminal read bound this peer.
        let mut byte = [0];
        match socket.read(&mut byte).await {
            Ok(1) => {
                assert_eq!(&byte, b"n");
                received.push(byte[0]);
                let _ = socket.write_all(b"b").await;
                let _ = socket.shutdown().await;
                eof(&mut socket).await;
            }
            Ok(0) => {}
            Err(error) if error.kind() == std::io::ErrorKind::ConnectionReset => {}
            other => panic!("unexpected pipe peer result: {other:?}"),
        }
        received
    };
    let (receipt, received) = tokio::time::timeout(
        Duration::from_millis(package_budget.wall_time_limit_millis.unwrap()),
        async { tokio::join!(invocation, peer) },
    )
    .await
    .expect("limited pipe must retire under its original deadline");
    let ActivationOutcome::Failed {
        error, consumption, ..
    } = receipt.outcome
    else {
        panic!("lower-fuel pipe did not exhaust its request");
    };
    assert_eq!(error.code, PlatformErrorCode::ResourceExhausted);
    assert!(error.details.iter().any(|d| {
        d.kind == "activation.fuel-exhausted"
            && d.fields
                .get("dimension")
                .is_some_and(|value| value == "cpu-fuel")
    }));
    assert_eq!(consumption.cpu_fuel, 1_000_000_000);
    assert_eq!(consumption.outbound_requests, 1);
    idle(f, name).await;
    json!({"dimension":"cpu-fuel","cpuFuel":consumption.cpu_fuel,
        "peakMemoryBytes":consumption.peak_memory_bytes,"outboundRequests":consumption.outbound_requests,
        "peerConnections":1,"peerBytes":received,"postRoot":sample(f,name)})
}

async fn read_exchange(
    f: &Fixture,
    listener: &TcpListener,
    budget: &latent_core::ResourceBudget,
    mode: u32,
) -> Value {
    let (name, expected) = match mode {
        11 => ("node-net-iterator-eof", "node-net:async-iteration:eof"),
        12 => ("node-net-iterator-break", "node-net:async-iteration:break"),
        13 => ("node-net-text-events", "node-net:text:events"),
        14 => ("node-net-text-iterator", "node-net:text:iterator"),
        15 => ("node-net-pipe-end", "node-net:pipe:end"),
        16 => ("node-net-pipe-detach", "node-net:pipe:detach"),
        17 => ("node-net-retained-iterator", "node-net:iterator:retained"),
        18 => ("node-net-disposed-iterator", "node-net:iterator:disposed"),
        _ => unreachable!("unknown read exchange"),
    };
    let mut request = f.request(name, mode);
    request.target.contract = ContractId(CONTRACT.into());
    request.input =
        serde_json::to_vec(&json!([mode, listener.local_addr().unwrap().port()])).unwrap();
    request.budget = budget.clone();
    let invocation = f.manager.start(request).unwrap();
    let checked = async {
        let receipt = invocation.await;
        let ActivationOutcome::Succeeded(success) = receipt.outcome else {
            panic!("{name} failed: {:?}", receipt.outcome);
        };
        success
    };
    let peer = async {
        let (mut socket, _) = listener.accept().await.unwrap();
        if matches!(mode, 12 | 18) {
            socket.write_all(b"x").await.unwrap();
            eof(&mut socket).await;
            None
        } else {
            let (first, last): (&[u8], &[u8]) = if matches!(mode, 11 | 15..=17) {
                (b"a", b"b")
            } else {
                (b"A\xe2", b"\x82\xac\xf0\x9f\x98\x80\xe2\x82")
            };
            socket.write_all(first).await.unwrap();
            let mut acknowledgement = [0];
            socket.read_exact(&mut acknowledgement).await.unwrap();
            assert_eq!(&acknowledgement, b"n");
            socket.write_all(last).await.unwrap();
            socket.shutdown().await.unwrap();
            eof(&mut socket).await;
            Some(acknowledgement[0])
        }
    };
    let (success, acknowledgement) = tokio::time::timeout(
        Duration::from_millis(budget.wall_time_limit_millis.unwrap()),
        async { tokio::join!(checked, peer) },
    )
    .await
    .unwrap_or_else(|_| panic!("{name} exceeded its original deadline"));
    assert_eq!(
        serde_json::from_slice::<Vec<String>>(&success.output).unwrap(),
        [expected]
    );
    let used = success.consumption;
    assert_eq!(used.outbound_requests, 1);
    assert!(used.cpu_fuel > 0 && used.cpu_fuel <= budget.cpu_fuel);
    assert!(used.peak_memory_bytes > 0 && used.peak_memory_bytes <= budget.memory_bytes);
    assert_eq!(
        (used.child_calls, used.log_bytes, used.effect_count),
        (0, 0, 0)
    );
    assert!(
        tokio::time::timeout(Duration::from_millis(50), listener.accept())
            .await
            .is_err()
    );
    idle(f, name).await;
    json!({"case":name,"guestResult":expected,"outboundRequests":used.outbound_requests,
        "peerConnections":1,"acknowledgement":acknowledgement,"cpuFuel":used.cpu_fuel,
        "peakMemoryBytes":used.peak_memory_bytes,"postRoot":sample(f,name)})
}

async fn terminal_write(
    f: &Fixture,
    listener: &TcpListener,
    budget: &latent_core::ResourceBudget,
    mode: u32,
) -> Value {
    let (name, expected, bytes): (_, _, &[u8]) = match mode {
        10 => (
            "node-net-terminal-write-budget",
            "node-net:terminal-write-budget:pass",
            b"",
        ),
        19 => (
            "node-net-graceful-writes",
            "node-net:graceful-writes:pass",
            b"first-second",
        ),
        _ => unreachable!("unknown terminal write mode"),
    };
    let mut request = f.request(name, mode);
    request.target.contract = ContractId(CONTRACT.into());
    request.input =
        serde_json::to_vec(&json!([mode, listener.local_addr().unwrap().port()])).unwrap();
    request.budget = budget.clone();
    let invocation = f.manager.start(request).unwrap();
    let peer = async {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut received = vec![0; bytes.len()];
        socket.read_exact(&mut received).await.unwrap();
        assert_eq!(received, bytes);
        eof(&mut socket).await;
        received.len()
    };
    let (receipt, peer_bytes) = tokio::time::timeout(
        Duration::from_millis(budget.wall_time_limit_millis.unwrap()),
        async { tokio::join!(invocation, peer) },
    )
    .await
    .expect("terminal write callbacks exceeded the original deadline");
    let ActivationOutcome::Succeeded(success) = receipt.outcome else {
        panic!("terminal write callbacks failed: {:?}", receipt.outcome);
    };
    assert_eq!(
        serde_json::from_slice::<Vec<String>>(&success.output).unwrap(),
        [expected]
    );
    let used = success.consumption;
    assert_eq!(used.outbound_requests, 1);
    assert!(used.cpu_fuel > 0 && used.cpu_fuel <= budget.cpu_fuel);
    assert!(used.peak_memory_bytes > 0 && used.peak_memory_bytes <= budget.memory_bytes);
    assert_eq!(
        (used.child_calls, used.log_bytes, used.effect_count),
        (0, 0, 0)
    );
    assert!(
        tokio::time::timeout(Duration::from_millis(50), listener.accept())
            .await
            .is_err()
    );
    idle(f, name).await;
    json!({"case":name,"guestResult":expected,
        "outboundRequests":used.outbound_requests,"peerConnections":1,"peerBytes":peer_bytes,"cpuFuel":used.cpu_fuel,
        "peakMemoryBytes":used.peak_memory_bytes,"postRoot":sample(f,name)})
}

async fn address_literals(
    f: &Fixture,
    listener: &TcpListener,
    budget: &latent_core::ResourceBudget,
) -> Value {
    let mut request = f.request("node-net-address-literals", 9);
    request.target.contract = ContractId(CONTRACT.into());
    request.input = serde_json::to_vec(&json!([9, listener.local_addr().unwrap().port()])).unwrap();
    request.budget = budget.clone();
    let receipt = f.manager.start(request).unwrap().await;
    let ActivationOutcome::Succeeded(success) = receipt.outcome else {
        panic!("address queries failed: {:?}", receipt.outcome);
    };
    assert_eq!(
        serde_json::from_slice::<Vec<String>>(&success.output).unwrap(),
        ["node-net:address-literals:12"]
    );
    let used = success.consumption;
    assert_eq!(used.outbound_requests, 0);
    assert!(used.cpu_fuel > 0 && used.cpu_fuel <= budget.cpu_fuel);
    assert!(used.peak_memory_bytes > 0 && used.peak_memory_bytes <= budget.memory_bytes);
    assert!(
        tokio::time::timeout(Duration::from_millis(50), listener.accept())
            .await
            .is_err()
    );
    idle(f, "address-literals-idle").await;
    json!({"case":"node-net-address-literals","guestResult":"node-net:address-literals:12",
        "outboundRequests":used.outbound_requests,"peerConnections":0,"cpuFuel":used.cpu_fuel,
        "peakMemoryBytes":used.peak_memory_bytes,"postRoot":sample(f,"address-literals-post-root")})
}
