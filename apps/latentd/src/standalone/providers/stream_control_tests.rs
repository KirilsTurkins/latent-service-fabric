use crate::config::{NodeConfig, NodeSettings, StreamReloadGuard};
use crate::standalone::{RuntimeThreads, StandaloneNode};
use latent_core::PlatformErrorCode;
use serde_json::{json, Value};
use std::{fs, os::unix::fs::PermissionsExt, path::PathBuf, time::Duration};
use tempfile::TempDir;
use tokio::runtime::{Builder, Runtime};

#[path = "stream_control_physical.rs"]
mod physical;

struct Fixture {
    _directory: TempDir,
    path: PathBuf,
    document: Value,
    listener: std::net::TcpListener,
    guard: StreamReloadGuard,
}

impl Fixture {
    fn new() -> Self {
        let directory = TempDir::new().unwrap();
        fs::set_permissions(directory.path(), fs::Permissions::from_mode(0o700)).unwrap();
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let path = directory.path().join("node.json");
        let document = json!({
            "formatVersion":1,"dataDirectory":directory.path().join("data"),
            "nodeId":"stream-control","bind":"127.0.0.1:0",
            "credentials":[{"token":"LSF-PUBLIC-STREAM-CONTROL-TEST-ONLY",
                "subject":"administrator","tenant":"tests","role":"admin"}],
            "budgetProfile":{"mode":"phase3","maximumOutboundRequests":8},
            "audit":{"mode":"durable"},"capabilityPolicies":{"formatVersion":1},
            "providers":{"formatVersion":1,
                "outboundStreams":{"identity":{"id":"streams","tenant":"tests","service":"stream-host","epoch":1},
                    "configuration":{"formatVersion":1,"profile":"lsf-outbound-streams-v1",
                        "destinations":[{"endpoint":{"host":"127.0.0.1","port":listener.local_addr().unwrap().port(),"transport":"tcp"},
                            "addresses":{"networks":["127.0.0.1/32"],"specialAddresses":["127.0.0.1"]},
                            "resolution":{"kind":"static","addresses":["127.0.0.1"]}}],
                        "limits":{"maximumTransferBytes":65536,"idleTimeoutMillis":1000,"absoluteTimeoutMillis":5000}}},
                "bindings":[{"name":"stream-binding","tenant":"tests","consumerService":"guest-stream",
                    "providerService":"stream-host","contract":"latent:network/streams@0.1.0","providerBinding":"streams-installed"}]}
        });
        fs::write(&path, serde_json::to_vec(&document).unwrap()).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        let (config, guard) = NodeConfig::load_with_stream_reload(&path).unwrap();
        config.derive().unwrap();
        Self {
            _directory: directory,
            path,
            document,
            listener,
            guard: guard.unwrap(),
        }
    }

    fn settings(&self) -> NodeSettings {
        NodeConfig::load_with_stream_reload(&self.path)
            .unwrap()
            .0
            .derive()
            .unwrap()
    }

    fn rewrite(&self, document: &Value) {
        fs::write(&self.path, serde_json::to_vec(document).unwrap()).unwrap();
    }

    fn rotate_input(&self, epoch: u64) {
        let mut document = self.document.clone();
        document["providers"]["outboundStreams"]["identity"]["epoch"] = json!(epoch);
        document["providers"]["outboundStreams"]["configuration"]["limits"]
            ["maximumTransferBytes"] = json!(32768);
        self.rewrite(&document);
    }

    fn untouched_peer(&self) {
        assert_eq!(
            self.listener.accept().err().unwrap().kind(),
            std::io::ErrorKind::WouldBlock
        );
    }
}

fn runtimes() -> (Runtime, Runtime) {
    let control = Builder::new_multi_thread()
        .worker_threads(1)
        .max_blocking_threads(4)
        .enable_all()
        .build()
        .unwrap();
    let invocation = Builder::new_multi_thread()
        .worker_threads(1)
        .max_blocking_threads(1)
        .enable_all()
        .build()
        .unwrap();
    (control, invocation)
}

fn clean(node: StandaloneNode, invocation: &Runtime) {
    let report = invocation.block_on(node.shutdown()).unwrap();
    assert!(report.clean);
    let providers = report.providers.unwrap();
    assert!(providers.clean);
    assert_eq!(providers.stream_maintenance_owners, 0);
    assert_eq!(providers.stream_owners, 0);
    assert_eq!(providers.stream_connections, 0);
    assert_eq!(providers.stream_pending_operations, 0);
    assert_eq!(providers.stream_retained_chunks, 0);
}

