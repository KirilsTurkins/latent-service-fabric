//! Real Linux descriptors and the original node pool; no custom kernel claim.
use super::*;
use crate::tests::{config, fixture::Fixture};
use std::{
    os::fd::AsRawFd,
    path::PathBuf,
    sync::atomic::{AtomicBool, Ordering},
    time::Duration,
};

// The fd pair controls lost replies, not the kernel trust decision. It supplies
// no observer file and cannot establish a successful root return.
async fn descriptor_bank() -> (Fixture, std::os::unix::net::UnixStream) {
    use std::os::{fd::OwnedFd, unix::net::UnixStream};

    let (physical, peer) = UnixStream::pair().unwrap();
    physical.set_nonblocking(true).unwrap();
    peer.set_nonblocking(true).unwrap();
    let fixture = attach_bank(config(), File::from(OwnedFd::from(physical))).await;
    (fixture, peer)
}

async fn attach_bank(config: crate::StreamProviderConfig, file: File) -> Fixture {
    attach_fixture(Fixture::for_kernel_accounting(config), file).await
}

async fn attach_fixture(mut fixture: Fixture, file: File) -> Fixture {
    let deadline = Instant::now() + Duration::from_secs(5);
    let observer = retirement::Owner::reserve_node(&fixture.pools, deadline).unwrap();
    let owner = start_initialized_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        deadline,
        Some(observer),
        BankReturn::ReclaimFixedBank,
        move || Ok(file),
        |_, _| Ok(Some(ReadyExpiry(123))),
    )
    .await
    .unwrap();
    let bank = StreamBank::from_ready(owner)
        .map_err(|(failure, _)| failure)
        .unwrap();
    Arc::get_mut(&mut fixture.provider.inner)
        .unwrap()
        .native_bank = Some(bank);
    fixture
}

// The static KUnit binary receives the test kernel's loopback factory as
// stdin after dropping privileges. Normal test builds run the same session
// against the development TCP transport as a control.
#[tokio::test]
async fn broker_session_retires_loopback_transport() {
    use std::os::fd::AsFd;

    let boot = option_env!("LSF_KUNIT_BROKER") == Some("loopback");
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let mut config = config();
    config.destinations[0].endpoint.port = listener.local_addr().unwrap().port();
    let fixture = if boot {
        let file = std::io::stdin().as_fd().try_clone_to_owned().unwrap();
        attach_bank(config, File::from(file)).await
    } else {
        Fixture::new(config)
    };
    broker_handoff(fixture, listener, None, boot).await
}

#[cfg(target_arch = "x86_64")]
#[tokio::test]
async fn broker_session_retires_encrypted_transport() {
    use std::os::fd::AsFd;

    let boot = option_env!("LSF_KUNIT_BROKER") == Some("loopback");
    let peer = crate::peer::Peer::new().await;
    let config = peer.config();
    let fixture = if boot {
        let file = std::io::stdin().as_fd().try_clone_to_owned().unwrap();
        attach_fixture(Fixture::for_kernel_tls(config), File::from(file)).await
    } else {
        Fixture::for_tls_accounting(config)
    };
    broker_handoff(fixture, peer.listener, Some(peer.acceptor), boot).await
}

