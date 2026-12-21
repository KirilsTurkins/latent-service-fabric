"""Time same-channel recovery under backpressure on an isolated two-tenant fixture."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile

from . import campaign, machine, product
from .plan import file_id
from .run import TOKEN, server
from .tenants import identity


def summary(data):
    interruptions = data['interrupted']
    if (len(data['served']) != 64 or len(data['abandoned']) != 64 or len(data['fresh']) != 16
            or len(interruptions) != 16 or len(data['ordinary']['echoNs']) != 128
            or data['ordinary']['readerBatchNs'] or len(data['observed']['echoNs']) != 128
            or len(data['observed']['readerBatchNs']) != 128):
        raise ValueError('incomplete transport observations')
    live = [r for r in interruptions if r['activeBeforeDrop'] and r['futureDropped']]
    cancelled = [r for r in live if r['terminal'] == 'cancelled']
    if not cancelled:
        raise ValueError('no in-flight cancellation observed')

    def millis(values):
        return {'median': statistics.median(values) / 1e6, 'max': max(values) / 1e6}

    return {'inFlight': len(live), 'cancelled': len(cancelled),
            'ordinaryMs': millis(data['ordinary']['echoNs']),
            'observedMs': millis(data['observed']['echoNs']),
            'readerBatchMs': millis(data['observed']['readerBatchNs']),
            'freshMs': millis([r['totalNs'] for r in data['fresh']]),
            'heldQuietMs': millis(data['served'] + data['abandoned']),
            'nextResponseMs': millis([r['recoveryNs'] for r in cancelled]),
            'terminalObservedMs': millis([r['terminalObservedNs'] for r in cancelled])}


def trial(binary, client, capsules, folder, engine, enforce):
    cpus, client_cpus = machine.split(machine.environment(folder))
    options = product.configuration({'engine': engine})
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        with server(binary, capsules, Path(temp), cpus=cpus, peers=1, options=options,
                    enforce=enforce) as host, machine.affinity(client_cpus):
            message = {'address': host.address.removeprefix('http://'),
                       'primary': TOKEN, 'alternate': identity(1)[1]}
            before = machine.sample(host.owner, host.group)
            probe = subprocess.run([client], input=json.dumps(message).encode(), timeout=70,
                                   stdout=subprocess.PIPE, check=True)
            if len(probe.stdout) > 65_536:
                raise ValueError('oversized transport response')
            data = json.loads(probe.stdout)
            after = machine.sample(host.owner, host.group)
            result = {'summary': summary(data), 'calls': data, 'server': machine.delta(before, after),
                      'retired': campaign.verify_quiet(host)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('reference', 'candidate', 'client', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--engine', choices=('default', 'latency'), default='default')
    parser.add_argument('--enforce', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    grouped = {'driver': file_id(args.client), 'trials': [], 'engine': args.engine}
    for pair in range(2):
        for side in ('reference', 'candidate')[::1 if pair == 0 else -1]:
            source = getattr(args, side)
            row = trial(source, args.client, args.reference / 'target/capsules', args.output.parent,
                        'default' if side == 'reference' else args.engine, args.enforce)
            grouped['trials'].append({'pair': pair, 'side': side, 'node': file_id(source / 'target/release/latentd'), **row})
            print(side, row['summary'], flush=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(grouped, stream, sort_keys=True)


if __name__ == '__main__':
    main()
