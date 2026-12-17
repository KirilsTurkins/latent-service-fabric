#!/usr/bin/env python3
"""Run exact native timer source controls; never qualify a component or engine.

This trusted Linux authoring recipe imports the actual PAL source into explicit
native host-port fixtures. It does not rebuild std, authenticate private calls,
observe canonical scheduling, or measure aggregate resource bytes. The two build
modes are independent executions, not a way to count a test twice as coverage.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import time

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import rust_standard_timer_profile as profile
from tools.build_observation import build_environment, file_identity
from tools.build_process import run_bounded_result
from tools.build_snapshot import canonical, digest
from tools.dev_workflow.common import DevError, decode, require

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'tools/rust_timer_source_cases.json'
VERSION = 'rustc 1.97.1 (8bab26f4f 2026-07-14)'
SCHEMA = 'latent.rust.timer-native-controls.v1'
MODES = {'debug': '0', 'optimized': '2'}
MAX_LOG = 1024 * 1024
MAX_SOURCE = 1024 * 1024
MAX_BINARY = 32 * 1024 * 1024
MAX_SECONDS = 240
QUALIFICATION = {
    'canonicalThreadRuntimeQualified': False,
    'privateTimerGraphAuthenticated': False,
    'selectedSysrootExecuted': False,
    'signedComponentQualified': False,
    'aggregateByteAccountingMeasured': False,
}
RECIPE = ('tools/rust_timer_source_controls.py', MANIFEST,
          'tools/build_process.py', 'tools/build_process_linux.py',
          'tools/build_process_signals.py', 'tools/build_observation.py',
          'tools/build_snapshot.py', 'tools/dev_workflow/common.py')


def relative_path(value):
    require(type(value) is str and 0 < len(value) <= 1024
            and re.fullmatch(r'[A-Za-z0-9_./-]+', value) is not None
            and all(part not in {'', '.', '..'} for part in value.split('/')),
            'timer-controls-relative-path')
    return value


def regular(root, name, maximum):
    """Reject linked ancestors as well as a linked final source or log."""
    relative_path(name)
    root = Path(root).absolute()
    require(root.is_dir() and root.resolve() == root and not root.is_symlink(), 'timer-controls-root')
    path = root
    for part in name.split('/'):
        path = path / part
        require(not path.is_symlink(), 'timer-controls-linked-material')
    require(path.is_file() and 0 <= path.stat().st_size <= maximum,
            'timer-controls-material-bound')
    before = path.stat()
    with path.open('rb') as stream:
        raw = stream.read(maximum + 1)
    after = path.stat()
    require(len(raw) <= maximum, 'timer-controls-material-bound')
    require(len(raw) == before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns
            and before.st_ino == after.st_ino, 'timer-controls-material-changed')
    return raw


def manifest(root=ROOT):
    value = decode(regular(root, MANIFEST, MAX_SOURCE), MAX_SOURCE)
    require(type(value) is dict and set(value) == {'schemaVersion', 'suites'}
            and type(value['schemaVersion']) is int and value['schemaVersion'] == 1,
            'timer-controls-manifest-shape')
    suites = value['suites']
    require(type(suites) is dict and set(suites) == {
        'timer_registry_native', 'timer_driver_native', 'timer_waker_native',
        'timer_bridge_native', 'futures_timer_api_native'}, 'timer-controls-suite-set')
    for name, row in suites.items():
        require(type(row) is dict and set(row) == {'source', 'sources', 'cases'},
                'timer-controls-suite-shape')
        require(row['source'] == f'sdk/rust-standard-runtime/tests/{name}.rs',
                'timer-controls-suite-source')
        for field in ('sources', 'cases'):
            entries = row[field]
            require(type(entries) is list and 0 < len(entries) <= 256
                    and all(type(item) is str for item in entries)
                    and entries == sorted(set(entries)), 'timer-controls-unique-inventory')
        require(row['source'] in row['sources'], 'timer-controls-missing-fixture')
        for path in row['sources']:
            relative_path(path)
            require(path.startswith('sdk/rust-standard-runtime/'), 'timer-controls-source-domain')
        require(all(re.fullmatch('[a-z][a-z0-9_]*', case) for case in row['cases']),
                'timer-controls-case-name')
    return suites


def check_listing(raw, cases):
    require(type(raw) is bytes and len(raw) <= MAX_LOG, 'timer-controls-list-bound')
    expected = ('\n'.join(case + ': test' for case in sorted(cases))
                + f'\n\n{len(cases)} tests, 0 benchmarks\n').encode()
    require(raw == expected, 'timer-controls-exact-list')


def check_execution(raw, cases):
    require(type(raw) is bytes and len(raw) <= MAX_LOG, 'timer-controls-run-bound')
    try:
        lines = raw.decode('utf-8', errors='strict').splitlines()
    except UnicodeError as error:
        raise DevError('timer-controls-run-encoding') from error
    count = len(cases)
    require(len(lines) == count + 5 and lines[0] == ''
            and lines[1] == f'running {count} tests' and lines[-3] == '' and lines[-1] == ''
            and lines[2:2 + count] == [f'test {case} ... ok' for case in sorted(cases)],
            'timer-controls-exact-execution')
    summary = (rf'test result: ok\. {count} passed; 0 failed; 0 ignored; 0 measured; '
               rf'0 filtered out; finished in [0-9]+\.[0-9]+s')
    require(re.fullmatch(summary, lines[-2]) is not None, 'timer-controls-exact-summary')


def dep_words(raw):
    # rustc's Make dep-info escapes path spaces, tabs, backslashes and '#'.
    # Dollar escaping is not needed for this recipe's closed source names.
    words, current, escaped = [], bytearray(), False
    for char in raw:
        if escaped:
            require(char in b' \\#\t', 'timer-controls-dep-escape')
            current.append(char)
            escaped = False
        elif char == 92:
            escaped = True
        elif char in b' \t':
            if current:
                words.append(bytes(current))
                current.clear()
        else:
            require(char >= 32 and char != 127, 'timer-controls-dep-character')
            current.append(char)
    require(not escaped, 'timer-controls-dep-trailing-escape')
    if current:
        words.append(bytes(current))
    return words


def check_dependencies(raw, expected, root=ROOT):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_LOG, 'timer-controls-dep-bound')
    lines = [line for line in raw.splitlines() if line]
    require(len(lines) >= 2, 'timer-controls-dep-records')
    rows = []
    for line in lines:
        target, separator, dependencies = line.partition(b': ')
        if not separator:
            require(line.endswith(b':'), 'timer-controls-dep-record')
            target, dependencies = line[:-1], b''
        require(len(dep_words(target)) == 1, 'timer-controls-dep-target')
        if dependencies:
            decoded = []
            for name in dep_words(dependencies):
                try:
                    source = (root / name.decode('utf-8', errors='strict')).resolve(strict=True)
                except (UnicodeError, OSError) as error:
                    raise DevError('timer-controls-dep-source') from error
                require(source.is_relative_to(root.resolve()), 'timer-controls-dep-escape-root')
                decoded.append(source.relative_to(root.resolve()).as_posix())
            require(len(decoded) == len(set(decoded)) and sorted(decoded) == expected,
                    'timer-controls-source-closure')
            rows.append(decoded)
    require(len(rows) == 2, 'timer-controls-dep-target-count')


def source_inventory(root, suites):
    names = set(RECIPE) | set(profile.RECIPE)
    names.update(path for row in suites.values() for path in row['sources'])
    return [{'path': name, 'digest': digest(raw), 'size': len(raw)}
            for name in sorted(names)
            for raw in [regular(root, name, MAX_SOURCE)]]


def retain(output, name, raw):
    path = output / relative_path(name)
    require(not path.exists() and not path.is_symlink(), 'timer-controls-output-collision')
    with path.open('xb') as stream:
        stream.write(raw)
    return {'path': name, 'digest': digest(raw), 'size': len(raw)}


def observe(output, name, maximum):
    raw = regular(output, name, maximum)
    return {'path': name, 'digest': digest(raw), 'size': len(raw)}


def run(rustc, output, root=ROOT):
    require(sys.platform == 'linux', 'timer-controls-linux-only')
    import resource
    rustc, root, output = Path(rustc).absolute(), Path(root).absolute(), Path(output).absolute()
    require(rustc.is_file() and not rustc.is_symlink(), 'timer-controls-compiler-path')
    require(not output.exists() and not output.is_symlink(), 'timer-controls-fresh-output')
    require(output.parent.is_dir() and output.parent.resolve() == output.parent,
            'timer-controls-output-parent')
    output.mkdir()
    environment = build_environment(output)
    environment['RUST_BACKTRACE'] = '0'
    suites = manifest(root)
    before = source_inventory(root, suites)
    compiler = file_identity(rustc, 'rustc')
    started = time.monotonic()
    soft, hard = resource.getrlimit(resource.RLIMIT_CORE)
    # Negative C ABI controls intentionally abort children. Do not retain native
    # core dumps or let them consume a runner's unbounded disk quota.
    resource.setrlimit(resource.RLIMIT_CORE, (0, hard))
    def command(argv):
        remaining = MAX_SECONDS - (time.monotonic() - started)
        require(remaining > 5, 'timer-controls-total-deadline')
        result = run_bounded_result(argv, cwd=root, env=environment,
                                    timeout_seconds=min(60, remaining - 5), max_output_bytes=MAX_LOG)
        require(result.returncode == 0, 'timer-controls-command-failed')
        return result
    try:
        version = command([str(rustc), '--version'])
        require(version.stdout == (VERSION + '\n').encode() and not version.stderr,
                'timer-controls-compiler-version')
        artifacts = [retain(output, 'compiler-version.txt', version.stdout)]
        results = []
        for mode, optimization in MODES.items():
            for name, suite in suites.items():
                binary = f'{name}-{mode}'
                dependencies = binary + '.d'
                compiled = command([str(rustc), '--edition=2024', '--test', '-Dwarnings',
                    '-C', 'opt-level=' + optimization, '-C', 'debug-assertions=yes',
                    '--emit=link=' + str(output / binary) + ',dep-info=' + str(output / dependencies),
                    suite['source']])
                require(not compiled.stdout and not compiled.stderr, 'timer-controls-compiler-diagnostics')
                check_dependencies(regular(output, dependencies, MAX_LOG), suite['sources'], root)
                listing = command([str(output / binary), '--list'])
                require(not listing.stderr, 'timer-controls-list-stderr')
                check_listing(listing.stdout, suite['cases'])
                executed = command([str(output / binary), '--test-threads=1'])
                require(not executed.stderr, 'timer-controls-run-stderr')
                check_execution(executed.stdout, suite['cases'])
                artifacts.extend([observe(output, binary, MAX_BINARY), observe(output, dependencies, MAX_LOG),
                    retain(output, binary + '.list.txt', listing.stdout),
                    retain(output, binary + '.run.txt', executed.stdout)])
                results.append({'suite': name, 'mode': mode, 'passed': len(suite['cases'])})
        require(source_inventory(root, suites) == before, 'timer-controls-source-changed')
        require(file_identity(rustc, 'rustc') == compiler, 'timer-controls-compiler-changed')
        receipt = {'schema': SCHEMA, 'qualification': QUALIFICATION,
                   'compiler': compiler, 'compilerVersion': VERSION, 'sources': before,
                   'sourceDigest': digest(canonical(before)), 'suites': results,
                   'distinctCases': sum(len(row['cases']) for row in suites.values()),
                   'artifacts': sorted(artifacts, key=lambda row: row['path'])}
        retain(output, 'receipt.json', canonical(receipt) + b'\n')
        verify(output, root)
        return receipt
    finally:
        resource.setrlimit(resource.RLIMIT_CORE, (soft, hard))


def verify(output, root=ROOT):
    """Recheck retained bytes and case identities, not a caller's pass boolean.

    This is consistency checking of a trusted local run, not a signature or
    protection against an attacker able to replace every artifact and receipt.
    """
    output, root = Path(output).absolute(), Path(root).absolute()
    receipt = decode(regular(output, 'receipt.json', MAX_LOG), MAX_LOG)
    require(type(receipt) is dict and set(receipt) == {
        'schema', 'qualification', 'compiler', 'compilerVersion', 'sources',
        'sourceDigest', 'suites', 'distinctCases', 'artifacts'}, 'timer-controls-receipt-shape')
    require(receipt['schema'] == SCHEMA and receipt['compilerVersion'] == VERSION,
            'timer-controls-receipt-profile')
    qualification = receipt['qualification']
    require(type(qualification) is dict and set(qualification) == set(QUALIFICATION)
            and all(value is False for value in qualification.values()), 'timer-controls-unqualified')
    suites = manifest(root)
    sources = source_inventory(root, suites)
    require(receipt['sources'] == sources and receipt['sourceDigest'] == digest(canonical(sources)),
            'timer-controls-receipt-source-drift')
    results = [{'suite': name, 'mode': mode, 'passed': len(suite['cases'])}
               for mode in MODES for name, suite in suites.items()]
    require(type(receipt['suites']) is list
            and all(type(row) is dict and type(row.get('passed')) is int for row in receipt['suites'])
            and receipt['suites'] == results and type(receipt['distinctCases']) is int
            and receipt['distinctCases'] == sum(len(row['cases']) for row in suites.values()),
            'timer-controls-receipt-case-drift')
    expected = {'compiler-version.txt'}
    for mode in MODES:
        for name, suite in suites.items():
            binary = f'{name}-{mode}'
            expected.update({binary, binary + '.d', binary + '.list.txt', binary + '.run.txt'})
            check_dependencies(regular(output, binary + '.d', MAX_LOG), suite['sources'], root)
            check_listing(regular(output, binary + '.list.txt', MAX_LOG), suite['cases'])
            check_execution(regular(output, binary + '.run.txt', MAX_LOG), suite['cases'])
    require(regular(output, 'compiler-version.txt', MAX_LOG) == (VERSION + '\n').encode(),
            'timer-controls-version-artifact')
    artifacts = receipt['artifacts']
    require(type(artifacts) is list and len(artifacts) == len(expected)
            and all(type(row) is dict and set(row) == {'path', 'digest', 'size'} for row in artifacts)
            and [row['path'] for row in artifacts] == sorted(expected), 'timer-controls-artifact-set')
    for row in artifacts:
        require(type(row['size']) is int and row == observe(output, row['path'], MAX_BINARY),
                'timer-controls-artifact-drift')
    require({path.name for path in output.iterdir()} == expected | {'receipt.json'},
            'timer-controls-unrecorded-output')
    compiler = receipt['compiler']
    require(type(compiler) is dict and set(compiler) == {'name', 'digest', 'size'}
            and compiler['name'] == 'rustc' and type(compiler['size']) is int and compiler['size'] > 0
            and type(compiler['digest']) is str
            and re.fullmatch('sha256:[0-9a-f]{64}', compiler['digest']) is not None,
            'timer-controls-compiler-identity')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    execute = commands.add_parser('run')
    execute.add_argument('--rustc', required=True)
    execute.add_argument('--output', type=Path, required=True)
    check = commands.add_parser('verify')
    check.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'run':
            compiler = shutil.which(args.rustc)
            require(compiler is not None, 'timer-controls-compiler-unavailable')
            result = run(Path(compiler).resolve(), args.output)
        else:
            result = verify(args.output)
        print(json.dumps({'schema': SCHEMA, 'distinctCases': result['distinctCases'],
                          'modes': list(MODES), 'qualification': QUALIFICATION}, sort_keys=True))
        return 0
    except (DevError, OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
