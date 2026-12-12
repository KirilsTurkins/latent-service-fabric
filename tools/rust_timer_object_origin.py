"""Record original compiler objects for the optional Rust timer driver."""
from __future__ import annotations

from pathlib import Path
import re

from tools import rust_cargo_runtime_objects as cargo, rust_standard_thread_profile as threads
from tools import rust_standard_timer_profile as timer, rust_thread_host_catalogue as host
from tools import rust_thread_object_graph as graph
from tools.rust_capsule_project import decode_json, digest, read_file, write_json

TIMER_EXPORTS = tuple('__lsf_rust_timer_' + operation for operation in ('create', 'reset', 'poll', 'cancel'))
EXECUTOR_CALLERS = ('_10ThreadPool3new', '_10ThreadPool14spawn_admitted', '_4Pool12admit_future')
TIMER_CALLERS = ('_5Delay3new', '_5Delay5reset', '9lsf_timer6cancel', '6Future4poll')


def caller_roots(library: graph.Library, scope: str, suffixes: tuple[str, ...]):
    """Locate each original source symbol inside its attributed compiler archive."""
    matches = {suffix: [] for suffix in suffixes}
    for child, obj in graph.archive(library.content):
        nodes, _ = graph.object_nodes(obj, library.label + '/' + child)
        for node in nodes:
            name = node['name']
            if node['kind'] == 0 and node['defined'] and scope in name:
                for suffix in matches:
                    if name.endswith(suffix):
                        matches[suffix].append(name)
    graph.require(all(len(names) == 1 for names in matches.values()), 'rust-timer-original-caller-closure')
    return tuple((library.label, names[0]) for names in matches.values())


def registered_callbacks(manifest: dict, std_library: str) -> dict:
    """Locate both callback addresses at the registration site in the captured std archive."""
    nodes = manifest['nodes']
    library = std_library + '/'
    owner_id = None
    offsets = {}
    for role, suffix, results in (('progress', '8progress', [0x7f]), ('release', '7release', [])):
        targets = [row for row in nodes if row['kind'] == 0 and row['object'].startswith(library)
                   and row['originalSymbol'].endswith('lsf7runtime12timer_driver' + suffix)]
        graph.require(len(targets) == 1, 'rust-timer-original-driver-symbol')
        target = targets[0]
        graph.require(tuple(map(tuple, target['signature'])) == ((0x7f,), tuple(results)),
                      'rust-timer-original-driver-signature')
        uses = [(row, ref) for row in nodes for ref in row['references']
                if ref['referent'].get('node') == target['id']]
        graph.require(len(uses) == 1, 'rust-timer-original-driver-registration')
        owner, relocation = uses[0]
        graph.require(owner['kind'] == 0 and owner['object'].startswith(library)
                      and (owner['originalSymbol'].endswith('lsf7runtime12timer_driver6create')
                           or owner['originalSymbol'] == '__lsf_rust_timer_create')
                      and relocation['kind'] == 1
                      and (owner_id is None or owner_id == owner['id']),
                      'rust-timer-original-driver-registration')
        owner_id = owner['id']
        offsets[role] = relocation['offset']
    graph.require(len(set(offsets.values())) == 2, 'rust-timer-original-driver-registration')
    if owner['originalSymbol'] == '__lsf_rust_timer_create':
        # The optimized PAL inlines timer_platform::register into the exported
        # constructor. Both callback addresses feed the immediately following
        # call to the original executor_root::register in the same std archive.
        register = [row['id'] for row in nodes if row['kind'] == 0 and row['object'].startswith(library)
                    and row['originalSymbol'].endswith('lsf7runtime13executor_root8register')]
        graph.require(len(register) == 1, 'rust-timer-original-root-registration')
        refs = sorted(owner['references'], key=lambda row: row['offset'])
        index = next(i for i, ref in enumerate(refs) if ref['offset'] == offsets['progress'])
        graph.require(index + 2 < len(refs) and refs[index + 1]['offset'] == offsets['release']
                      and refs[index + 2]['kind'] == 0
                      and refs[index + 2]['referent'].get('node') == register[0],
                      'rust-timer-original-root-registration')
    return offsets