#[test]
fn protected_reload_publishes_actual_new_reference_and_never_repeats_an_epoch() {
    let fixture = Fixture::new();
    let (control, invocation) = runtimes();
    let mut node = invocation
        .block_on(StandaloneNode::start(
            fixture.settings(),
            control.handle().clone(),
            RuntimeThreads::default(),
        ))
        .unwrap();
    let providers = node.providers.as_ref().unwrap();
    let old = providers.stream_binding_reference.as_ref().unwrap().clone();
    let catalog = providers.stream_catalog.as_ref().unwrap().clone();
    let before = catalog.binding_version().unwrap();
    fixture.rotate_input(2);
    let pools = node.providers.as_ref().unwrap().pools.clone();
    let held = [
        pools.reserve_protocol_metadata(1024 * 1024).unwrap(),
        pools.reserve_protocol_metadata(1024 * 1024).unwrap(),
        pools.reserve_protocol_metadata(1024 * 1024).unwrap(),
    ];
    let charged = pools.snapshot().unwrap();
    // Quota admission precedes even protected-file reopening/JSON allocation.
    fs::set_permissions(&fixture.path, fs::Permissions::from_mode(0o620)).unwrap();
    assert_eq!(
        invocation
            .block_on(node.reload_outbound_streams(&fixture.guard))
            .err()
            .unwrap()
            .code,
        PlatformErrorCode::ResourceExhausted
    );
    assert_eq!(
        pools.snapshot().unwrap().metadata_bytes,
        charged.metadata_bytes
    );
    assert_eq!(catalog.binding_version().unwrap(), before);
    let status = node.outbound_stream_control_status().unwrap();
    assert_eq!(status.configured_generation, 1);
    assert!(!status.stream.current_generation_retired);
    drop(held);
    // Once capacity is available, the actual protected-file error is visible.
    assert_eq!(
        invocation
            .block_on(node.reload_outbound_streams(&fixture.guard))
            .err()
            .unwrap()
            .code,
        PlatformErrorCode::InvalidArgument
    );
    assert_eq!(catalog.binding_version().unwrap(), before);
    assert_eq!(
        node.outbound_stream_control_status()
            .unwrap()
            .configured_generation,
        1
    );
    fs::set_permissions(&fixture.path, fs::Permissions::from_mode(0o600)).unwrap();
    let result = invocation
        .block_on(node.reload_outbound_streams(&fixture.guard))
        .unwrap();
    assert_eq!(result.configured_generation, 2);
    assert_eq!(result.installed_binding_generation, 2);
    assert!(!result.binding_publication_pending);
    assert!(!result.execution_permission);
    assert!(!result.stream.current_generation_retired);
    assert_eq!(result.provider.configuration_epoch, "2");
    assert_ne!(
        result.provider.configuration_digest,
        old.configuration_digest()
    );
    let replacement = node
        .providers
        .as_ref()
        .unwrap()
        .stream_binding_reference
        .as_ref()
        .unwrap();
    assert!(!old.same_installation(replacement));
    let published = catalog.binding_version().unwrap();
    assert_ne!(published, before);
    assert_eq!(
        invocation
            .block_on(node.reload_outbound_streams(&fixture.guard))
            .err()
            .unwrap()
            .code,
        PlatformErrorCode::StateConflict
    );
    assert_eq!(catalog.binding_version().unwrap(), published);
    fixture.untouched_peer();
    clean(node, &invocation);
    fixture.untouched_peer();
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
}