async fn broker_handoff(
    fixture: Fixture,
    listener: tokio::net::TcpListener,
    acceptor: Option<tokio_rustls::TlsAcceptor>,
    boot: bool,
) {
    use latent_capabilities::broker::network::{OutboundStreamInvoker, StreamConnectRequest};
    use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};

    trait PeerIo: AsyncRead + AsyncWrite + Unpin {}
    impl<T: AsyncRead + AsyncWrite + Unpin> PeerIo for T {}

    let lifecycle = Arc::new(
        crate::StreamLifecycle::from_installed_for_qualification(
            "streams",
            fixture.provider.clone(),
        )
        .unwrap(),
    );
    let maintenance = lifecycle.maintenance().unwrap();
    let stop = maintenance.stop_handle();
    let driver = tokio::spawn(maintenance.run());
    for cancelled in [true, false] {
        let (session, control) = if cancelled {
            fixture.session(8000)
        } else {
            fixture.second_tenant()
        };
        let initial = stable_snapshot(&fixture.pools).await;
        let baseline = control.budget.host_memory_bytes();
        let request = StreamConnectRequest {
            endpoint: fixture.provider.inner.config.destinations[0]
                .endpoint
                .clone(),
            timeout_millis: None,
        };
        let connect = lifecycle.start(&session, request).unwrap();
        let accept = async {
            let (socket, _) = listener.accept().await.unwrap();
            let peer: Box<dyn PeerIo> = match &acceptor {
                Some(tls) => Box::new(tls.accept(socket).await.unwrap()),
                None => Box::new(socket),
            };
            peer
        };
        let (result, mut peer) = tokio::join!(connect, accept);
        let stream = result.unwrap();
        let charged = control.budget.host_memory_bytes() - baseline;
        let minimum = if acceptor.is_some() { 256 } else { 96 };
        assert!(charged >= minimum * 1024);
        let message = if cancelled { b"HOLD" } else { b"PING" };
        assert_eq!(
            stream.write(message.to_vec(), None).unwrap().await.unwrap(),
            4
        );
        let mut input = [0; 4];
        peer.read_exact(&mut input).await.unwrap();
        assert_eq!(&input, message);
        if cancelled {
            use std::{
                future::{poll_fn, Future},
                pin::Pin,
                task::Poll,
            };
            peer.write_all(b"X").await.unwrap();
            let chunk = stream.read(1, None).unwrap().await.unwrap().unwrap();
            assert_eq!(chunk.bytes(), b"X");
            drop(chunk);
            let mut read = stream.read(4, None).unwrap();
            while fixture.provider.usage().unwrap().waiting_reads == 0 {
                assert!(poll_fn(|cx| Poll::Ready(Pin::new(&mut read).poll(cx)))
                    .await
                    .is_pending());
                tokio::task::yield_now().await;
            }
            if boot {
                refuse_logical_rotation(&lifecycle, &fixture);
                assert_eq!(lifecycle.status().unwrap().usage.waiting_reads, 1);
            }
            control.probe.0.store(true, Ordering::Release);
            assert!(control.budget.host_memory_bytes() >= baseline + charged);
            peer.shutdown().await.unwrap();
            assert_eq!(read.await.err().unwrap().code, StreamErrorCode::Cancelled);
        } else {
            for part in [b"PO", b"NG"] {
                peer.write_all(part).await.unwrap();
                let chunk = stream.read(4, None).unwrap().await.unwrap().unwrap();
                assert_eq!(chunk.bytes(), part);
            }
            peer.shutdown().await.unwrap();
            assert!(stream.read(1, None).unwrap().await.unwrap().is_none());
        }
        drop(peer);
        drop(stream);
        // The test consumer holds a kernel reference until the first pending
        // retirement response. Maintenance must consume the later final free.
        tokio::time::timeout(Duration::from_secs(5), async {
            loop {
                assert!(!driver.is_finished());
                if control.budget.host_memory_bytes() == baseline
                    && stable_snapshot(&fixture.pools).await.connections == initial.connections
                {
                    break;
                }
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
        })
        .await
        .expect("original socket and activation charge returned");
        let status = lifecycle.status().unwrap();
        assert_eq!(status.usage.connections, 0);
        assert_eq!(status.maintenance_owners, 1);
        assert_eq!(status.occupied_connection_slots, 0);
        drop(session);
        if boot {
            if cancelled {
                println!("LSFCANCEL {baseline} {charged}");
            } else {
                println!("LSFBUDGET {baseline} {charged}");
            }
        }
    }
    lifecycle.retire();
    stop.stop();
    if boot {
        // Per-socket releases are observed above. The test image supplies
        // no root observer. The bank must still be billed and visible to
        // the node when its original worker relinquishes the descriptor.
        let bank = fixture.provider.inner.native_bank.as_ref().unwrap();
        tokio::time::timeout(Duration::from_secs(5), async {
            while bank.pending_handoff() {
                assert!(!driver.is_finished());
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
        })
        .await
        .expect("bank handoff at shutdown");
        let status = lifecycle.drain(Instant::now()).await.unwrap();
        assert!(!status.tracked_owners_drained());
        assert_eq!(status.maintenance_owners, 1);
        assert_eq!(status.quarantined_connections, 1);
        assert_eq!(status.usage.owners, 1);
        assert_eq!(status.occupied_connection_slots, 0);
        println!(
            "LSFBANK {} {}",
            status.quarantined_connections, status.maintenance_owners
        );
    }
    drop(lifecycle);
    drop(stop);
    tokio::time::timeout(Duration::from_secs(2), driver)
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    if !boot {
        fixture.clean().await;
    }
}

#[tokio::test]
async fn logical_rotation_cannot_replace_a_kernel_accounted_provider() {
    use latent_capabilities::broker::network::OutboundStreamInvoker;

    let (fixture, _peer) = descriptor_bank().await;
    let lifecycle = crate::StreamLifecycle::from_installed_for_qualification(
        "streams",
        fixture.provider.clone(),
    )
    .unwrap();
    refuse_logical_rotation(&lifecycle, &fixture);
    let bank = fixture.provider.inner.native_bank.as_ref().unwrap();
    assert!(bank.accepting());
    assert!(lifecycle.status().unwrap().available_connection_slots > 0);
    bank.request_stop(None);
    refuse_logical_rotation(&lifecycle, &fixture);
    assert!(!bank.accepting());
    for service in [&fixture.provider as &dyn OutboundStreamInvoker, &lifecycle] {
        let inspection = service.inspect_node_usage().unwrap().unwrap();
        assert_eq!(inspection.available_connection_slots, Some(0));
    }
}

fn refuse_logical_rotation(lifecycle: &crate::StreamLifecycle, fixture: &Fixture) {
    let before = lifecycle.status().unwrap();
    let epoch = before.configuration_epoch;
    let mut next = fixture.provider.inner.config.clone();
    next.limits.maximum_connections = 1;
    for result in [
        lifecycle.rotate(epoch, epoch + 1, next.clone()),
        lifecycle.rotate_tls_for_accounting_reference(epoch, epoch + 1, next),
    ] {
        assert_eq!(result.err().unwrap().code, StreamErrorCode::Unsupported);
    }
    let after = lifecycle.status().unwrap();
    assert_eq!(after.configuration_digest, before.configuration_digest);
    assert_eq!(after.configuration_epoch, epoch);
    assert_eq!(after.retired_generations, 0);
    assert_eq!(
        after.occupied_connection_slots,
        before.occupied_connection_slots
    );
    assert!(!after.current_generation_retired);
}

#[tokio::test]
async fn stop_handle_drives_bank_handoff_and_retains_unproved_quarantine() {
    use std::io::{Read, Write};

    for explicit_drain in [false, true] {
        let (fixture, mut peer) = descriptor_bank().await;
        let lifecycle = Arc::new(
            crate::StreamLifecycle::from_installed_for_qualification(
                "streams",
                fixture.provider.clone(),
            )
            .unwrap(),
        );
        let bank = fixture.provider.inner.native_bank.as_ref().unwrap();
        let driver = lifecycle.maintenance().unwrap();
        let stop = driver.stop_handle();
        peer.write_all(&frame(CLOSED, 123)).unwrap();
        if explicit_drain {
            lifecycle.retire();
        }
        stop.stop();
        let mut running = Box::pin(driver.run());
        let handoff = async {
            loop {
                let status = lifecycle.status().unwrap();
                if status.stopped && !bank.pending_handoff() && status.quarantined_connections == 1
                {
                    assert_eq!(status.usage.owners, 1);
                    assert_eq!(status.maintenance_owners, 1);
                    break;
                }
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
        };
        tokio::select! {
            result = &mut running => panic!("early driver exit: {result:?}"),
            result = tokio::time::timeout(Duration::from_secs(5), handoff) => result.unwrap(),
        }
        let mut close = [0; FRAME_BYTES];
        peer.read_exact(&mut close).unwrap();
        assert_eq!(close, frame(CLOSE, 123));
        assert_eq!(peer.read(&mut close).unwrap(), 0);
        // The driver retains only a weak node reference between scans.
        drop(lifecycle);
        tokio::time::timeout(Duration::from_secs(1), running)
            .await
            .unwrap()
            .unwrap();
        assert_eq!(fixture.provider.usage().unwrap().connections, 1);
    }
}

#[tokio::test]
async fn idle_bank_hands_off_once_and_does_not_refund_on_close_ack() {
    use std::io::{Read, Write};

    let (fixture, mut peer) = descriptor_bank().await;
    let initial = stable_snapshot(&fixture.pools).await;
    peer.write_all(&frame(CLOSED, 123)).unwrap();
    fixture.provider.retire_before(Some(Instant::now()));
    assert!(!fixture.provider.closed_and_empty_for_pruning());
    assert_eq!(fixture.provider.usage().unwrap().owners, 1);
    for _ in 0..2 {
        fixture.provider.retire();
        fixture.provider.maintenance_step(Instant::now());
    }
    wait_for_handoff(&fixture).await;
    let mut close = [0; FRAME_BYTES];
    peer.read_exact(&mut close).unwrap();
    assert_eq!(close, frame(CLOSE, 123));
    assert_eq!(peer.read(&mut close).unwrap(), 0);
    let retained = stable_snapshot(&fixture.pools).await;
    assert_eq!(retained.connections, initial.connections);
    assert_eq!(retained.failed_cleanup, initial.failed_cleanup + 1);
    assert_eq!(fixture.provider.usage().unwrap().connections, 1);
}

async fn wait_for_handoff(fixture: &Fixture) {
    let bank = fixture.provider.inner.native_bank.as_ref().unwrap();
    tokio::time::timeout(Duration::from_secs(5), async {
        while bank.pending_handoff() {
            fixture.provider.maintenance_step(Instant::now());
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    })
    .await
    .expect("original worker returned the connection to quarantine");
}

async fn interrupted_bank(after_create: bool) {
    use latent_capabilities::broker::network::{OutboundStreamInvoker, StreamConnectRequest};
    use std::io::{Read, Write};

    let (fixture, mut peer) = descriptor_bank().await;
    let (session, control) = fixture.session(5000);
    let request = || StreamConnectRequest {
        endpoint: fixture.provider.inner.config.destinations[0]
            .endpoint
            .clone(),
        timeout_millis: None,
    };
    let initial = stable_snapshot(&fixture.pools).await;
    if after_create {
        // The socket has an identity before the second exchange fails.
        let mut reply = [0; stream_protocol::RESPONSE_BYTES];
        for (at, word) in [
            (0, 0x4c53_5354_u32),
            (4, 1),
            (8, 1),
            (24, 1),
            (32, 1),
            (40, 1),
            (60, 4),
        ] {
            reply[at..at + 4].copy_from_slice(&word.to_le_bytes());
        }
        peer.write_all(&reply).unwrap();
    }
    peer.write_all(&[0; 7]).unwrap();
    peer.shutdown(std::net::Shutdown::Write).unwrap();
    let lost = fixture
        .provider
        .start(&session, request())
        .unwrap()
        .await
        .err()
        .unwrap();
    assert_eq!(lost.code, StreamErrorCode::Uncertain);
    assert!(lost.may_have_applied);
    assert!(control.budget.host_memory_bytes() >= 96 * 1024);
    let retained = stable_snapshot(&fixture.pools).await;
    assert_eq!(retained.connections, initial.connections + 1);
    assert_eq!(retained.failed_cleanup, initial.failed_cleanup + 1);
    let refused = fixture.provider.start(&session, request()).err().unwrap();
    assert_eq!(
        fixture
            .provider
            .inspect_node_usage()
            .unwrap()
            .unwrap()
            .available_connection_slots,
        Some(0)
    );
    assert_eq!(refused.code, StreamErrorCode::Revoked);
    assert!(!refused.may_have_applied);
    fixture.provider.maintenance_step(Instant::now());
    assert!(fixture.provider.usage().unwrap().retired);
    wait_for_handoff(&fixture).await;
    assert_eq!(fixture.provider.usage().unwrap().connections, 2);
    assert!(control.budget.host_memory_bytes() >= 96 * 1024);
    assert_eq!(
        stable_snapshot(&fixture.pools).await.connections,
        retained.connections
    );

    let mut first = [0; stream_protocol::REQUEST_BYTES];
    peer.read_exact(&mut first).unwrap();
    assert_eq!(&first[8..12], &1_u32.to_le_bytes());
    if after_create {
        let mut second = [0; stream_protocol::REQUEST_BYTES];
        peer.read_exact(&mut second).unwrap();
        assert_eq!(&second[8..12], &2_u32.to_le_bytes());
        assert_eq!(&second[40..48], &2_u64.to_le_bytes());
        assert_eq!(&first[64..128], &second[64..128]);
        assert_eq!(&second[128..132], &[127, 0, 0, 1]);
    }
    // Both the original socket and the bank are still charged. The
    // descriptor is gone without sending CLOSE on a desynchronized file.
    let snapshot = stable_snapshot(&fixture.pools).await;
    assert_eq!(snapshot.failed_cleanup, retained.failed_cleanup + 1);
    assert_eq!(snapshot.connections, retained.connections);
    assert_eq!(peer.read(&mut first).unwrap(), 0);
    assert!(control.budget.host_memory_bytes() >= 96 * 1024);
}

#[tokio::test]
async fn lost_factory_reply_stops_new_dials_and_keeps_original_charges() {
    interrupted_bank(false).await;
    interrupted_bank(true).await;
}

fn descriptor(file: &File) -> PathBuf {
    PathBuf::from(format!("/proc/self/fd/{}", file.as_raw_fd()))
}

fn is_snapshot_busy(failure: &latent_core::PlatformError) -> bool {
    failure.code == latent_core::PlatformErrorCode::ResourceExhausted
        && failure.message == "capability-busy"
}

async fn stable_snapshot(
    pools: &ProviderPools,
) -> latent_capabilities::broker::pools::ProviderPoolSnapshot {
    tokio::time::timeout(Duration::from_secs(5), async {
        loop {
            match pools.snapshot() {
                Ok(snapshot) => return snapshot,
                Err(failure) if is_snapshot_busy(&failure) => {
                    tokio::time::sleep(Duration::from_millis(1)).await;
                }
                Err(failure) => panic!("unexpected pool inspection error: {failure:?}"),
            }
        }
    })
    .await
    .expect("original bookkeeping must release within this test deadline")
}

fn blocking_snapshot(
    pools: &ProviderPools,
) -> latent_capabilities::broker::pools::ProviderPoolSnapshot {
    let expires = Instant::now() + Duration::from_secs(1);
    loop {
        match pools.snapshot() {
            Ok(snapshot) => return snapshot,
            Err(failure) if is_snapshot_busy(&failure) && Instant::now() < expires => {
                std::thread::sleep(Duration::from_millis(1));
            }
            Err(failure) => panic!("original blocking-job inspection failed: {failure:?}"),
        }
    }
}

async fn quarantined(pools: &ProviderPools) {
    tokio::time::timeout(Duration::from_secs(5), async {
        loop {
            if stable_snapshot(pools).await.failed_cleanup == 1 {
                break;
            }
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    })
    .await
    .expect("actual blocking owner returned to bounded quarantine");
}

#[test]
fn fixed_wire_rejects_wrong_expiry_error_and_unknown_phase() {
    let good = frame(READY, 123);
    assert_eq!(status(&good, 123).unwrap(), READY);
    assert!(status(&good, 124).is_err());
    let mut bad = good;
    bad[12] = 1;
    assert!(status(&bad, 123).is_err());
    assert!(status(&frame(4, 123), 123).is_err());
    assert!(status(&frame(0, 123), 123).is_err());
    bad = good;
    bad[4] = 1;
    assert!(status(&bad, 123).is_err());
}

#[test]
fn close_status_preserves_original_expiry_and_never_accepts_ready_as_retirement() {
    let expiry = ReadyExpiry(123);
    assert_eq!(
        close_status(&frame(CLOSED, 123), expiry).unwrap(),
        StreamKernelCloseObservation::RequestAccepted
    );
    for phase in [0, 1, READY, 3, 5, u32::MAX] {
        assert!(close_status(&frame(phase, 123), expiry).is_err());
    }
    assert!(close_status(&frame(CLOSED, 124), expiry).is_err());
    for offset in [0, 4, 12] {
        let mut wrong = frame(CLOSED, 123);
        wrong[offset] ^= 1;
        assert!(close_status(&wrong, expiry).is_err());
    }
    // Actual shared ABI decoder, not a custom-kernel or refund claim.
    let mut returned = [0; retirement::WIRE_BYTES];
    for (offset, value) in [(0, 0x4c53_4652u32), (4, 1), (8, 1), (16, 63), (20, 1)] {
        returned[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
    }
    for (offset, value) in [(24, 1u64), (32, 2), (40, 123)] {
        returned[offset..offset + 8].copy_from_slice(&value.to_le_bytes());
    }
    assert!(retirement::terminal(&returned, expiry));
    for offset in [0, 4, 8, 12, 16, 20, 24, 32, 40] {
        let mut wrong = returned;
        wrong[offset] ^= 1;
        assert!(!retirement::terminal(&wrong, expiry));
    }
    assert!(!retirement::terminal(&returned, ReadyExpiry(124)));
}

#[test]
fn real_file_close_transfer_keeps_exact_frame_and_refuses_short_or_error_reply() {
    use std::io::{Read, Seek, SeekFrom};
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("fixed-close-wire");
    for (reply, expected) in [
        (
            frame(CLOSED, 123).to_vec(),
            StreamKernelCloseObservation::RequestAccepted,
        ),
        (
            frame(READY, 123).to_vec(),
            StreamKernelCloseObservation::Uncertain,
        ),
        (
            frame(CLOSED, 124).to_vec(),
            StreamKernelCloseObservation::Uncertain,
        ),
        (
            frame(CLOSED, 123)[..12].to_vec(),
            StreamKernelCloseObservation::Uncertain,
        ),
    ] {
        let mut content = vec![0; FRAME_BYTES];
        content.extend_from_slice(&reply);
        std::fs::write(&path, content).unwrap();
        let mut file = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(&path)
            .unwrap();
        assert_eq!(close_request(&mut file, ReadyExpiry(123)), expected);
        assert_eq!(
            file.stream_position().unwrap(),
            (FRAME_BYTES + reply.len()) as u64
        );
        file.seek(SeekFrom::Start(0)).unwrap();
        let mut request = [0; FRAME_BYTES];
        file.read_exact(&mut request).unwrap();
        assert_eq!(request, frame(CLOSE, 123));
    }
    let mut readonly = File::open(&path).unwrap();
    assert_eq!(
        close_request(&mut readonly, ReadyExpiry(123)),
        StreamKernelCloseObservation::Uncertain
    );
    assert_eq!(readonly.stream_position().unwrap(), 0);
}

#[tokio::test]
async fn fixed_file_close_receipt_stays_paid_until_drop_without_refunding_backing() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("fixed-close-owner");
    let mut content = vec![0; FRAME_BYTES];
    content.extend_from_slice(&frame(CLOSED, 123));
    std::fs::write(&path, content).unwrap();
    let original = path.clone();
    let (send, receive) = tokio::sync::oneshot::channel();
    // Private real-file seam only; this control does not claim kernel READY.
    let owner = start_initialized_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(5),
        None,
        BankReturn::RetainWhole,
        move || {
            std::fs::OpenOptions::new()
                .read(true)
                .write(true)
                .open(path)
                .map_err(|_| error(StreamErrorCode::IoFailed))
        },
        move |resource, _| {
            let file = resource.descriptor.as_ref().unwrap();
            send.send(descriptor(file)).unwrap();
            Ok(Some(ReadyExpiry(123)))
        },
    )
    .await
    .unwrap();
    let link = receive.await.unwrap();
    let ready = stable_snapshot(&fixture.pools).await;
    let receipt = owner.close().unwrap().wait().await.unwrap();
    assert_eq!(
        receipt.observation(),
        StreamKernelCloseObservation::RequestAccepted
    );
    assert_ne!(std::fs::read_link(link).ok(), Some(original.clone()));
    let held = stable_snapshot(&fixture.pools).await;
    assert_eq!(held.connections, 1);
    assert_eq!(held.failed_cleanup, 1);
    assert_eq!(held.cleanup_jobs, ready.cleanup_jobs + 1);
    assert!(held.metadata_bytes >= 1024 * 1024);
    assert_eq!(
        &std::fs::read(original).unwrap()[..FRAME_BYTES],
        &frame(CLOSE, 123)
    );
    drop(receipt);
    // Receipt consumption can beat the original sender/worker tail. Its shared
    // billing must remain until that tail returns; lock access is not completion.
    let retained = tokio::time::timeout(Duration::from_secs(5), async {
        loop {
            let retained = stable_snapshot(&fixture.pools).await;
            assert_eq!(retained.connections, 1);
            assert_eq!(retained.failed_cleanup, 1);
            assert!(retained.metadata_bytes >= 1024 * 1024);
            if retained.cleanup_jobs == ready.cleanup_jobs {
                break retained;
            }
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    })
    .await
    .expect("original sender/worker tail must return while backing stays held");
    assert_eq!(retained.cleanup_jobs, ready.cleanup_jobs);
    assert!(retained.metadata_bytes < held.metadata_bytes);
    assert_eq!(retained.connections, 1);
    assert_eq!(retained.failed_cleanup, 1);

    // An observer attempt is prepaid before entry. This foreign regular file
    // is refused BEFORE ioctl; abandonment still does not refund its owner.
    let before_observer = stable_snapshot(&fixture.pools).await;
    let mut observer =
        retirement::Owner::reserve(&fixture.pools, Instant::now() + Duration::from_secs(1))
            .unwrap();
    let foreign = File::open(directory.path().join("fixed-close-owner")).unwrap();
    assert!(observer.mint(&foreign, ReadyExpiry(123)).is_err());
    observer.abandon();
    let abandoned = stable_snapshot(&fixture.pools).await;
    assert!(abandoned.metadata_bytes >= before_observer.metadata_bytes + 4096);
    assert_eq!(abandoned.connections, 1);
    drop(observer); // Only this BEFORE-ioctl refusal can drop its local metadata.
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn exhausted_node_allowance_refuses_before_any_open() {
    let fixture = Fixture::new(config());
    let entered = Arc::new(AtomicBool::new(false));
    let mut holds = Vec::new();
    while let Ok(charge) = fixture.pools.reserve_protocol_metadata(1024 * 1024) {
        holds.push(charge);
    }
    let before = stable_snapshot(&fixture.pools).await;
    let flag = Arc::clone(&entered);
    assert!(start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(5),
        move || {
            flag.store(true, Ordering::Release);
            File::open("/dev/null").map_err(|_| error(StreamErrorCode::IoFailed))
        },
        |_, _| Ok(())
    )
    .await
    .is_err());
    assert!(!entered.load(Ordering::Acquire));
    assert_eq!(stable_snapshot(&fixture.pools).await, before);
    drop(holds);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn possible_failed_open_retains_original_node_charge() {
    let fixture = Fixture::new(config());
    let before = stable_snapshot(&fixture.pools).await;
    let inspect = Arc::clone(&fixture.pools);
    assert!(start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(5),
        move || {
            let admitted = blocking_snapshot(&inspect);
            assert!(admitted.metadata_bytes >= before.metadata_bytes + 1024 * 1024);
            assert_eq!(admitted.connections, before.connections + 1);
            Err(error(StreamErrorCode::Unsupported))
        },
        |_, _| panic!("failed open cannot initialize")
    )
    .await
    .is_err());
    quarantined(&fixture.pools).await;
    let retained = stable_snapshot(&fixture.pools).await;
    assert_eq!(retained.connections, before.connections + 1);
    assert!(retained.metadata_bytes >= before.metadata_bytes + 1024 * 1024);
}

// The accepted-close control below must get a cleanup slot. Run pool
// maintenance on this runtime thread so it cannot race the synchronous
// try-lock. The physical descriptor work still runs on the blocking table.
#[tokio::test]
async fn postopen_failure_closes_real_fd_without_refunding_backing() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("postopen-owner");
    let original = path.clone();
    let (send, receive) = tokio::sync::oneshot::channel();
    let before = stable_snapshot(&fixture.pools).await;
    assert!(start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(5),
        move || { File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)) },
        move |file, _| {
            let link = descriptor(file);
            assert_eq!(std::fs::read_link(&link).unwrap(), original);
            send.send(link).unwrap();
            Err(error(StreamErrorCode::Unsupported))
        }
    )
    .await
    .is_err());
    let link = receive.await.unwrap();
    quarantined(&fixture.pools).await;
    assert_ne!(
        std::fs::read_link(link).ok(),
        Some(directory.path().join("postopen-owner"))
    );
    let retained = stable_snapshot(&fixture.pools).await;
    assert_eq!(retained.connections, 1);
    assert!(retained.metadata_bytes >= before.metadata_bytes + 1024 * 1024);
    partitioned_bank_retention_control().await;
}

