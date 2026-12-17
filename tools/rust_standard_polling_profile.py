"""Cooperative std hints, public channel, join and publication probes."""

from __future__ import annotations

import hashlib

from tools.dev_workflow.common import require

HINT = 'sdk/rust-standard-runtime/polling_hint.rs'
CHANNEL = 'sdk/rust-standard-runtime/channel_progress.rs.inc'
RECIPE = ('tools/rust_standard_polling_profile.py', HINT, CHANNEL)
ORIGINALS = {
    'std/src/sync/once.rs': '513f1d12e51c34cc7d6eb34dbe2442f28f42748553b6037fa63ff5ad73c20099',
    'std/src/sync/once_lock.rs': '7d8fdb47c28498eb28407402488b630c86734ca1f682892f9d05edd12a746d43',
    'std/src/sync/lazy_lock.rs': 'e51db9e22933d2d71f52d5f42b26852c2523b53753964ba960f5b13b44ea1f20',
    'std/src/lib.rs': '5fc980c8807ac2e1489c36396812a509872ec55601b5a6dd36cbc33963a75969',
    'std/src/sync/mpsc.rs': '6b915735b33c75205422c92203e7d0a1866c24a83cf363076fdef2fa062b6201',
    'std/src/thread/id.rs': 'd90dd05673d052597802f3f3f16a88aa0ed0647b59ef72253ec7c1c66c1f8bfa',
    'std/src/thread/join_handle.rs': '6ab7bc0aee8c46aa944315091da9ac8f9c87161391695ce29fab4cc88c96fe61',
    'std/src/thread/scoped.rs': '1b6a7e973c69b26c1883fde6e5665409afbd4dd38f4ca300ca0771033621e555',
    'std/src/sync/mpmc/utils.rs': 'b648ba80b5fb9d49cc9ba624d30de32dbf83d8c084e9518de35a9d99e942e721',
}


def publication_probes(selected):
    # Only public reads are checkpoints. Private initialization, exclusive
    # access and Drop must not acquire a turn while inspecting the state.
    once = 'std/src/sync/once.rs'
    lock = 'std/src/sync/once_lock.rs'
    lazy = 'std/src/sync/lazy_lock.rs'
    check = b'        self.inner.is_completed()\n'
    initialized = b'        self.once.is_completed()\n'
    get = b'    pub fn get(&self) -> Option<&T> {\n        if self.initialized() {'
    require(selected[once].count(check) == selected[lock].count(initialized) == selected[lock].count(get) == 1
            and selected[lazy].count(b'if this.once.is_completed() {') == 1, 'rust-thread-public-once-probes')
    selected[once] = selected[once].replace(check, b'''        let complete = self.inner.is_completed();
        #[cfg(all(target_arch = "wasm32", target_os = "unknown", target_vendor = "unknown", target_env = "", not(target_feature = "atomics")))]
        if !complete {
            crate::sys::thread::lsf::runtime::after_contended_probe();
        }
        complete
    }

    #[inline]
    pub(super) fn completed_without_scheduling(&self) -> bool {
        self.inner.is_completed()
''')
    selected[lock] = selected[lock].replace(initialized, b'        self.once.completed_without_scheduling()\n')
    selected[lock] = selected[lock].replace(get, get.replace(b'self.initialized()', b'self.once.is_completed()'))


def overlay(original, inputs):
    """Retain the upstream hint in every private spin path on this target."""
    selected = {path: original[path] for path in ORIGINALS}
    require(all(hashlib.sha256(selected[path]).hexdigest() == sha for path, sha in ORIGINALS.items()),
            'rust-thread-public-polling-originals')
    require('std/src/hint.rs' not in original, 'rust-thread-public-hint-module-collision')
    selected['std/src/lib.rs'] = selected['std/src/lib.rs'].replace(b'pub use core::hint;', b'pub mod hint;')
    selected['std/src/hint.rs'] = inputs[HINT]
    publication_probes(selected)
    # The mpmc backoff and the ThreadId fallback may hold runtime-private state.
    # This profile supplies its own PAL for Mutex and RwLock. alloc uses core directly.
    for path in ('std/src/thread/id.rs', 'std/src/sync/mpmc/utils.rs'):
        selected[path] = selected[path].replace(b'crate::hint::spin_loop', b'core::hint::spin_loop')

    for path in ('std/src/thread/join_handle.rs', 'std/src/thread/scoped.rs'):
        check = b'        self.0.is_finished()\n'
        require(selected[path].count(check) == 1, 'rust-thread-public-join-forwarder')
        selected[path] = selected[path].replace(check, b'''        let finished = self.0.is_finished();
        #[cfg(all(target_arch = "wasm32", target_os = "unknown", target_vendor = "unknown", target_env = "", not(target_feature = "atomics")))]
        if !finished {
            crate::sys::thread::lsf::runtime::after_contended_probe();
        }
        finished
''')

    path = 'std/src/sync/mpsc.rs'
    channel = selected[path]
    for name, argument in (('try_recv', ''), ('try_send', 't')):
        call = f'        self.inner.{name}({argument})'.encode()
        require(channel.count(call) == 1, 'rust-thread-public-channel-forwarder')
        channel = channel.replace(call, b'        lsf_' + name.encode() + b'(' + call.lstrip() + b')')
    selected[path] = channel + b'\n' + inputs[CHANNEL]
    return selected