#[test]
#[expect(
    clippy::too_many_lines,
    reason = "the real pending socket, catalog contention and explicit publication share one original owner"
)]
fn catalog_contention_preserves_configured_and_confirmed_generations_until_explicit_publication() {
    use latent_capabilities::broker::network::{OutboundStreamInvoker, StreamConnectRequest};
    use latent_policy::capability::{StreamEndpoint, StreamTransport};
    use std::io::Read;
    let fixture = Fixture::new();
    let (control, invocation) = runtimes();
    let (mut node, artifacts) = physical::node(&fixture, &control, &invocation);
    let endpoint = StreamEndpoint {
        host: "127.0.0.1".into(),
        port: fixture.listener.local_addr().unwrap().port(),
        transport: StreamTransport::Tcp,
    };
    let (session, execution) =
        invocation.block_on(physical::session(&node, &artifacts, endpoint.clone()));
    let session_bytes = session_native_bytes(&execution.budget);
    let owner = node.providers.as_ref().unwrap();
    let lifecycle = owner.streams.as_ref().unwrap().clone();
    let catalog = owner.stream_catalog.as_ref().unwrap().clone();
    let old = owner.stream_binding_reference.as_ref().unwrap().clone();
    let pools = owner.pools.clone();
    let stream = invocation
        .block_on(
            lifecycle
                .start(
                    &session,
                    StreamConnectRequest {
                        endpoint: endpoint.clone(),
                        timeout_millis: None,
                    },
                )
                .unwrap(),
        )
        .unwrap();
    let (mut peer, _) = fixture.listener.accept().unwrap();
    peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
    let pending = stream.read(16 * 1024, None).unwrap();
    let charged = execution.budget.host_memory_bytes();
    assert!(charged >= 96 * 1024);
    let before = catalog.binding_version().unwrap();
    let held = invocation
        .block_on(
            catalog.prepare_provider_reference_update(&old, old.clone(), |bytes| {
                pools.reserve_protocol_metadata(bytes)
            }),
        )
        .unwrap();
    fixture.rotate_input(2);
    let failed = invocation
        .block_on(node.reload_outbound_streams(&fixture.guard))
        .unwrap();
    assert_eq!(
        failed.outcome,
        "installed-generation-binding-publication-unconfirmed"
    );
    assert_eq!(failed.configured_generation, 2);
    assert_eq!(failed.installed_binding_generation, 1);
    assert!(failed.binding_publication_pending);
    assert!(failed.failure_code.is_some());
    assert_eq!(failed.stream.usage.owners, 1);
    assert_eq!(failed.stream.usage.pending_operations, 1);
    assert_eq!(pools.snapshot().unwrap().connections, 1);
    assert_eq!(execution.budget.host_memory_bytes(), charged);
    assert!(lifecycle
        .start(
            &session,
            StreamConnectRequest {
                endpoint,
                timeout_millis: None
            }
        )
        .is_err());
    assert_eq!(catalog.binding_version().unwrap(), before);
    assert!(node
        .providers
        .as_ref()
        .unwrap()
        .stream_binding_reference
        .as_ref()
        .unwrap()
        .same_installation(&old));
    drop(held);
    // There was no automatic retry or old-generation restoration on Drop.
    assert_eq!(catalog.binding_version().unwrap(), before);
    let status = node.outbound_stream_control_status().unwrap();
    assert!(status.binding_publication_pending);
    assert_eq!(
        invocation.block_on(pending).err().unwrap().code,
        latent_streams::StreamErrorCode::Revoked
    );
    let mut byte = [0];
    match peer.read(&mut byte) {
        Ok(0) => {}
        Err(error) if error.kind() == std::io::ErrorKind::ConnectionReset => {}
        other => panic!("actual peer closure expected: {other:?}"),
    }
    let observed = invocation
        .block_on(
            node.providers
                .as_ref()
                .unwrap()
                .stream_control_status_after_mutation("observe", "sampled-not-authority", None),
        )
        .unwrap();
    assert_eq!(observed.stream.usage.connections, 0);
    assert_eq!(observed.stream.usage.owners, 1);
    assert!(execution.budget.host_memory_bytes() > 0);
    drop(stream);
    physical::wait_for_audit_retirement(&execution.budget, session_bytes, &invocation);
    assert_eq!(execution.budget.host_memory_bytes(), session_bytes);
    assert_eq!(execution.budget.outstanding_reservations(), 4);
    let recovered = invocation
        .block_on(node.publish_outbound_stream_bindings(&fixture.guard))
        .unwrap();
    assert_eq!(recovered.configured_generation, 2);
    assert_eq!(recovered.installed_binding_generation, 2);
    assert!(!recovered.binding_publication_pending);
    assert_eq!(
        recovered.stream.retired_generations,
        failed.stream.retired_generations
    );
    assert!(!recovered.execution_permission);
    drop(session);
    drop(lifecycle);
    drop(old);
    drop(catalog);
    drop(pools);
    fixture.untouched_peer();
    clean(node, &invocation);
    assert_eq!(execution.budget.host_memory_bytes(), 0);
    assert_eq!(execution.budget.outstanding_reservations(), 0);
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
}

