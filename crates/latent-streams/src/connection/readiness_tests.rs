//! Real TCP readiness with deterministic audit-boundary injection. The gate
//! and audit failure are test doubles, not durable-journal or guest evidence.
use super::{ConnectionOwner, TestWritePoint};
use crate::{
    tests::{config, fixture::Fixture},
    StreamErrorCode,
};
use latent_capabilities::broker::network::{
    OutboundStreamInvoker, StreamConnectRequest, StreamInterest, StreamState,
};
use latent_policy::capability::{MutationRequest, RecordKind};
use std::time::Duration;
use tokio::{io::AsyncReadExt, net::TcpListener};

async fn fixture() -> (Fixture, TcpListener) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let mut configuration = config();
    configuration.destinations[0].endpoint.port = listener.local_addr().unwrap().port();
    (Fixture::new(configuration), listener)
}

fn request(fixture: &Fixture) -> StreamConnectRequest {
    StreamConnectRequest {
        endpoint: fixture.provider.inner.config.destinations[0]
            .endpoint
            .clone(),
        timeout_millis: None,
    }
}

fn owner(fixture: &Fixture) -> ConnectionOwner {
    fixture
        .provider
        .inner
        .connections
        .snapshot(0)
        .unwrap()
        .unwrap()
}

async fn closed(peer: &mut tokio::net::TcpStream) {
    let mut byte = [0];
    match tokio::time::timeout(Duration::from_secs(1), peer.read(&mut byte))
        .await
        .expect("bounded physical socket retirement")
    {
        Ok(0) => {}
        Err(error) if error.kind() == std::io::ErrorKind::ConnectionReset => {}
        other => panic!("expected actual TCP retirement: {other:?}"),
    }
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn immediate_transfers_share_the_original_stream_without_late_io() {
    use latent_capabilities::broker::network::{StreamReadResult, StreamWriteResult};
    use tokio::io::AsyncWriteExt;

    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    let stream = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut peer, _) = listener.accept().await.unwrap();
    let owner = owner(&fixture);
    let idle = owner.state.lock().unwrap().last_progress;
    assert!(matches!(
        stream.try_read(3).unwrap().await.unwrap(),
        StreamReadResult::WouldBlock
    ));
    assert_eq!(owner.state.lock().unwrap().last_progress, idle);
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 0);
    assert_eq!(stream.inspect().delivered_read_bytes, 0);

    peer.write_all(b"one").await.unwrap();
    let chunk = stream.read(3, None).unwrap().await.unwrap().unwrap();
    assert_eq!(chunk.bytes(), b"one");
    drop(chunk);
    peer.write_all(b"two").await.unwrap();
    assert!(
        stream
            .ready(StreamInterest::Readable, None)
            .unwrap()
            .await
            .unwrap()
            .readable
    );
    let StreamReadResult::Bytes(chunk) = stream.try_read(3).unwrap().await.unwrap() else {
        panic!("ready TCP bytes were not handed to the paid stream chunk");
    };
    assert_eq!(chunk.bytes(), b"two");
    drop(chunk);

    let written = stream
        .try_write_from(4, &mut || Ok(b"sent".to_vec()))
        .unwrap()
        .await
        .unwrap();
    assert!(matches!(written, StreamWriteResult::Written(4)));
    let mut buffer = [0; 4];
    peer.read_exact(&mut buffer).await.unwrap();
    assert_eq!(&buffer, b"sent");
    peer.shutdown().await.unwrap();
    assert!(
        stream
            .ready(StreamInterest::Readable, None)
            .unwrap()
            .await
            .unwrap()
            .readable
    );
    assert!(matches!(
        stream.try_read(1).unwrap().await.unwrap(),
        StreamReadResult::Eof
    ));
    assert_eq!(stream.inspect().accepted_write_bytes, 4);
    assert_eq!(stream.inspect().delivered_read_bytes, 6);
    stream.close().await.unwrap();
    closed(&mut peer).await;
    drop((owner, peer, session, listener));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn companion_observes_two_real_sockets_with_ordered_duplicate_interests() {
    use latent_capabilities::broker::network::nonblocking::{
        Events, Interest, Observation, Target, Watch,
    };
    use std::time::Instant;
    use tokio::io::AsyncWriteExt;

    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    let first = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut original, _) = listener.accept().await.unwrap();
    let second = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut other, _) = listener.accept().await.unwrap();
    let read = Interest {
        readable: true,
        ..Default::default()
    };
    let write = Interest {
        writable: true,
        ..Default::default()
    };
    let priority = Interest {
        priority: true,
        ..Default::default()
    };
    let a = Target::Established(first.as_ref());
    let b = Target::Established(second.as_ref());
    let empty = [
        Watch {
            target: a,
            interest: read,
        },
        Watch {
            target: a,
            interest: priority,
        },
    ];
    let sample = fixture
        .provider
        .observe(&session, &empty, Instant::now(), Some(0))
        .unwrap();
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 1);
    assert!(first.ready(StreamInterest::Readable, Some(0)).is_err());
    assert_eq!(sample.await.unwrap(), Observation::Elapsed);
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 0);
    let started = Instant::now();
    assert_eq!(
        fixture
            .provider
            .observe(&session, &empty, started, Some(15))
            .unwrap()
            .await
            .unwrap(),
        Observation::Elapsed
    );
    assert!(started.elapsed() >= Duration::from_millis(15));

    // The test peer supplies TCP urgent data. The guest only observes its priority indication.
    assert_eq!(
        rustix::net::send(&original, b"!", rustix::net::SendFlags::OOB).unwrap(),
        1
    );
    other.write_all(b"b").await.unwrap();
    let watches = [
        Watch {
            target: b,
            interest: read,
        },
        Watch {
            target: a,
            interest: priority,
        },
        Watch {
            target: b,
            interest: write,
        },
        Watch {
            target: b,
            interest: priority,
        },
    ];
    let observed = fixture
        .provider
        .observe(&session, &watches, Instant::now(), Some(100))
        .unwrap();
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 2);
    let Observation::Ready { events, count } = observed.await.unwrap() else {
        panic!("no physical events");
    };
    assert_eq!(count, watches.len());
    assert_eq!(
        events[0],
        Events {
            readable: true,
            ..Default::default()
        }
    );
    assert_eq!(
        events[1],
        Events {
            priority: true,
            ..Default::default()
        }
    );
    assert_eq!(
        events[2],
        Events {
            writable: true,
            ..Default::default()
        }
    );
    assert_eq!(events[3], Events::default());
    assert_eq!(second.inspect().delivered_read_bytes, 0);
    assert_eq!(
        second
            .read(1, None)
            .unwrap()
            .await
            .unwrap()
            .unwrap()
            .bytes(),
        b"b"
    );
    first.close().await.unwrap();
    second.close().await.unwrap();
    closed(&mut original).await;
    closed(&mut other).await;
    drop((session, original, other, listener));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn companion_connect_returns_before_durable_completion_and_transfers_one_socket() {
    use latent_capabilities::broker::network::nonblocking::ConnectStatus;
    use tokio::io::AsyncWriteExt;
    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    let (entered, reached) = tokio::sync::oneshot::channel();
    let (release, resume) = tokio::sync::oneshot::channel();
    *fixture.provider.inner.connect_audit_gate.lock().unwrap() = Some((entered, resume));
    let attempt = fixture
        .provider
        .begin_connect(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut original, _) = listener.accept().await.unwrap();
    assert_eq!(
        attempt.status().unwrap().await.unwrap(),
        ConnectStatus::Pending
    );
    reached.await.unwrap();
    release.send(()).unwrap();
    assert_eq!(
        attempt.status().unwrap().await.unwrap(),
        ConnectStatus::Connected
    );
    let stream = attempt.finish().unwrap().await.unwrap();
    original.write_all(b"one").await.unwrap();
    assert_eq!(
        stream
            .read(3, None)
            .unwrap()
            .await
            .unwrap()
            .unwrap()
            .bytes(),
        b"one"
    );
    assert_eq!(
        control
            .budget
            .snapshot_at(std::time::Instant::now())
            .outbound_requests,
        1
    );
    stream.close().await.unwrap();
    closed(&mut original).await;
    drop((session, original, listener));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn pending_cancel_and_premature_finish_consume_the_original_attempt() {
    use latent_capabilities::broker::network::nonblocking::ConnectStatus;
    for cancel in [true, false] {
        let (fixture, listener) = fixture().await;
        let (session, control) = fixture.session(5000);
        let (entered, reached) = tokio::sync::oneshot::channel();
        let (_release, resume) = tokio::sync::oneshot::channel();
        *fixture.provider.inner.connect_audit_gate.lock().unwrap() = Some((entered, resume));
        let attempt = fixture
            .provider
            .begin_connect(&session, request(&fixture))
            .unwrap()
            .await
            .unwrap();
        let (mut original, _) = listener.accept().await.unwrap();
        assert_eq!(
            attempt.status().unwrap().await.unwrap(),
            ConnectStatus::Pending
        );
        reached.await.unwrap();
        if cancel {
            attempt.cancel().unwrap().await.unwrap();
        } else {
            assert!(
                matches!(attempt.finish().unwrap().await, Err(failure) if failure.code == StreamErrorCode::InvalidState)
            );
        }
        closed(&mut original).await;
        assert_eq!(fixture.provider.usage().unwrap().connections, 0);
        assert_eq!(
            control
                .budget
                .snapshot_at(std::time::Instant::now())
                .outbound_requests,
            1
        );
        drop((session, original, listener));
        fixture.clean().await;
        drop(fixture);
        control.assert_native_settled();
    }
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn refused_connect_keeps_the_original_failure_until_consumed() {
    use latent_capabilities::broker::network::nonblocking::ConnectStatus;
    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    drop(listener);
    let attempt = fixture
        .provider
        .begin_connect(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let original = tokio::time::timeout(Duration::from_secs(2), async {
        loop {
            match attempt.status().unwrap().await.unwrap() {
                ConnectStatus::Pending => tokio::time::sleep(Duration::from_millis(5)).await,
                ConnectStatus::Connected => panic!("refused port became a connected socket"),
                ConnectStatus::Failed(failure) => break failure,
            }
        }
    })
    .await
    .unwrap();
    assert_eq!(original.code, StreamErrorCode::ConnectFailed);
    assert_eq!(
        attempt.status().unwrap().await.unwrap(),
        ConnectStatus::Failed(original)
    );
    assert!(matches!(attempt.finish().unwrap().await, Err(fault) if fault == original));
    assert_eq!(
        control
            .budget
            .snapshot_at(std::time::Instant::now())
            .outbound_requests,
        1
    );
    drop(session);
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn connecting_watches_report_only_terminal_connect_completion() {
    use latent_capabilities::broker::network::nonblocking::{
        Events, Interest, Observation, Target, Watch,
    };
    use std::time::Instant;
    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    let stream = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut established, _) = listener.accept().await.unwrap();
    let (entered, reached) = tokio::sync::oneshot::channel();
    let (release, resume) = tokio::sync::oneshot::channel();
    *fixture.provider.inner.connect_audit_gate.lock().unwrap() = Some((entered, resume));
    let attempt = fixture
        .provider
        .begin_connect(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut connecting, _) = listener.accept().await.unwrap();
    let writable = Interest {
        writable: true,
        ..Default::default()
    };
    let pending = Watch {
        target: Target::Connecting(attempt.as_ref()),
        interest: writable,
    };
    let watches = [
        pending,
        Watch {
            target: Target::Established(stream.as_ref()),
            interest: writable,
        },
        pending,
    ];
    let operation = fixture
        .provider
        .observe(&session, &watches, Instant::now(), Some(0))
        .unwrap();
    assert!(attempt.status().is_err());
    let Observation::Ready { events, count } = operation.await.unwrap() else {
        panic!("established stream was writable");
    };
    assert_eq!(count, 3);
    assert_eq!(events[0], Events::default());
    assert_eq!(
        events[1],
        Events {
            writable: true,
            ..Default::default()
        }
    );
    assert_eq!(events[2], Events::default());
    // The writable established socket may return the mixed observation before
    // the connecting socket reaches its separate, deliberately held audit.
    assert_eq!(
        fixture
            .provider
            .observe(&session, &[pending], Instant::now(), Some(25))
            .unwrap()
            .await
            .unwrap(),
        Observation::Elapsed
    );
    tokio::time::timeout(Duration::from_secs(1), reached)
        .await
        .unwrap()
        .unwrap();
    release.send(()).unwrap();
    let Observation::Ready { events, count } = fixture
        .provider
        .observe(&session, &[pending, pending], Instant::now(), Some(250))
        .unwrap()
        .await
        .unwrap()
    else {
        panic!("completed connect was not observed");
    };
    assert_eq!(count, 2);
    assert_eq!(
        events[0],
        Events {
            connect_complete: true,
            ..Default::default()
        }
    );
    assert_eq!(events[1], events[0]);
    let second = attempt.finish().unwrap().await.unwrap();
    second.close().await.unwrap();
    stream.close().await.unwrap();
    closed(&mut established).await;
    closed(&mut connecting).await;
    drop((session, established, connecting, listener));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[cfg(target_os = "linux")]
#[tokio::test]
async fn backpressure_returns_the_accepted_prefix_without_a_late_write() {
    use latent_capabilities::broker::network::StreamWriteResult;
    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(9000);
    let stream = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut peer, _) = listener.accept().await.unwrap();
    socket2::SockRef::from(&peer)
        .set_recv_buffer_size(16 * 1024)
        .unwrap();
    let mut expected = Vec::new();
    let mut blocked = false;
    for marker in 1..64 {
        const WINDOW: usize = 16 * 1024;
        let result = stream
            .try_write_from(WINDOW, &mut || Ok(vec![marker; WINDOW]))
            .unwrap()
            .await
            .unwrap();
        match result {
            StreamWriteResult::Written(count) => {
                let count = count as usize;
                assert!((1..=WINDOW).contains(&count));
                expected.extend(std::iter::repeat_n(marker, count));
            }
            StreamWriteResult::WouldBlock => {
                blocked = true;
                break;
            }
        }
    }
    assert!(blocked && !expected.is_empty());
    assert_eq!(stream.inspect().accepted_write_bytes, expected.len() as u64);
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 0);
    let mut observed = vec![0; expected.len()];
    tokio::time::timeout(Duration::from_secs(2), peer.read_exact(&mut observed))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(observed, expected);
    assert_eq!(
        stream.write(b"next".to_vec(), None).unwrap().await.unwrap(),
        4
    );
    let mut next = [0; 4];
    peer.read_exact(&mut next).await.unwrap();
    assert_eq!(&next, b"next");
    stream.close().await.unwrap();
    closed(&mut peer).await;
    drop((session, peer, listener));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

#[derive(Clone, Copy, Debug)]
enum Completion {
    Current,
    Revoked,
    Abandoned,
    AuditFailed,
    Expired,
}

fn revoke(fixture: &Fixture) {
    fixture
        .policies
        .mutate(
            MutationRequest {
                tenant: "a",
                actor: "operator",
                id: "p",
                kind: RecordKind::Policy,
                operation_id: "ready-completion-revoke",
                expected_revision: 2,
                document: None,
            },
            std::time::Instant::now() + Duration::from_secs(1),
            |_| Ok(()),
        )
        .unwrap();
}

#[expect(
    clippy::too_many_lines,
    reason = "One original TCP connection and audit boundary through physical retirement."
)]
async fn completion_case(completion: Completion, timeout: Option<u32>) {
    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    let baseline = control.native_session_bytes();
    let stream = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut peer, _) = listener.accept().await.unwrap();
    let owner = owner(&fixture);
    let last_progress = owner.state.lock().unwrap().last_progress;
    let expiry = owner.deadline.min(last_progress + owner.idle);
    let held_read = stream.read(1, None).unwrap();
    let (entered, release) = owner.test_write_gate(TestWritePoint::AuditPending);
    let mut ready = stream.ready(StreamInterest::Writable, timeout).unwrap();
    tokio::select! {
        result = &mut ready => panic!("readiness escaped the audit gate: {result:?}"),
        reached = tokio::time::timeout(Duration::from_secs(1), entered) => {
            reached.expect("bounded audit gate").unwrap();
        }
    }
    // Observing writability neither transfers bytes nor frees the paid waiter.
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 2);
    assert_eq!(fixture.pools.snapshot().unwrap().connections, 1);
    assert!(control.budget.host_memory_bytes() > baseline);
    assert_eq!(stream.inspect().state, StreamState::Open);
    assert!(!stream.inspect().application_write_attempted);
    assert_eq!(stream.inspect().accepted_write_bytes, 0);
    assert_eq!(stream.inspect().delivered_read_bytes, 0);
    assert!(stream.ready(StreamInterest::Writable, None).is_err());
    match completion {
        Completion::Current | Completion::Abandoned => {}
        Completion::Revoked => revoke(&fixture),
        Completion::AuditFailed => owner.test_fail_audit_once(),
        Completion::Expired => tokio::time::sleep_until(expiry.into()).await,
    }
    if matches!(completion, Completion::Abandoned) {
        drop(ready);
        drop(release);
    } else {
        release.send(()).unwrap();
        let result = tokio::time::timeout(Duration::from_secs(1), ready)
            .await
            .expect("bounded readiness completion");
        match completion {
            Completion::Current => {
                let result = result.unwrap();
                assert!(result.writable);
                assert!(!result.readable);
            }
            Completion::Revoked => assert!(result.is_err(), "revocation became readiness"),
            Completion::AuditFailed => {
                let failure = result.unwrap_err();
                assert_eq!(failure.code, StreamErrorCode::Uncertain);
                assert_eq!(failure.accepted_prefix_bytes, 0);
                assert!(!failure.may_have_applied);
            }
            Completion::Expired => {
                assert_eq!(result.unwrap_err().code, StreamErrorCode::Timeout);
            }
            Completion::Abandoned => unreachable!(),
        }
    }
    assert_eq!(owner.state.lock().unwrap().last_progress, last_progress);
    assert_eq!(fixture.provider.usage().unwrap().pending_operations, 1);
    if matches!(completion, Completion::Current) {
        assert_eq!(stream.inspect().state, StreamState::Open);
        // A later observation reuses the same connection, not a new dial.
        assert!(
            stream
                .ready(StreamInterest::Writable, None)
                .unwrap()
                .await
                .unwrap()
                .writable
        );
        drop(held_read);
        stream.close().await.unwrap();
    } else {
        assert_eq!(stream.inspect().state, StreamState::Stopping);
        assert_eq!(fixture.pools.snapshot().unwrap().connections, 1);
        assert!(control.budget.host_memory_bytes() > baseline);
        let mut copied = false;
        assert!(stream
            .write_from(1, None, &mut || {
                copied = true;
                Ok(vec![0])
            })
            .is_err());
        assert!(!copied, "terminal readiness allowed another input copy");
        drop(held_read);
        assert_eq!(stream.inspect().state, StreamState::Failed);
        drop(stream);
    }
    closed(&mut peer).await;
    assert_eq!(fixture.provider.usage().unwrap().connections, 0);
    assert_eq!(fixture.pools.snapshot().unwrap().connections, 0);
    assert_eq!(
        control
            .budget
            .snapshot_at(std::time::Instant::now())
            .outbound_requests,
        1
    );
    drop((owner, peer, session, listener));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}