def record(output: Path, module: Path, prepared, capture, raw: bytes, work: Path, target: Path) -> None:
    core = read_file(module, graph.MAX_CORE_BYTES)
    receipt = {'formatVersion': 1, 'sourceCapture': digest(capture.lock_bytes),
               'preparedStandardLibrary': prepared.value['identity'], 'originalCore': digest(core),
               'compilerArtifacts': [], 'runtimeQualified': False, 'authority': 'none'}
    try:
        prepared.check()
        libraries = [graph.Library(name, read_file(prepared.directory / name, graph.MAX_LIBRARY_BYTES),
                                   row['digest']) for name, row in prepared.libraries.items()]
        private = []
        for name, emission, scope, suffixes in (
                (threads.EXECUTOR, cargo.emitted_executor, '16futures_executor', EXECUTOR_CALLERS),
                (timer.PACKAGE, cargo.emitted_timer, '13futures_timer9lsf_timer', TIMER_CALLERS)):
            rows = [row for row in capture.lock['artifacts'] if row.get('metadata', {}).get('package') == name
                    and row['format'] == 'directory']
            graph.require(len(rows) == 1, 'rust-timer-source-capture-cardinality')
            package = rows[0]
            filename, artifact = emission(raw, work, target, package)
            content = read_file(filename, graph.MAX_LIBRARY_BYTES)
            library = graph.Library('captured-' + name + '.rlib', content, digest(content))
            libraries.append(library)
            receipt['compilerArtifacts'].append({'package': name, 'capture': package['id'],
                'capturedTree': package['treeDigest'], 'archive': library.expected_digest, 'bytes': len(content),
                'packageId': digest(artifact['package_id'].encode()), 'features': sorted(artifact['features'])})
            private.extend(caller_roots(library, scope, suffixes))
        roots = (*host.ROOT_EXPORTS, *TIMER_EXPORTS)
        observed = graph.observe_objects(core, tuple(libraries), roots, tuple(private))
        incoming = observed['incomingPrivateReferences']
        receipt.update(matchedFunctions=observed['matchedFunctionDefinitions'],
                       matchedData=observed['matchedDataDefinitions'], incomingPrivateUses=len(incoming),
                       incomingMatched=sum(row['callerBodyMatched'] for row in incoming))
        image, manifest = host.catalogue(core, tuple(libraries), observed, roots, tuple(private),
                                    {'prepared': prepared.value['identity'], 'capture': receipt['sourceCapture']})
        (output / 'reconstructed-body.bin').write_bytes(image)
        write_json(output / 'reconstructed-graph.json', manifest)
        write_json(output / 'prepared.json', {key:prepared.value[key] for key in ('identity','recipeDigest','rust','rustCommit','compilerDistributionDigest','archiveDigest')})
        receipt.update(status='original-objects-matched', roots=len(manifest['roots']), nodes=len(manifest['nodes']),
                       relocatedReferences=sum(len(row['references']) for row in manifest['nodes']),
                       originalBodyBytes=manifest['originalBodyImageBytes'],
                       originalBodyImage=manifest['originalBodyImageDigest'])
        std_libraries = [name for name, row in prepared.libraries.items() if row['crate'] == 'std']
        graph.require(len(std_libraries) == 1, 'rust-timer-original-standard-library')
        receipt['callbackRegistrationOffsets'] = registered_callbacks(manifest, std_libraries[0])
        graph.require(not observed['tableMutations'] and receipt['incomingMatched'] == len(incoming),
                      'rust-timer-original-incoming-or-table-use')
    except (OSError, ValueError) as error:
        # A partial compiler observation cannot change the independent native admission decision.
        reason = str(error)
        if isinstance(error, OSError) or not re.fullmatch(r'[a-z][a-z0-9-]{0,95}', reason):
            reason = 'rust-timer-original-object-unavailable'
        receipt.update(status='original-objects-incomplete', reason=reason)
    write_json(output / 'rust-timer-object-origin.json', receipt)


def inspect_native(commands, contracts: Path, module: Path, output: Path) -> None:
    """Save the host's independent source result when this compiler provides it."""
    stage = 'rust-timer-native-original'
    name = 'rust-timer-native-source.json'
    candidate = commands.root.parent / name
    try:
        commands.run(stage, contracts, '--rust-thread-inspect-timer-original-v1',
                     module, candidate, max_output_bytes=8192)
    except ValueError:
        # Older contract tools and other host catalogues retain their own refusal.
        # The existing component derivation still makes the execution decision.
        if (not commands.records or commands.records[-1].get('stage') != stage
                or commands.records[-1].get('exitCode') not in (1, 3)):
            raise
        return
    receipt = decode_json(read_file(candidate, 4096))
    graph.require(isinstance(receipt, dict) and receipt.get('schemaVersion') == 'latent.rust.timer-original-source.v1'
                  and receipt.get('originalCore') == digest(read_file(module, graph.MAX_CORE_BYTES))
                  and receipt.get('runtimeQualified') is False, 'rust-timer-native-original-receipt')
    write_json(output / name, receipt)