#[test]
fn foreign_protected_guard_and_static_owner_change_cannot_rotate_or_publish() {
    let fixture = Fixture::new();
    let (control, invocation) = runtimes();
    let mut node = invocation
        .block_on(StandaloneNode::start(
            fixture.settings(),
            control.handle().clone(),
            RuntimeThreads::default(),
        ))
        .unwrap();
    let alternate = fixture.path.with_file_name("foreign-node.json");
    fs::write(&alternate, serde_json::to_vec(&fixture.document).unwrap()).unwrap();
    fs::set_permissions(&alternate, fs::Permissions::from_mode(0o600)).unwrap();
    let foreign = NodeConfig::load_with_stream_reload(&alternate)
        .unwrap()
        .1
        .unwrap();
    let before = node.outbound_stream_control_status().unwrap();
    assert_eq!(
        invocation
            .block_on(node.reload_outbound_streams(&foreign))
            .err()
            .unwrap()
            .code,
        PlatformErrorCode::StateConflict
    );
    assert!(invocation
        .block_on(node.publish_outbound_stream_bindings(&foreign))
        .is_err());
    assert!(invocation
        .block_on(node.drain_outbound_streams(&foreign))
        .is_err());
    let mut changed = fixture.document.clone();
    changed["providers"]["outboundStreams"]["identity"]["epoch"] = json!(2);
    changed["credentials"][0]["tenant"] = json!("foreign");
    fixture.rewrite(&changed);
    assert!(invocation
        .block_on(node.reload_outbound_streams(&fixture.guard))
        .is_err());
    let after = node.outbound_stream_control_status().unwrap();
    assert_eq!(after.configured_generation, before.configured_generation);
    assert_eq!(
        after.installed_binding_generation,
        before.installed_binding_generation
    );
    assert!(!after.stream.current_generation_retired);
    assert!(!after.stream.stopped);
    fixture.untouched_peer();
    clean(node, &invocation);
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
}

fn session_native_bytes(budget: &latent_core::ActivationBudget) -> u64 {
    let bytes = budget.host_memory_bytes();
    assert!(bytes > 0);
    assert_eq!(budget.outstanding_reservations(), 4);
    bytes
}

fn assert_closed_peer(peer: &mut impl std::io::Read) {
    let mut byte = [0];
    match peer.read(&mut byte) {
        Ok(0) => {}
        Err(error) if error.kind() == std::io::ErrorKind::ConnectionReset => {}
        other => panic!("actual peer closure expected: {other:?}"),
    }
}

async fn connect_control_stream(
    lifecycle: &latent_streams::StreamLifecycle,
    session: &latent_capabilities::broker::CapabilitySession,
    endpoint: latent_policy::capability::StreamEndpoint,
) -> Box<dyn latent_capabilities::broker::network::OutboundStream> {
    use latent_capabilities::broker::network::{OutboundStreamInvoker, StreamConnectRequest};
    lifecycle
        .start(
            session,
            StreamConnectRequest {
                endpoint,
                timeout_millis: None,
            },
        )
        .unwrap()
        .await
        .unwrap()
}

type UnpolledRead = latent_capabilities::broker::io::IoFuture<
    'static,
    Result<Option<latent_capabilities::broker::io::IoOutputChunk>, latent_streams::StreamError>,
>;

