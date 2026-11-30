"""Temporary exact-preimage conductor; not a deliverable source change."""
from pathlib import Path
import hashlib
import json
import sys

ROOT = Path.cwd()
RUST = 'crates/latent-capabilities/src/broker/pools/client/dial_custody_tests.rs'
BROWSER = 'tools/browser-boundary/build.mjs'
TEST = 'tools/tests/test_renderer_dependencies.py'
EXPECTED = {
    RUST: '1ffe952799c392e9a6148c02a439eabfa568a361b8b7b6134e31d1f77b16827c',
    BROWSER: 'aa111db9b80d7804e47f3122443de81fc39d2adbe3b401ce65968fe37bc76c5e',
    TEST: '5067e8308d847c6348e728f5f15b3b83daa4fbe0501fb73234cb1ea101b6d3b1',
}

def replace(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def repair_rust(text):
    start = text.index('    // The pool maintenance owner may hold its snapshot lock after the')
    end = text.index('    assert!(snapshot.metadata_bytes < original_metadata);', start)
    old = text[start:end]
    helper = '''// Maintenance may briefly own the registry or a client's backoff lock at
// any observation point. Retry only the non-blocking snapshot, not retirement
// or its assertions; a permanently busy observation still fails the test.
async fn pool_snapshot(pools: &ProviderPools) -> super::super::ProviderPoolSnapshot {
    tokio::time::timeout(Duration::from_secs(2), async {
        loop {
            match pools.snapshot() {
                Ok(snapshot) => break snapshot,
                Err(error)
                    if error.code == latent_core::PlatformErrorCode::ResourceExhausted
                        && error.message == "capability-busy" =>
                {
                    tokio::task::yield_now().await;
                }
                Err(error) => panic!("pool snapshot failed: {error:?}"),
            }
        }
    })
    .await
    .expect("bounded pool snapshot")
}

#[tokio::test]
async fn pool_snapshot_waits_for_registry_and_client_observation_locks() {
    use std::{
        future::Future,
        task::{Context, Poll, Waker},
    };
    let setup = Setup::new(single());
    let before = pool_snapshot(&setup.pools).await;
    let mut registry = Box::pin(pool_snapshot(&setup.pools));
    {
        let _held = setup.pools.inner.state.lock().unwrap();
        assert!(matches!(
            registry.as_mut().poll(&mut Context::from_waker(Waker::noop())),
            Poll::Pending
        ));
    }
    assert_eq!(registry.await, before);
    let mut client = Box::pin(pool_snapshot(&setup.pools));
    {
        let _held = setup.client.core.backoff.lock().unwrap();
        assert!(matches!(
            client.as_mut().poll(&mut Context::from_waker(Waker::noop())),
            Poll::Pending
        ));
    }
    assert_eq!(client.await, before);
    super::super::tests::fixture::clean(&setup.pools).await;
}

'''
    text = replace(text, old, '    let snapshot = pool_snapshot(&setup.pools).await;\n')
    assert text.count('setup.pools.snapshot().unwrap().metadata_bytes') == 2
    text = text.replace('setup.pools.snapshot().unwrap().metadata_bytes', 'pool_snapshot(&setup.pools).await.metadata_bytes')
    # These two tests use explicit native retirement workers. Serialize their
    # one-shot steps with background maintenance, which otherwise may hold idle.
    text = replace(text,
        '    let worker = std::thread::spawn(move || runner.progress_original_stream_quarantine());',
        '''    let owner = Arc::clone(&setup.pools.inner);
    let worker = std::thread::spawn(move || {
        // Finish any concurrent maintenance pass before this one-shot step.
        let _maintenance = owner.maintenance.lock().unwrap();
        runner.progress_original_stream_quarantine();
    });''')
    text = replace(text,
        '''    let worker = std::thread::spawn(move || {
        catch_unwind(AssertUnwindSafe(|| {
            runner.progress_original_stream_quarantine()
        }))
    });''',
        '''    let owner = Arc::clone(&setup.pools.inner);
    let worker = std::thread::spawn(move || {
        // Only this test worker drives the pending destructor. The ordinary
        // maintenance pass must finish inspecting the idle table first.
        let _maintenance = owner.maintenance.lock().unwrap();
        // Keep the guard outside catch_unwind: the deliberately panicking
        // waker must not poison unrelated pool maintenance.
        catch_unwind(AssertUnwindSafe(|| {
            runner.progress_original_stream_quarantine()
        }))
    });''')
    return replace(text, '#[tokio::test(flavor = "multi_thread", worker_threads = 2)]\nasync fn failed_dial_original_quota_survives_real_socket_retirement()',
        helper + '#[tokio::test(flavor = "multi_thread", worker_threads = 2)]\nasync fn failed_dial_original_quota_survives_real_socket_retirement()')


def repair_browser(text):
    text = replace(text, "assert.equal(tool('@angular/core/package.json').version, '22.2.4');", 
        "const angular = '22.2.6';\nassert.equal(tool('@angular/core/package.json').version, angular);")
    assert text.count("angular: '22.2.4'") == 2
    return text.replace("angular: '22.2.4'", "angular")


def repair_test(text):
    method = '''    def test_browser_boundary_uses_and_reports_the_current_exact_framework_pin(self):
        profile = json.loads((ROOT / "examples/renderer-profile/profile.json").read_bytes())
        script = (ROOT / "tools/browser-boundary/build.mjs").read_text(encoding="utf-8")
        pin = re.search(r"^const angular = '([^']+)';$", script, re.MULTILINE)
        self.assertIsNotNone(pin, "browser boundary requires an explicit reviewed framework pin")
        self.assertEqual(pin.group(1), profile["angular"])
        self.assertIn("assert.equal(tool('@angular/core/package.json').version, angular);", script)
        self.assertIn("JSON.stringify({angular, node: process.version,", script)
        self.assertIn("JSON.stringify({angular, built: true,", script)

'''
    return replace(text, '    def test_locked_angular_peers_match_the_declared_framework_versions(self):',
                   method + '    def test_locked_angular_peers_match_the_declared_framework_versions(self):')

selection = sys.argv[1]
selected = {RUST: repair_rust} if selection == 'rust' else {BROWSER: repair_browser, TEST: repair_test}
identities = []
for name, repair in selected.items():
    path = ROOT / name
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED[name], name
    modified = repair(raw.decode()).encode()
    path.write_bytes(modified)
    identities.append({'path': name, 'sha256': hashlib.sha256(modified).hexdigest(),
                       'gitBlob': hashlib.sha1(b'blob ' + str(len(modified)).encode() + b'\0' + modified).hexdigest()})
print(json.dumps(identities, indent=2))