async fn bounded(completion: Completion) {
    tokio::time::timeout(Duration::from_secs(12), async {
        // None follows the original wait path; a finite timeout selects the
        // plain-TCP observation branch. Linux also supports a physical snapshot.
        completion_case(completion, None).await;
        completion_case(completion, Some(1000)).await;
        #[cfg(target_os = "linux")]
        completion_case(completion, Some(0)).await;
    })
    .await
    .expect("bounded readiness audit-boundary control");
}

#[tokio::test]
async fn successful_readiness_releases_only_its_waiter_and_never_renews_idle() {
    bounded(Completion::Current).await;
}

#[tokio::test]
async fn revocation_during_successful_readiness_audit_prevents_handoff() {
    bounded(Completion::Revoked).await;
}

#[tokio::test]
async fn dropped_successful_readiness_audit_retains_original_socket_until_read_drop() {
    bounded(Completion::Abandoned).await;
}

#[tokio::test]
async fn failed_successful_readiness_audit_fences_connection_without_claiming_io() {
    bounded(Completion::AuditFailed).await;
}

#[tokio::test]
async fn original_expiry_during_readiness_audit_wins_over_ready_result() {
    bounded(Completion::Expired).await;
}

#[tokio::test]
async fn close_waits_for_the_original_physical_state_during_inspection() {
    let (fixture, listener) = fixture().await;
    let (session, control) = fixture.session(5000);
    let stream = fixture
        .provider
        .start(&session, request(&fixture))
        .unwrap()
        .await
        .unwrap();
    let (mut peer, _) = listener.accept().await.unwrap();
    let original = owner(&fixture);
    let observed = original.clone();
    let mut close = stream.close();
    let (entered, held) = tokio::sync::oneshot::channel();
    let (release, resume) = std::sync::mpsc::channel();
    let inspector = std::thread::spawn(move || {
        let _state = original.state.lock().unwrap();
        entered.send(()).unwrap();
        resume.recv_timeout(Duration::from_secs(2)).unwrap();
    });
    held.await.unwrap();
    assert_eq!(
        observed.usage().unwrap_err().code,
        StreamErrorCode::Exhausted
    );
    drop(observed);
    let early = tokio::time::timeout(Duration::from_millis(75), &mut close).await;
    release.send(()).unwrap();
    inspector.join().unwrap();
    assert!(early.is_err(), "close settled during inspection: {early:?}");
    assert_eq!(close.await.unwrap().state, StreamState::Closed);
    closed(&mut peer).await;
    drop((peer, session));
    fixture.clean().await;
    drop(fixture);
    control.assert_native_settled();
}
