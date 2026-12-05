"""Pin the unchanged std fallback and select only its outbound TCP implementation."""
import hashlib
import re

from tools.dev_workflow.common import require

ORIGINAL = 'std/src/sys/net/connection/unsupported.rs'
SHA256 = '1fbabd9bf68d45d8fb865f229182f03cd7fa7858f17ec6b711ae433f6202fa14'
PAL = 'sdk/rust-standard-runtime/tcp.rs'
CAPABILITY = 'latent:network/streams@0.1.0'
RECIPE = ('tools/rust_standard_tcp.py', PAL, 'wit/platform/network/package.wit',
          'sdk/rust-standard-network/Cargo.toml', 'sdk/rust-standard-network/src/lib.rs')


def overlay(original, inputs):
    raw = original[ORIGINAL]
    require(hashlib.sha256(raw).hexdigest() == SHA256, 'rust-standard-tcp-upstream-preimage')
    first = raw.index(b'pub struct TcpStream(!);')
    last = raw.index(b'pub struct TcpListener(!);', first)
    return {ORIGINAL: raw[:first] + b'include!("lsf_tcp.rs");\n\n' + raw[last:],
            'std/src/sys/net/connection/lsf_tcp.rs': inputs[PAL]}

def declare(files):
    from tools.rust_capsule_project import ROOT, read_file
    marker = b'world service {'
    current = files['wit/world.wit']
    require(current.count(marker) == 1, 'rust-standard-tcp-template-world')
    # A canonical synchronous entry is forbidden to block. Opt-in templates expose
    # an async entry while the ordinary dependency retains its synchronous std API.
    legacy = re.findall(rb'\b([a-z][a-z0-9-]*): func\(', current)
    files['wit/world.wit'] = current.replace(b': func(', b': async func(').replace(
        marker, marker + ('\n    import ' + CAPABILITY + ';').encode(), 1)
    files['wit/deps/network/package.wit'] = read_file(ROOT / 'wit/platform/network/package.wit')
    opening = b'wit_bindgen::generate!({'
    binding = files['src/lib.rs']
    mapping = ('"' + CAPABILITY + '": latent_guest::bindings::streams,').encode()
    require(binding.count(opening) == 1 and binding.count(b'with: {') <= 1, 'rust-standard-tcp-template-bindings')
    if b'with: {' in binding:
        binding = binding.replace(b'with: {', b'with: { ' + mapping, 1)
    else:
        binding = binding.replace(opening, opening + b' with: { ' + mapping + b' },', 1)
    # Change only the generated Guest implementation for this newly authored world.
    if not legacy:
        files['src/lib.rs'] = binding
        return
    declaration = b'::Guest for Capsule {'
    require(binding.count(declaration) == 1, 'rust-standard-tcp-template-guest')
    before, guest = binding.split(declaration)
    for name in legacy:
        method = b'fn ' + name.replace(b'-', b'_') + b'('
        require(guest.count(method) == 1, 'rust-standard-tcp-template-method')
        guest = guest.replace(method, b'async ' + method, 1)
    files['src/lib.rs'] = before + declaration + guest