async fn partitioned_bank_retention_control() {
    for accepted_close in [false, true] {
        let fixture = Fixture::new(config());
        let before = stable_snapshot(&fixture.pools).await;
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("partitioned-no-observer");
        let original = path.clone();
        let mut content = vec![0; FRAME_BYTES];
        content.extend_from_slice(&frame(CLOSED, 123));
        std::fs::write(&path, content).unwrap();
        let (send, receive) = tokio::sync::oneshot::channel();
        let deadline = Instant::now() + Duration::from_secs(5);
        let observation = retirement::Owner::reserve(&fixture.pools, deadline).unwrap();
        let result = start_initialized_with(
            Arc::clone(&fixture.pools),
            &fixture.provider.inner.installed,
            deadline,
            Some(observation),
            BankReturn::ReclaimFixedBank,
            move || {
                std::fs::OpenOptions::new()
                    .read(true)
                    .write(true)
                    .open(path)
                    .map_err(|_| error(StreamErrorCode::IoFailed))
            },
            move |resource, _| {
                send.send(descriptor(resource.descriptor.as_ref().unwrap()))
                    .unwrap();
                if accepted_close {
                    // The existing ordinary-file seam cannot mint a protected
                    // observation File or actual READY/Root-return proof.
                    Ok(Some(ReadyExpiry(123)))
                } else {
                    Err(error(StreamErrorCode::Unsupported))
                }
            },
        )
        .await;
        let link = receive.await.unwrap();
        if accepted_close {
            let receipt = result.unwrap().close().unwrap().wait().await.unwrap();
            assert_eq!(
                receipt.observation(),
                StreamKernelCloseObservation::RequestAccepted
            );
            drop(receipt);
        } else {
            assert!(result.is_err());
        }
        quarantined(&fixture.pools).await;
        assert_ne!(std::fs::read_link(link).ok(), Some(original));
        let retained = stable_snapshot(&fixture.pools).await;
        assert_eq!(retained.connections, 1);
        assert_eq!(retained.failed_cleanup, 1);
        assert!(retained.metadata_bytes >= before.metadata_bytes + 1024 * 1024 + 4096);
    }
}

