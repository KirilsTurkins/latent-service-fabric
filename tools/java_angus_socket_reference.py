"""Compare the published mail socket, Java address values and class loading on the stock JDK."""
import os
from pathlib import Path
import time

from tools.build_observation import build_environment
from tools.java_standard_socket_fixture import APPLICATION, COST_CASES, Peer, cost_value, managed_heap_observation
from tools.phase2_operator_process import require
from tools.qualify_java_angus_reader import captured_jars
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import fresh


def compare(project: Path, output: Path) -> dict:
    output = fresh(output)
    commands = Commands(output, fresh(output / 'commands'), build_environment(output),
                        deadline_seconds=450, command_seconds=60)
    jars, reference, classpath = captured_jars(project, output, commands, resolution_output=output / 'source-resolution.json')
    source = project / 'src/dev/latent/app/PublishedMailSocket.java'
    commands.run('reference-compile', 'javac', '--release', '25', '-proc:none', '-cp', classpath,
                 '-d', reference, source, source.with_name('SocketSchedulerCost.java'),
                 source.with_name('CapturedMailBuffer.java'), APPLICATION.with_name('AddressValues.java'))
    command = ('java', '-cp', str(reference) + os.pathsep + classpath, 'dev.latent.app.PublishedMailSocket')
    results = {}
    value = commands.run('reference-values', *command[:-1], 'dev.latent.app.AddressValues').decode().strip()
    require(value == 'numeric addresses and factory permission', 'java-mail-stock-address-values')
    results['values'] = {'value': value, 'events': []}
    expected_cases = {
        'events': ('connect/disconnect', []),
        'linked-types': ('linked mail and application types', []),
        'echo': ('echoed', ['connected', 'mail-request-0050ff0d', 'mail-echo-eof']),
        'lost': ('java.io.EOFException/missing reply', ['connected', 'mail-request-0150ff0d', 'mail-reply-lost']),
        'read-close': ('sibling closed pending read', ['connected', 'mail-read-held', 'mail-read-closed']),
        'write-deadline': ('Angus closed pending write', ['connected', 'mail-write-prefix', 'mail-write-closed']),
        'fresh': ('echoed', ['connected', 'mail-request-0050ff0d', 'mail-echo-eof']),
    }
    expected_cases.update({name: (cost_value(name), wire) for name, wire in COST_CASES.items()})
    with Peer(mail_deadlines=True) as peer:
        peer.duplex_release.set()
        for case, (expected, events) in expected_cases.items():
            start = len(peer.events)
            actual = commands.run('reference-' + case, *command, case, '127.0.0.1', str(peer.port)).decode().strip()
            if case == 'write-deadline':
                peer.drain_write.set()
            until = time.monotonic() + 3
            while len(peer.events) < start + len(events) and time.monotonic() < until:
                time.sleep(0.01)
            heap = managed_heap_observation(actual) if case == 'cost-gc-scheduled' else None
            witness = actual.partition('|')[0] if heap else actual
            require(witness == expected and peer.events[start:] == events and peer.failure is None,
                    'java-mail-stock-' + case)
            results[case] = {'value': actual, 'events': events}
            if heap:
                results[case]['managedHeap'] = heap
            if case == 'write-deadline':
                results[case]['peerPrefixBytes'] = peer.write_prefix_bytes
    return {'jars': jars, 'cases': results}