async fn bounded_unpolled_read_setup(
    stream: &dyn latent_capabilities::broker::network::OutboundStream,
    budget: &latent_core::ActivationBudget,
) -> Result<UnpolledRead, latent_streams::StreamError> {
    let before_read_bytes = budget.host_memory_bytes();
    let before_read_owners = budget.outstanding_reservations();
    let mut last_error = None;
    // The maintenance authority scan can briefly hold the session's
    // nonblocking bookkeeping lock. Refused setup has not dispatched I/O.
    for _ in 0..16 {
        match stream.read(16 * 1024, None) {
            Ok(pending) => return Ok(pending),
            Err(error) => {
                assert_eq!(error.code, latent_streams::StreamErrorCode::Exhausted);
                assert_eq!(error.accepted_prefix_bytes, 0);
                assert!(!error.may_have_applied);
                assert_eq!(budget.host_memory_bytes(), before_read_bytes);
                assert_eq!(budget.outstanding_reservations(), before_read_owners);
                let observed = stream.inspect();
                assert_eq!(observed.accepted_write_bytes, 0);
                assert_eq!(observed.delivered_read_bytes, 0);
                assert!(!observed.application_write_attempted);
                last_error = Some(error);
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        }
    }
    Err(last_error.expect("the nonempty bounded loop attempted admission"))
}

fn assert_original_drain_report(node: &StandaloneNode, at_deadline: latent_streams::StreamStatus) {
    // The facade has now retired. Formatting the earlier timeout must retain
    // all its original counters, including the outstanding read and owner.
    let original = serde_json::to_value(&at_deadline).unwrap();
    let retained = node
        .providers
        .as_ref()
        .unwrap()
        .drain_report(at_deadline)
        .unwrap();
    assert_eq!(retained.outcome, "retained-owners-not-refunded");
    assert_eq!(serde_json::to_value(&retained.stream).unwrap(), original);
    assert!(!retained.execution_permission);
}

#[test]
fn explicit_drain_retires_current_owner_and_requires_a_normal_restart_for_fresh_work() {
    use latent_capabilities::broker::network::{OutboundStreamInvoker, StreamConnectRequest};
    use latent_policy::capability::{StreamEndpoint, StreamTransport};
    use std::{
        future::{poll_fn, Future},
        task::Poll,
    };
    let fixture = Fixture::new();
    let (control, invocation) = runtimes();
    let (mut node, artifacts) = physical::node(&fixture, &control, &invocation);
    let endpoint = StreamEndpoint {
        host: "127.0.0.1".into(),
        port: fixture.listener.local_addr().unwrap().port(),
        transport: StreamTransport::Tcp,
    };
    let (session, execution) =
        invocation.block_on(physical::session(&node, &artifacts, endpoint.clone()));
    let session_bytes = session_native_bytes(&execution.budget);
    let lifecycle = node
        .providers
        .as_ref()
        .unwrap()
        .streams
        .as_ref()
        .unwrap()
        .clone();
    let pools = node.providers.as_ref().unwrap().pools.clone();
    let stream = invocation.block_on(connect_control_stream(
        &lifecycle,
        &session,
        endpoint.clone(),
    ));
    let (mut peer, _) = fixture.listener.accept().unwrap();
    peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
    let pending = invocation
        .block_on(bounded_unpolled_read_setup(
            stream.as_ref(),
            &execution.budget,
        ))
        .expect("read setup remained exhausted under its original unchanged bounds");
    assert_eq!(lifecycle.status().unwrap().usage.connections, 1);
    assert_eq!(lifecycle.status().unwrap().usage.pending_operations, 1);
    let charged = execution.budget.host_memory_bytes();
    assert!(charged >= 96 * 1024);
    let mut drain = Box::pin(node.drain_outbound_streams(&fixture.guard));
    invocation.block_on(poll_fn(|context| {
        assert!(drain.as_mut().poll(context).is_pending());
        Poll::Ready(())
    }));
    // Acknowledged retirement does not refund the unpolled physical read/facade.
    let at_deadline = invocation
        .block_on(lifecycle.drain(std::time::Instant::now()))
        .unwrap();
    assert!(at_deadline.stopped);
    assert!(!at_deadline.tracked_owners_drained());
    assert_eq!(at_deadline.usage.owners, 1);
    assert_eq!(pools.snapshot().unwrap().connections, 1);
    assert_eq!(execution.budget.host_memory_bytes(), charged);
    assert!(lifecycle
        .start(
            &session,
            StreamConnectRequest {
                endpoint,
                timeout_millis: None
            }
        )
        .is_err());
    assert_eq!(
        invocation.block_on(pending).err().unwrap().code,
        latent_streams::StreamErrorCode::Revoked
    );
    assert_closed_peer(&mut peer);
    assert_eq!(lifecycle.status().unwrap().usage.connections, 0);
    assert_eq!(lifecycle.status().unwrap().usage.owners, 1);
    assert!(execution.budget.host_memory_bytes() > 0);
    drop(stream);
    let result = invocation.block_on(drain).unwrap();
    assert_eq!(result.outcome, "retirement-unconfirmed");
    assert!(result.stream.stopped);
    assert!(result.stream.current_generation_retired);
    assert_eq!(result.stream.usage.owners, 0);
    assert!(result.stream.tracked_owners_drained());
    assert_original_drain_report(&node, at_deadline);
    physical::wait_for_audit_retirement(&execution.budget, session_bytes, &invocation);
    assert_eq!(execution.budget.host_memory_bytes(), session_bytes);
    assert_eq!(execution.budget.outstanding_reservations(), 4);
    assert_eq!(pools.snapshot().unwrap().running_requests, 0);
    drop(session);
    drop(lifecycle);
    fixture.rotate_input(2);
    assert!(invocation
        .block_on(node.reload_outbound_streams(&fixture.guard))
        .is_err());
    assert!(invocation
        .block_on(node.publish_outbound_stream_bindings(&fixture.guard))
        .is_err());
    fixture.untouched_peer();
    drop(pools);
    clean(node, &invocation);
    assert_eq!(execution.budget.host_memory_bytes(), 0);
    assert_eq!(execution.budget.outstanding_reservations(), 0);
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
}

#[test]
fn catalog_rejects_equal_public_descriptor_from_another_actual_provider_owner() {
    let first = Fixture::new();
    let second = Fixture::new();
    // Make the two public stream descriptors equal despite distinct broker owners.
    let mut second_document = second.document.clone();
    second_document["providers"] = first.document["providers"].clone();
    second.rewrite(&second_document);
    let second_settings = NodeConfig::load_with_stream_reload(&second.path)
        .unwrap()
        .0
        .derive()
        .unwrap();
    let (control, invocation) = runtimes();
    let first_node = invocation
        .block_on(StandaloneNode::start(
            first.settings(),
            control.handle().clone(),
            RuntimeThreads::default(),
        ))
        .unwrap();
    let second_node = invocation
        .block_on(StandaloneNode::start(
            second_settings,
            control.handle().clone(),
            RuntimeThreads::default(),
        ))
        .unwrap();
    let first_owner = first_node.providers.as_ref().unwrap();
    let second_owner = second_node.providers.as_ref().unwrap();
    let catalog = first_owner.stream_catalog.as_ref().unwrap();
    let expected = first_owner.stream_binding_reference.as_ref().unwrap();
    let foreign = second_owner.stream_binding_reference.as_ref().unwrap();
    assert_eq!(
        expected.configuration_digest(),
        foreign.configuration_digest()
    );
    assert_eq!(
        expected.configuration_epoch(),
        foreign.configuration_epoch()
    );
    assert!(!expected.same_installation(foreign));
    let before = catalog.binding_version().unwrap();
    let result = invocation.block_on(catalog.prepare_provider_reference_update(
        expected,
        foreign.clone(),
        |bytes| first_owner.pools.reserve_protocol_metadata(bytes),
    ));
    assert!(result.is_err());
    assert_eq!(catalog.binding_version().unwrap(), before);
    // A larger foreign epoch passes descriptor epoch ordering, but cannot
    // pass the actual broker-owner comparison even with no consumer plans.
    let foreign_config = second
        .settings()
        .providers
        .unwrap()
        .outbound_streams
        .unwrap()
        .configuration;
    let foreign_new = second_owner
        .streams
        .as_ref()
        .unwrap()
        .rotate(1, 2, foreign_config)
        .unwrap();
    let result = invocation.block_on(catalog.prepare_provider_reference_update(
        expected,
        foreign_new,
        |bytes| first_owner.pools.reserve_protocol_metadata(bytes),
    ));
    assert!(result.is_err());
    assert_eq!(catalog.binding_version().unwrap(), before);
    first.untouched_peer();
    second.untouched_peer();
    clean(second_node, &invocation);
    clean(first_node, &invocation);
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
}

#[test]
fn busy_status_observation_preserves_the_committed_result_without_republishing() {
    let runtime = Builder::new_current_thread()
        .enable_time()
        .start_paused(true)
        .build()
        .unwrap();
    runtime.block_on(async {
        let committed = (
            "reload",
            "installed-generation-binding-publication-unconfirmed",
            Some(PlatformErrorCode::DeadlineExceeded),
            2_u64,
            1_u64,
        );
        let started = tokio::time::Instant::now();
        let mut probes = 0;
        let observed =
            super::observe_stream_control_status(started + Duration::from_millis(100), || {
                probes += 1;
                if probes <= 2 {
                    Err(super::status_busy())
                } else {
                    Ok(&committed)
                }
            })
            .await
            .unwrap();
        assert!(std::ptr::eq(observed, &raw const committed));
        assert_eq!(probes, 3);
        assert_eq!(started.elapsed(), Duration::from_millis(2));
        assert_eq!(observed.0, "reload");
        assert_eq!(
            observed.1,
            "installed-generation-binding-publication-unconfirmed"
        );
        assert_eq!(observed.2, Some(PlatformErrorCode::DeadlineExceeded));
        assert_eq!((observed.3, observed.4), (2, 1));
    });
}

#[test]
fn status_observation_returns_permanent_and_unrelated_errors_without_retry() {
    let runtime = Builder::new_current_thread()
        .enable_time()
        .start_paused(true)
        .build()
        .unwrap();
    runtime.block_on(async {
        let mut other_exhaustion = super::status_busy();
        other_exhaustion.message = "unrelated-capacity-refusal".into();
        for original in [super::unavailable(), other_exhaustion] {
            let started = tokio::time::Instant::now();
            let mut probes = 0;
            let returned = super::observe_stream_control_status::<()>(
                started + Duration::from_millis(100),
                || {
                    probes += 1;
                    Err(original.clone())
                },
            )
            .await
            .unwrap_err();
            assert_eq!(returned, original);
            assert_eq!(probes, 1);
            assert_eq!(started.elapsed(), Duration::ZERO);
        }
    });
}

#[test]
fn busy_status_observation_is_bounded_and_never_probes_after_its_deadline() {
    let runtime = Builder::new_current_thread()
        .enable_time()
        .start_paused(true)
        .build()
        .unwrap();
    runtime.block_on(async {
        for (budget, expected_probes) in [(0, 1), (3, 3)] {
            let started = tokio::time::Instant::now();
            let original = super::status_busy();
            let mut probes = 0;
            let returned = super::observe_stream_control_status::<()>(
                started + Duration::from_millis(budget),
                || {
                    probes += 1;
                    assert!(
                        probes <= expected_probes,
                        "status probe crossed its deadline"
                    );
                    Err(original.clone())
                },
            )
            .await
            .unwrap_err();
            assert_eq!(returned, original);
            assert_eq!(probes, expected_probes);
            assert_eq!(started.elapsed(), Duration::from_millis(budget));
        }
    });
}

// A stream retirement wake can panic after the broker is fenced. The node
// must still close its original pool and preserve the same physical owners.
#[test]
#[expect(
    clippy::too_many_lines,
    reason = "one actual node and TCP peer retain their original owners across a panicking wake"
)]
fn stream_wake_panic_does_not_skip_node_pool_retirement() {
    use latent_policy::capability::{StreamEndpoint, StreamTransport};
    use std::{
        future::{poll_fn, Future},
        panic::{catch_unwind, AssertUnwindSafe},
        sync::{
            atomic::{AtomicBool, Ordering},
            Arc,
        },
        task::{Context, Poll, Wake, Waker},
    };
    struct PanicOnce {
        owner: std::thread::ThreadId,
        armed: AtomicBool,
        woke: AtomicBool,
    }
    impl Wake for PanicOnce {
        fn wake(self: Arc<Self>) {
            self.wake_by_ref();
        }
        fn wake_by_ref(self: &Arc<Self>) {
            if std::thread::current().id() == self.owner && self.armed.swap(false, Ordering::AcqRel)
            {
                self.woke.store(true, Ordering::Release);
                panic!("stream-retirement-wake");
            }
        }
    }
    let fixture = Fixture::new();
    let (control, invocation) = runtimes();
    let (node, artifacts) = physical::node(&fixture, &control, &invocation);
    let endpoint = StreamEndpoint {
        host: "127.0.0.1".into(),
        port: fixture.listener.local_addr().unwrap().port(),
        transport: StreamTransport::Tcp,
    };
    // This permitted policy does not require audit; retain the normal audited
    // 1 MiB fixture separately and keep this test's larger grant explicit.
    let (session, execution) = invocation.block_on(physical::session_with_profile(
        &node,
        &artifacts,
        endpoint.clone(),
        4 * 1024 * 1024,
        false,
    ));
    let session_bytes = session_native_bytes(&execution.budget);
    let providers = node.providers.as_ref().unwrap();
    let lifecycle = providers.streams.as_ref().unwrap().clone();
    let pools = providers.pools.clone();
    // These panic controls already join maintenance before arming the read.
    // Join before connect admission too: a scan may hold its bookkeeping lock
    // even with no connections. Do not retry admission or any connect future.
    assert!(invocation.block_on(
        providers
            .stream_driver
            .as_ref()
            .unwrap()
            .join(std::time::Instant::now() + Duration::from_secs(1))
    ));
    let stream = invocation.block_on(connect_control_stream(&lifecycle, &session, endpoint));
    let (mut peer, _) = fixture.listener.accept().unwrap();
    peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
    let mut pending = Box::pin(stream.read(1, None).unwrap());
    let probe = Arc::new(PanicOnce {
        owner: std::thread::current().id(),
        armed: AtomicBool::new(false),
        woke: AtomicBool::new(false),
    });
    let waker = Waker::from(probe.clone());
    invocation.block_on(poll_fn(|_| {
        match pending.as_mut().poll(&mut Context::from_waker(&waker)) {
            Poll::Pending => {}
            Poll::Ready(Err(error)) => panic!("pending read failed before retirement: {error:?}"),
            Poll::Ready(Ok(_)) => panic!("pending read unexpectedly completed before retirement"),
        }
        Poll::Ready(())
    }));
    probe.armed.store(true, Ordering::Release);
    let result = catch_unwind(AssertUnwindSafe(|| providers.retire()));
    let first_panic = result
        .as_ref()
        .err()
        .and_then(|p| p.downcast_ref::<&str>())
        .copied();
    let woke = probe.woke.load(Ordering::Acquire);
    let pool_closed = physical::closed_pool_after_retirement(&pools, &invocation);
    let retained_bytes = execution.budget.host_memory_bytes();
    let stream_status = lifecycle.status().unwrap();
    // Cleanup on both baseline and candidate before checking the regression.
    drop(pending);
    drop(stream);
    assert_closed_peer(&mut peer);
    drop(waker);
    drop(probe);
    drop(session);
    drop(lifecycle);
    drop(pools);
    clean(node, &invocation);
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
    assert!(
        woke,
        "the actual pending read must wake on the retirement thread"
    );
    assert_eq!(first_panic, Some("stream-retirement-wake"));
    assert!(stream_status.stopped);
    assert!(
        retained_bytes > session_bytes,
        "the pending owner remains charged"
    );
    assert!(
        pool_closed,
        "the original node pool must retire even after stream wake panics"
    );
}

