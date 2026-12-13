"""Run the same captured outside Go mail library and compare the original peer sessions."""
import asyncio
import json
from pathlib import Path
import tempfile

from tools.build_process import run_bounded
from tools.go_native_reference import native_environment
from tools.guest_dependency_inputs import capture_source
from tools.installed_smtp_tls_peer import DELIVERIES, MESSAGE, StartTlsPeer, check_retired_root
from tools.owned_test_process import run_owned_async
from tools.phase2_operator_process import require, write_json
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import digest, read_file
from tools.qualify_go_smtp_tls_runtime import REFERENCE_GO_SHA


# Selected from the original Linux Go archive fixed in the SDK toolchain lock.
STOCK_SOURCES = {
    'runtime/proc.go': '40d15ce858cf058cff92606001a29ee1689db88c121a2f0c283163a0d64a7375',
    'net/dial.go': 'b1213168e51f9daa3ad11c8e1612144dc430d681b62c9a4c3e3292136d8997fd',
    'crypto/tls/handshake_client.go': '99aea7c90e6a688c4e3a08371c7a2c3a91c5fab6633115c68e8a66512ad8410e',
    'crypto/x509/verify.go': 'a239364c8fd240db693be8ec4f82e84958d9b4e4f265ff3923499e2161a34d86',
}


MAIN = '''package main

import (
    "fmt"
    "io"
    "os"
    app @application@
)

func main() {
    if len(os.Args) != 2 {
        os.Exit(2)
    }
    settings, err := os.Open(os.Args[1])
    if err != nil {
        os.Exit(2)
    }
    defer settings.Close()
    input, err := io.ReadAll(io.LimitReader(settings, 16385))
    if err != nil || len(input) > 16384 {
        os.Exit(2)
    }
    fmt.Println(app.Run(6, string(input)))
}
'''


async def deliver(binary, environment, peer):
    rows = []
    settings = binary.parent / 'peer.json'
    write_json(settings, {'address': '127.0.0.1:' + str(peer.port), 'serverName': peer.server_name,
                          'rootPEM': peer.root_pem})
    for label, scenario, expected in DELIVERIES:
        if scenario == 'retired-root':
            peer.rotate(binary.parent / 'replacement-certificates')
        if label == 'delivery-fresh':
            settings = binary.parent / 'new-peer.json'
            write_json(settings, {'address': '127.0.0.1:' + str(peer.port), 'serverName': peer.server_name,
                                  'rootPEM': peer.root_pem})
        peer.next_delivery(scenario)
        before = peer.attempts
        process = await run_owned_async([str(binary), str(settings)], cwd=binary.parent, env=environment,
                                        timeout=12, maximum=4096, separate_stderr=True)
        async with asyncio.timeout(2):
            while peer.clients:
                await asyncio.sleep(0.001)
        require(process.cleaned and process.returncode == 0 and process.output == (expected + '\n').encode()
                and peer.attempts == before + 1 and not (peer.expired or peer.rejected),
                'go-stock-original-delivery-' + label)
        session = dict(peer.sessions[-1])
        rows.append({'case': label, 'value': [expected], 'connections': peer.attempts - before, 'peerSession': session})
        if scenario == 'retired-root':
            check_retired_root(session)
            continue
        committed = scenario != 'refuse-recipient'
        require(session['version'] == 'TLSv1.3' and session['noop']
                and session['committedBytes'] == (len(MESSAGE) if committed else 0)
                and session['quit'] == session['acknowledged'] == (scenario == 'accept'),
                'go-stock-committed-delivery-' + label)
    return rows


def observe(project: Path, go: Path, output: Path):
    original_go = file_identity(go)
    source = capture_source(project, 'go')
    with tempfile.TemporaryDirectory(prefix='lsf-stock-go-mail-') as name:
        staged = Path(name)
        work = staged / 'project'
        work.mkdir()
        closure, selected, environment = native_environment(source, work, staged)
        pins = json.loads(read_file(project / 'vendor/lsf/sdk/go-guest/toolchain.lock.json'))
        goroot = Path(run_bounded([str(go), 'env', 'GOROOT'], work, environment, 10, 65536).stdout.decode().strip())
        sources = {path: digest(read_file(goroot / 'src' / path)) for path in STOCK_SOURCES}
        require(original_go['sha256'] == 'sha256:' + REFERENCE_GO_SHA
                and all(sources[path] == 'sha256:' + sha for path, sha in STOCK_SOURCES.items()),
                'go-mail-reference-stock-runtime')
        version = run_bounded([str(go), 'version'], work, environment, 10, 65536).stdout.decode().split()
        require(len(version) == 4 and version[2:] == [pins['go']['version'], 'linux/amd64'],
                'go-mail-reference-compiler')
        harness = staged / 'main.go'
        harness.write_text(MAIN.replace('@application@', json.dumps(selected['module'] + '/src')), encoding='utf-8')
        binary = staged / 'mail'
        run_bounded([str(go), 'build', '-mod=readonly', '-trimpath', '-o', str(binary), str(harness)],
                    work, environment, 105, 65536)
        peer = StartTlsPeer(staged / 'certificates')
        try:
            cases = peer.loop.run_until_complete(deliver(binary, environment, peer))
        finally:
            peer.close()
        closure.check_unchanged()
        source.check_unchanged()
        require(file_identity(go) == original_go, 'go-mail-reference-tool-changed')
        result = {'go': original_go, 'binary': file_identity(binary, 64 * 1024**2),
                  'applicationSource': digest(read_file(project / 'src/main.go')), 'harness': digest(harness.read_bytes()),
                  'dependencyIdentity': closure.identity, 'runtimeSources': sources, 'cases': cases}
        write_json(output, result)
        return result
