"""Cooperative std hints and completed public channel probes for the owned-thread target."""

from __future__ import annotations

import hashlib

from tools.dev_workflow.common import require

HINT = 'sdk/rust-standard-runtime/polling_hint.rs'
CHANNEL = 'sdk/rust-standard-runtime/channel_progress.rs.inc'
RECIPE = ('tools/rust_standard_polling_profile.py', HINT, CHANNEL)
ORIGINALS = {
    'std/src/lib.rs': '5fc980c8807ac2e1489c36396812a509872ec55601b5a6dd36cbc33963a75969',
    'std/src/sync/mpsc.rs': '6b915735b33c75205422c92203e7d0a1866c24a83cf363076fdef2fa062b6201',
    'std/src/thread/id.rs': 'd90dd05673d052597802f3f3f16a88aa0ed0647b59ef72253ec7c1c66c1f8bfa',
    'std/src/sync/mpmc/utils.rs': 'b648ba80b5fb9d49cc9ba624d30de32dbf83d8c084e9518de35a9d99e942e721',
}


def overlay(original, inputs):
    """Retain the upstream hint in every private spin path on this target."""
    selected = {path: original[path] for path in ORIGINALS}
    require(all(hashlib.sha256(selected[path]).hexdigest() == sha for path, sha in ORIGINALS.items()),
            'rust-thread-public-polling-originals')
    require('std/src/hint.rs' not in original, 'rust-thread-public-hint-module-collision')
    selected['std/src/lib.rs'] = selected['std/src/lib.rs'].replace(b'pub use core::hint;', b'pub mod hint;')
    selected['std/src/hint.rs'] = inputs[HINT]
    # The mpmc backoff and the ThreadId fallback may hold runtime-private state.
    # This profile supplies its own PAL for Mutex and RwLock. alloc uses core directly.
    for path in ('std/src/thread/id.rs', 'std/src/sync/mpmc/utils.rs'):
        selected[path] = selected[path].replace(b'crate::hint::spin_loop', b'core::hint::spin_loop')

    path = 'std/src/sync/mpsc.rs'
    channel = selected[path]
    for name, argument in (('try_recv', ''), ('try_send', 't')):
        call = f'        self.inner.{name}({argument})'.encode()
        require(channel.count(call) == 1, 'rust-thread-public-channel-forwarder')
        channel = channel.replace(call, b'        lsf_' + name.encode() + b'(' + call.lstrip() + b')')
    selected[path] = channel + b'\n' + inputs[CHANNEL]
    return selected