// The real node must fence its remaining admission owners before propagating
// an already observed provider-retirement panic. This does not assert a join.
#[test]
#[expect(
    clippy::too_many_lines,
    reason = "the real node, accepted TCP read and original admission observers are kept together"
)]
fn provider_retirement_panic_still_stops_node_admission() {
    use latent_admission::NodeLoadSource;
    use latent_policy::capability::{StreamEndpoint, StreamTransport};
    use std::{
        future::{poll_fn, Future},
        panic::{catch_unwind, AssertUnwindSafe},
        sync::{
            atomic::{AtomicBool, Ordering},
            Arc,
        },
        task::{Context, Poll, Wake, Waker},
    };
    struct PanicOnce {
        owner: std::thread::ThreadId,
        armed: AtomicBool,
        woke: AtomicBool,
    }
    impl Wake for PanicOnce {
        fn wake(self: Arc<Self>) {
            self.wake_by_ref();
        }
        fn wake_by_ref(self: &Arc<Self>) {
            if std::thread::current().id() == self.owner && self.armed.swap(false, Ordering::AcqRel)
            {
                self.woke.store(true, Ordering::Release);
                panic!("shutdown-stream-wake");
            }
        }
    }
    let fixture = Fixture::new();
    let (control, invocation) = runtimes();
    let (node, artifacts) = physical::node(&fixture, &control, &invocation);
    let endpoint = StreamEndpoint {
        host: "127.0.0.1".into(),
        port: fixture.listener.local_addr().unwrap().port(),
        transport: StreamTransport::Tcp,
    };
    let (session, execution) = invocation.block_on(physical::session_with_profile(
        &node,
        &artifacts,
        endpoint.clone(),
        4 * 1024 * 1024,
        false,
    ));
    let session_bytes = session_native_bytes(&execution.budget);
    let load = Arc::clone(&node.load);
    let transport = node.transport.as_ref().unwrap().handle();
    assert!(load.snapshot().unwrap().accepting);
    assert!(transport.snapshot().accepting);
    let providers = node.providers.as_ref().unwrap();
    let lifecycle = providers.streams.as_ref().unwrap().clone();
    let pools = providers.pools.clone();
    // These panic controls already join maintenance before arming the read.
    // Join before connect admission too: a scan may hold its bookkeeping lock
    // even with no connections. Do not retry admission or any connect future.
    assert!(invocation.block_on(
        providers
            .stream_driver
            .as_ref()
            .unwrap()
            .join(std::time::Instant::now() + Duration::from_secs(1))
    ));
    let stream = invocation.block_on(connect_control_stream(&lifecycle, &session, endpoint));
    let (mut peer, _) = fixture.listener.accept().unwrap();
    peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
    let mut pending = Box::pin(stream.read(1, None).unwrap());
    let probe = Arc::new(PanicOnce {
        owner: std::thread::current().id(),
        armed: AtomicBool::new(false),
        woke: AtomicBool::new(false),
    });
    let waker = Waker::from(probe.clone());
    invocation.block_on(poll_fn(|_| {
        match pending.as_mut().poll(&mut Context::from_waker(&waker)) {
            Poll::Pending => {}
            Poll::Ready(Err(error)) => panic!("pending read failed before shutdown: {error:?}"),
            Poll::Ready(Ok(_)) => panic!("pending read unexpectedly completed before shutdown"),
        }
        Poll::Ready(())
    }));
    probe.armed.store(true, Ordering::Release);
    let result = catch_unwind(AssertUnwindSafe(|| invocation.block_on(node.shutdown())));
    let first_panic = result
        .as_ref()
        .err()
        .and_then(|p| p.downcast_ref::<&str>())
        .copied();
    let woke = probe.woke.load(Ordering::Acquire);
    let pool_closed = physical::closed_pool_after_retirement(&pools, &invocation);
    let retained_bytes = execution.budget.host_memory_bytes();
    let load_accepting = load.snapshot().unwrap().accepting;
    let transport_accepting = transport.snapshot().accepting;
    drop(pending);
    drop(stream);
    assert_closed_peer(&mut peer);
    drop(waker);
    drop(probe);
    drop(session);
    drop(lifecycle);
    drop(pools);
    control.shutdown_timeout(Duration::from_secs(5));
    invocation.shutdown_timeout(Duration::from_secs(5));
    assert!(woke, "the actual pending read must wake during shutdown");
    assert_eq!(first_panic, Some("shutdown-stream-wake"));
    assert!(pool_closed);
    assert!(
        retained_bytes > session_bytes,
        "the pending owner remains charged"
    );
    assert!(
        !load_accepting,
        "host load admission must be stopped before panic propagation"
    );
    assert!(
        !transport_accepting,
        "transport admission must be stopped before panic propagation"
    );
}
