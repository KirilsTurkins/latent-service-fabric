"""Run one comparable Order Draft journey per installed Linux toolkit."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from tools.dev_workflow import paths, state
from tools.dev_workflow.common import decode, digest, require

# The spawned editors must see the same modules as their parent. Import
# "tools" from the selected helper and "performance" from the observer zip.
# Neither module search path includes the application or a source checkout.
LAUNCH = r"""
import json, os, sys
from pathlib import Path
os.umask(0o077)
helper, probe, store, language, mode = sys.argv[1:]
sys.path[:0] = [helper, probe + '/tools']
from performance.draft import measure
result = measure(Path(store), Path(probe).with_name('transaction-nats.tar.gz').read_bytes(),
                 language, disconnected=True, backlog=True, foreground=mode == 'foreground')
print(json.dumps(result, sort_keys=True))
"""


def installed(store, source, language):
    name = state.load(store, f'current-{language}-transaction.json')['selection']
    require(re.fullmatch(r'kit-[0-9a-f]{64}\.json', name), 'invalid transaction selector')
    kit = state.load(store, name)
    folder = Path(kit['directory'])
    require(kit['source'] == source and kit['language'] == language and kit['backend'] == 'linux'
            and kit['profile'] == 'transaction' and folder.parent.parent == store
            and re.fullmatch(r'distribution-[0-9a-f]{64}', folder.parent.name) and folder.name == 'inputs',
            'wrong installed transaction kit')
    raw = paths.read(folder / 'frontend', 'helper.pyz', 16 * 1024 * 1024)
    require(digest(raw) == kit['helper'], 'transaction helper changed')
    return kit, raw


def trial(probe, app, language, *, mode='standard'):
    require(os.geteuid() and app.backend == 'linux', 'expected unprivileged Linux guest comparison')
    kit, raw = installed(app.store, app.source, language)
    env = {k: v for k, v in app.env.items() if not k.startswith('GH_') and k != 'LSF_TIMINGS'}
    with tempfile.TemporaryDirectory() as work:
        helper = Path(work) / 'helper.pyz'
        paths.write_new(helper, raw)
        result = subprocess.run([sys.executable, '-I', '-B', '-c', LAUNCH, helper, probe, app.store,
                                 language, mode],
                                cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                timeout=app.timeout, check=True)
    data = decode(result.stdout)
    require(data['kit'] == kit['bundle'] and data['source'] == app.source and data['language'] == language
            and data['runtime'] == kit['origin']['runtime'], 'different toolkit ran the draft')
    return {**data, 'helper': kit['helper']}


def run(support, clients, folders, language):
    results = {}
    for side, app in clients.items():
        app.call(folders[side], 'new', 'cost-draft', '--lang', language, '--template', 'order-draft',
                 approve=('download',))
        results[side] = trial(support / 'experience.pyz', app, language)
        print(language, side, 'checked installed Order Draft', flush=True)
    if language == 'c':
        from tools.performance.draft_pressure import SESSIONS, summarize
        samples = {side: [] for side in clients}
        for pair in range(SESSIONS):
            for side in list(clients)[::1 if pair % 2 == 0 else -1]:
                sample = trial(support / 'experience.pyz', clients[side], language, mode='foreground')
                samples[side].append(sample)
                print(language, pair, side, 'checked foreground delivery', flush=True)
        for side, trials in samples.items():
            results[side]['foreground'] = summarize(trials)
    return results
