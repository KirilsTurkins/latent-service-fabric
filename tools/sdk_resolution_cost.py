"""Measure resolution separately from compilation and bind the selected files to the completed build."""
import argparse
import json
from pathlib import Path
import sys
import time

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.application_dependencies import MAX_LOCK
from tools.rust_capsule_project import decode_json, digest, read_file
from tools.dev_workflow.common import integer, require, sha


def timed_resolve(resolve, *args, **kwargs):
    started = time.monotonic_ns()
    result = resolve(*args, **kwargs)
    return result, time.monotonic_ns() - started


def selected_files(artifacts):
    require(isinstance(artifacts, list) and artifacts, 'missing captured dependency artifacts')
    unique = {}
    count = 0
    size = 0
    for artifact in artifacts:
        for item in artifact['files']:
            identity = sha(item['digest'])
            length = integer(item['size'], 0, 2**64 - 1)
            require(unique.setdefault(identity, length) == length, 'different sizes for one captured file')
            count += 1
            size += length
    return {'artifacts': len(artifacts), 'fileEntries': count, 'selectedFileBytes': size,
            'uniqueFiles': len(unique), 'uniqueFileBytes': sum(unique.values())}


def candidate_cost(path, elapsed_nanos):
    raw = read_file(path, MAX_LOCK)
    graph = decode_json(raw)
    return {'language': graph['language'], 'lockDigest': digest(raw), 'lockBytes': len(raw),
            'elapsedNanos': integer(elapsed_nanos, 0, 2**64 - 1), **selected_files(graph['artifacts'])}


def installed_cost(artifact, cost):
    raw = read_file(artifact / 'application-dependencies.json', MAX_LOCK)
    selected = decode_json(raw)
    complete = decode_json(read_file(artifact / 'BUILD-COMPLETE.json', MAX_LOCK))
    require(selected['language'] == cost['language'] and selected['lockDigest'] == cost['lockDigest']
            and all(cost[key] == value for key, value in selected_files(selected['artifacts']).items())
            and complete['packageAssembled'] is True, 'resolution differs from the assembled dependency inputs')
    return {**cost, 'componentDigest': sha(complete['componentDigest']),
            'inputIdentity': sha(selected['inputIdentity']), 'captureReceiptDigest': digest(raw)}


def main():
    parser = argparse.ArgumentParser(description='Time the ordinary TypeScript dependency resolution command.')
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from tools import typescript_capsule
    if args.output.exists() or args.output.is_symlink():
        parser.error('the measurement output already exists')
    status, elapsed = timed_resolve(typescript_capsule.main, ['resolve', str(args.project), '--candidate', str(args.candidate)])
    if status:
        raise SystemExit(status)
    cost = candidate_cost(args.candidate, elapsed)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(cost, output, indent=2)
        output.write('\n')


if __name__ == '__main__':
    main()