// Keep maintenance on this task's runtime thread so it cannot contend for the
// admission mutex during synchronous Drop. The real close still runs on the
// original blocking-worker table; refusal/retained-FD behavior is tested below.
#[tokio::test]
async fn ready_owner_drop_closes_on_original_worker_and_retains_capacity() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("ready-owner");
    let original = path.clone();
    let (send, receive) = tokio::sync::oneshot::channel();
    let before = stable_snapshot(&fixture.pools).await;
    let owner = start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(5),
        move || File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)),
        move |file, _| {
            send.send(descriptor(file)).unwrap();
            Ok(())
        },
    )
    .await
    .unwrap();
    let link = receive.await.unwrap();
    assert_eq!(std::fs::read_link(&link).unwrap(), original);
    let ready = stable_snapshot(&fixture.pools).await;
    assert_eq!(ready.failed_cleanup, 0);
    assert_eq!(ready.cleanup_jobs, before.cleanup_jobs + 1);
    drop(owner);
    tokio::time::timeout(Duration::from_secs(5), async {
        loop {
            let snapshot = stable_snapshot(&fixture.pools).await;
            // The quarantined connection retains its original maintenance
            // permit; only the additional physical close job must retire.
            if snapshot.failed_cleanup == 1 && snapshot.cleanup_jobs == ready.cleanup_jobs {
                break;
            }
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    })
    .await
    .expect("original close worker must finish while retaining its connection");
    assert_ne!(std::fs::read_link(link).ok(), Some(original));
    let retained = stable_snapshot(&fixture.pools).await;
    assert_eq!(retained.connections, 1);
    assert!(retained.metadata_bytes >= before.metadata_bytes + 1024 * 1024);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn abandoned_waiter_cannot_drop_running_job_or_late_returned_owner() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("abandoned-owner");
    let original = path.clone();
    let (entered, observed) = tokio::sync::oneshot::channel();
    let (release, blocked) = std::sync::mpsc::channel();
    let provider = fixture.provider.clone();
    let pools = Arc::clone(&fixture.pools);
    let startup = tokio::spawn(async move {
        start_with(
            pools,
            &provider.inner.installed,
            Instant::now() + Duration::from_secs(20),
            move || File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)),
            move |file, _| {
                entered.send(descriptor(file)).unwrap();
                blocked.recv_timeout(Duration::from_secs(5)).unwrap();
                Ok(())
            },
        )
        .await
    });
    let link = observed.await.unwrap();
    startup.abort();
    match startup.await {
        Err(error) => assert!(error.is_cancelled()),
        Ok(_) => panic!("the logical result waiter was cancelled"),
    }
    assert_eq!(std::fs::read_link(&link).unwrap(), original);
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
    release.send(()).unwrap();
    quarantined(&fixture.pools).await;
    assert_ne!(std::fs::read_link(link).ok(), Some(original));
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn unavailable_cleanup_slot_keeps_fd_and_backing_without_inline_close() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("cleanup-refusal-owner");
    let original = path.clone();
    let (send, receive) = tokio::sync::oneshot::channel();
    let deadline = Instant::now() + Duration::from_secs(10);
    let owner = start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        deadline,
        move || File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)),
        move |file, _| {
            send.send(descriptor(file)).unwrap();
            Ok(())
        },
    )
    .await
    .unwrap();
    let link = receive.await.unwrap();
    let client = fixture
        .pools
        .client::<Resource>(&fixture.provider.inner.installed, u16::MAX)
        .unwrap();
    let mut cleanup_holds = Vec::new();
    while let Ok(hold) = fixture.pools.maintenance(&client, deadline, 1) {
        cleanup_holds.push(hold);
    }
    drop(owner);
    quarantined(&fixture.pools).await;
    assert_eq!(std::fs::read_link(link).unwrap(), original);
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
    drop(cleanup_holds);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cleanup_panic_keeps_original_connection_after_lost_unit_result() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("cleanup-panic-owner");
    let original = path.clone();
    let (send, receive) = tokio::sync::oneshot::channel();
    let mut owner = start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(10),
        move || File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)),
        move |file, _| {
            send.send(descriptor(file)).unwrap();
            Ok(())
        },
    )
    .await
    .unwrap();
    let link = receive.await.unwrap();
    let mut connection = owner.connection.take().unwrap();
    let admission_deadline = Instant::now() + Duration::from_secs(5);
    let job = loop {
        match fixture.pools.cleanup_blocking_quarantined(connection, |_| {
            panic!("physical close interrupted before descriptor take")
        }) {
            Ok(job) => break job,
            Err((reason, returned))
                if is_snapshot_busy(&reason) && Instant::now() < admission_deadline =>
            {
                // A contended bookkeeping lock is not admission. Keep the exact
                // returned connection and try again without closing or refunding it.
                connection = returned;
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
            Err((reason, _)) => panic!("admitted exact cleanup: {reason:?}"),
        }
    };
    assert!(job.wait().await.is_err());
    quarantined(&fixture.pools).await;
    assert_eq!(std::fs::read_link(link).unwrap(), original);
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn original_deadline_does_not_refund_a_blocked_native_constructor() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("deadline-owner");
    let original = path.clone();
    let (entered, observed) = tokio::sync::oneshot::channel();
    let (release, blocked) = std::sync::mpsc::channel();
    let provider = fixture.provider.clone();
    let pools = Arc::clone(&fixture.pools);
    let startup = tokio::spawn(async move {
        start_with(
            pools,
            &provider.inner.installed,
            Instant::now() + Duration::from_secs(1),
            move || File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)),
            move |file, _| {
                entered.send(descriptor(file)).unwrap();
                blocked.recv_timeout(Duration::from_secs(5)).unwrap();
                Ok(())
            },
        )
        .await
    });
    let link = observed.await.unwrap();
    match startup.await.unwrap() {
        Err(failure) => assert_eq!(failure.code, StreamErrorCode::Timeout),
        Ok(_) => panic!("the physical constructor remains blocked"),
    }
    assert_eq!(std::fs::read_link(&link).unwrap(), original);
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
    release.send(()).unwrap();
    quarantined(&fixture.pools).await;
    assert_ne!(std::fs::read_link(link).ok(), Some(original));
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn constructor_panic_retains_prepaid_backing_and_closes_real_fd() {
    let fixture = Fixture::new(config());
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("constructor-panic-owner");
    let original = path.clone();
    let (send, receive) = tokio::sync::oneshot::channel();
    assert!(start_with(
        Arc::clone(&fixture.pools),
        &fixture.provider.inner.installed,
        Instant::now() + Duration::from_secs(5),
        move || File::create(path).map_err(|_| error(StreamErrorCode::IoFailed)),
        move |file, _| {
            send.send(descriptor(file)).unwrap();
            panic!("constructor unwound after actual open");
        }
    )
    .await
    .is_err());
    let link = receive.await.unwrap();
    quarantined(&fixture.pools).await;
    assert_ne!(std::fs::read_link(link).ok(), Some(original));
    assert_eq!(stable_snapshot(&fixture.pools).await.connections, 1);
}
