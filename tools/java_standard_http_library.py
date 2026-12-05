"""One pinned default-client fixture, never a compiler eligibility catalogue."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

from tools.build_snapshot import digest
from tools.java_capsule_build import build
from tools.java_capsule_project import create
from tools.java_guest.compiler import read_only_dependency_cache, tool_inventory
from tools.java_guest.compiler_acquisition import AcquisitionCompiler, compiler_metadata_retry_delay, missing_compiler_metadata
from tools.java_dependency_authoring import edit
from tools.java_public_maven_fixture import CENTRAL_MIRROR, select_public_fixture_repository
from tools.java_standard_http_node import run as provider_controls
from tools.java_standard_http_project import project as standard_project
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT, fresh, read_file, read_json, snapshot, write_json

COORDINATE = 'com.github.kevinsawicki:http-request:6.0'
ORIGINAL_JAR = 'sha256:673dd02ade4196ab511e812a6857dacaeb5716dea83aa217dba654824b5d5476'
# The mirror declaration is part of the reviewed Gradle 9.9.3 / JDK 25.0.5.1 lock.
CANDIDATE = 'sha256:6c6677c4c30d7ed2a6778ae821982d377f438b1618d0ce5ea699b2588fedbe01'
SOURCE = 'examples/java-http-request/Capsule.java'


def compiler_cache(commands, wasi_sdk: Path, output: Path, selected: Path | None) -> Path:
    """A captured application never turns compiler registry resolution back on."""
    remaining = min(900, commands.deadline-time.monotonic())
    if remaining <= 0:
        raise ValueError('standard-java-original-deadline-expired')
    if selected is None:
        fixture = create(output/'compiler-source', 'greeting')
        # Source capture and constructor setup must not restart the owner's clock.
        compiler = AcquisitionCompiler(output/'compiler-acquisition', wasi_sdk, timeout=remaining,
                                       _deadline=commands.deadline)
        compiler.compile(fixture/'src', fixture/'wit', 'examples:greeting/service@1.0.0', output/'compiler-build')
        compiler.check_unchanged()
        selected = compiler.directory/'gradle-home/caches/modules-2'
        mode = 'maintained-source-compiler-acquisition'
    else:
        mode = 'explicit-read-only-cache'
    selected = read_only_dependency_cache(selected)
    write_json(output/'compiler-cache-selection.json', {'formatVersion': 1, 'mode': mode,
        'inventoryDigest': digest(tool_inventory({'gradle-cache': selected})),
        'applicationRegistryResolution': False})
    return selected


def project(directory: Path) -> Path:
    app = standard_project(directory)
    source = read_file(ROOT/SOURCE)
    (app/'src/dev/latent/app/Capsule.java').write_bytes(source)
    lock = read_json(app/'sdk-lock.json')
    lock['template'].update(name='java-default-http-request', sourceDigest=digest(source))
    (app/'sdk-lock.json').write_text(json.dumps(lock, indent=2)+'\n', encoding='utf-8')
    select_public_fixture_repository(app)
    edit(app, 'add', coordinate=COORDINATE)
    return app


def resolve_candidate(commands, app: Path, candidate: Path, *, coordinate=COORDINATE,
                      stage_name='default-client-native-resolve') -> Path:
    """Retry only this public fixture's pre-compilation 429 acquisition failure.

    The ordinary resolver still runs once per invocation and never retries user
    projects. Each qualification attempt owns a fresh candidate/receipt and uses
    the same Commands deadline, log retention and unchanged application inputs.
    No review, compiler, provider call or guest execution is inside this loop.
    """
    original = snapshot(app)
    declaration = json.loads(original['java-dependencies.json'])
    group, name, version = coordinate.split(':')
    retryable_fixture = (
        declaration['repositories'] in ([{'id': 'central', 'url': 'https://repo.maven.apache.org/maven2'}],
                                        [{'id': 'central-mirror', 'url': CENTRAL_MIRROR}])
        and declaration['dependencies'] == [dict(group=group, name=name, version=version,
                                                scope='runtime', exclusions=[])]
        and declaration['localJars'] == [])
    throttled = {'formatVersion': 1, 'stage': 'java-resolve', 'status': 'failed',
                 'reason': 'java-public-maven-reported-rate-limit',
                 'compilerExecution': False, 'automaticReplay': False}
    for attempt in range(3):
        selected = candidate if attempt == 0 else candidate.with_name(
            f'{candidate.stem}-attempt-{attempt + 1}{candidate.suffix}')
        failed = selected.with_name(selected.name + '.failed.json')
        receipt = selected.with_name(selected.name + '.receipt.json')
        if any(os.path.lexists(path) for path in (selected, failed, receipt)):
            raise ValueError('standard-java-resolution-attempt-already-exists')
        stage = stage_name + (f'-attempt-{attempt + 1}' if attempt else '')
        ordinal = len(commands.records)
        try:
            commands.run(stage, sys.executable, ROOT/'tools/java_capsule.py',
                         'resolve', app, '--candidate', selected, '--gradle', 'gradle')
            return selected
        except ValueError as error:
            if (not retryable_fixture or attempt == 2
                    or str(error) != f'{stage} failed; inspect the retained bounded compiler diagnostics'
                    or len(commands.records) != ordinal + 1
                    or commands.records[-1]['stage'] != stage
                    or type(commands.records[-1]['exitCode']) is not int
                    or commands.records[-1]['exitCode'] != 1
                    or os.path.lexists(selected) or os.path.lexists(receipt)):
                raise
            try:
                observed = read_json(failed, 4096)
            except (OSError, ValueError):
                raise error from None
            if (observed != throttled or type(observed['formatVersion']) is not int
                    or observed['compilerExecution'] is not False
                    or observed['automaticReplay'] is not False):
                raise
            if snapshot(app) != original:
                raise ValueError('standard-java-resolution-inputs-changed') from error
            delay = 30 * (attempt + 1)
            if time.monotonic() + delay >= commands.deadline:
                raise
            time.sleep(delay)
            # Sleep and validation never renew the original owner's deadline.
            if time.monotonic() >= commands.deadline:
                raise
            if snapshot(app) != original:
                raise ValueError('standard-java-resolution-inputs-changed') from error
    raise AssertionError('bounded resolution attempts exhausted without an outcome')


def qualify(commands, binaries: dict, wasi_sdk: Path, output: Path, *, read_only_cache: Path | None = None) -> dict:
    """Reuse the original native tuple, provider matrix and overall deadline."""
    output = fresh(output)
    before = {name: file_identity(ROOT/name) for name in (SOURCE, 'tools/java_standard_http_library.py')}
    app = project(output/'application')
    candidate = resolve_candidate(commands, app, output/'candidate.json')
    if digest(read_file(candidate)) != CANDIDATE:
        raise ValueError('standard-java-test-client-closure-changed-review-required')
    commands.run('default-client-review', sys.executable, ROOT/'tools/java_capsule.py',
                 'review-lock', app, '--candidate', candidate, '--expect', CANDIDATE)
    selected_cache = compiler_cache(commands, wasi_sdk, output, read_only_cache)
    remaining = min(900, commands.deadline-time.monotonic())
    if remaining <= 0:
        raise ValueError('standard-java-original-deadline-expired')
    artifact = build(app, output/'build', binaries['examples/capsule_contracts'], binaries['examples/package'],
        'https://github.com/KirilsTurkins/latent-service-fabric', wasi_sdk,
        timeout=remaining, read_only_cache=selected_cache)
    classpath = read_json(artifact/'java-classpath.json')
    matches = [row for row in classpath['artifacts'] if row['id'] == COORDINATE]
    if len(matches) != 1 or matches[0]['originalDigest'] != ORIGINAL_JAR:
        raise ValueError('standard-java-test-client-original-jar-changed')
    controls = provider_controls(artifact, {'latent': binaries['latent'], 'latentd': binaries['latentd'],
        'capsule_authoring': binaries['examples/capsule_authoring']}, output/'provider', deadline=commands.deadline)
    if before != {name: file_identity(ROOT/name) for name in before}:
        raise ValueError('standard-java-test-client-source-changed')
    result = {'schemaVersion': 'latent.java.default-client.qualification.v1', 'status': 'passed',
        'scope': 'one-unchanged-published-default-client-finite-signed-provider-subset',
        'library': {'coordinate': COORDINATE, 'originalJarDigest': ORIGINAL_JAR,
                    'capturedClosureDigest': CANDIDATE, 'classpath': matches[0]},
        'sources': before, 'component': file_identity(artifact/'component.wasm'),
        'sourceInputs': file_identity(artifact/'source-inputs.json'),
        'recipeInputs': file_identity(artifact/'recipe-inputs.json'),
        'runtimeProfile': file_identity(artifact/'http-client-profile.json'),
        'compilerCacheSelection': read_json(output/'compiler-cache-selection.json'),
        'providerReceipt': file_identity(output/'provider/qualification.json'),
        'cases': controls['cases'], 'peer': controls['peer'],
        'shutdown': controls['shutdown'], 'nativeProducts': controls['binaries'],
        'limitations': ['One published client; no two-client or private-client acceptance.',
            'Plain HTTP synchronous factory/body/early-close subset; full async/cancel/HTTPS matrix pending.',
            'Native RSS is sampled; no allocator/native/kernel upper-bound claim.']}
    write_json(output/'qualification.json', result)
    return result
