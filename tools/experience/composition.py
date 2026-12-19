"""Black-box checks for live editing, two languages and local web ingress."""
from __future__ import annotations

from contextlib import contextmanager
import http.client
import json
from queue import Empty, Queue
import re
import subprocess
import tempfile
import threading
import time

from tools.dev_workflow.common import require
from . import invocations, journey, measure


@contextmanager
def foreground(app, directory, *arguments):
    """Stop through the public ownership protocol, never search the host process list."""
    events = Queue(maxsize=256)
    observed = []
    with tempfile.TemporaryFile() as logs:
        started = time.monotonic()
        child = subprocess.Popen([app.binary, *arguments, *app.options, '--json'], cwd=directory, env=app.env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=logs)

        def listen():
            with child.stdout as stream:
                for line in stream:
                    if len(line) > 1024 * 1024 or events.full():
                        return
                    events.put(line)

        worker = threading.Thread(target=listen, daemon=True)
        worker.start()

        def wait(*stages):
            deadline = time.monotonic() + 720
            while time.monotonic() < deadline:
                try:
                    row = json.loads(events.get(timeout=1))
                except Empty:
                    require(child.poll() is None, 'foreground process ended before ' + '/'.join(stages))
                    continue
                require(row.get('schemaVersion') == 'latent.app.watch.v1', 'unexpected foreground reply')
                observed.append({'event': row['event'], 'elapsedMillis': measure.elapsed(started)})
                if row['event'] in stages:
                    return row
                require(row['event'] not in ('failed', 'stopped', 'expired', 'uncertain', 'rejected', 'retained'),
                        'unexpected event ' + row['event'])
            raise TimeoutError('no matching watch event')

        try:
            yield wait, observed
        finally:
            try:
                if child.poll() is None:
                    app.call(directory, 'stop', label='stop-foreground')
                require(child.wait(timeout=200) == 0, 'unconfirmed foreground cleanup')
                worker.join(timeout=3)
                require(not worker.is_alive(), 'watch output still active')
                logs.seek(0)
                app.rows.append({'stage': 'foreground', 'elapsedMillis': measure.elapsed(started),
                                 **measure.events(logs.read(4 * 1024 * 1024))})
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=30)


def watch(app, directory, handler, history):
    path = directory / handler
    before = path.read_bytes()
    try:
        with foreground(app, directory, 'run', '--watch') as (wait, events):
            serving = wait('serving')
            require(serving['response']['values'] == [{'ok': 'Hello, Ada!'}], 'watch did not activate')
            path.write_bytes(before + b'\nthis is not valid guest code ! ! !\n')
            failed = wait('failed')
            require(failed.get('serving') == serving['serving'] and failed.get('endpoint') == serving['endpoint']
                    and failed.get('diagnostics'), 'broken edit displaced the serving endpoint')
            # Race another save against compilation and require the latest input.
            path.write_bytes(before + b'\n// temporary edit\n')
            wait('build')
            path.write_bytes(before + b'\n// second edit\n')
            path.write_bytes(before + b'\n// final edit\n')
            revised = wait('failed', 'serving')
            if revised['event'] == 'failed':
                require(revised['serving'] == serving['serving'], 'cancelled edit replaced the working build')
                revised = wait('serving')
            current = app.call(directory, 'inspect')
            require(revised['serving'] == current['identity'] and revised['serving'] != serving['serving'],
                    'watch installed a stale edit')
            path.write_bytes(before)
            require(wait('serving')['serving'] == serving['serving'], 'watch did not restore original source')
            require(app.call(directory, 'status')['watch']['running'], 'missing watch status')
        history.capture('watch-stopped')
        return events
    finally:
        path.write_bytes(before)


def mixed(app, projects):
    directory = projects / 'shop'
    app.call(projects, 'workspace', 'new', 'shop', '--provider', 'c')
    plan = app.call(directory, 'workspace', 'plan')
    require(plan['toolkits'] == 2 and plan['contracts'] == 1, 'mixed application needs two SDKs and one contract')
    authored = [p.relative_to(directory).as_posix() for p in directory.rglob('*') if p.is_file()
                and p.relative_to(directory).parts[0] in ('checkout', 'prices', 'contracts')]
    history = measure.Project(directory, starter=False, author=authored)
    price = app.call(directory, 'test', '--member', 'prices', approve=journey.TEST)
    require(price['passed'] and price['environment'] == 'node', 'provider test failed')
    refused = app.call(directory, 'run', '2', approve=journey.TEST, expect=4)
    require(refused['request']['scope'] == 'access', 'local service edge was not reviewed independently')
    allowed = (*journey.TEST, 'access')
    invocations.reply(app.call(directory, 'run', '2', approve=allowed), 'Total 6')
    history.capture('called')
    contract = directory / 'contracts/pricing.wit'
    original = contract.read_bytes()
    contract.write_bytes(original.replace(b'items: u32', b'items: string'))
    try:
        app.call(directory, 'run', '2', expect=2)
    finally:
        contract.write_bytes(original)
    history.capture('incompatible-contract-refused')
    source = next((directory / 'prices/src').rglob('*.c'))
    raw = source.read_bytes()
    require(b'items * 3' in raw, 'expected a pricing handler')
    source.write_bytes(raw.replace(b'items * 3', b'items * 4'))
    history.commit('reprice', {source.relative_to(directory).as_posix()})
    invocations.reply(app.call(directory, 'run', '2', approve=allowed), 'Total 8')
    for member in ('checkout', 'prices'):
        app.call(directory, 'stop', '--member', member)
        app.call(directory, 'clean', '--member', member, approve=('clean',))
    history.capture('stopped')
    return history.report()


def request(ingress, method, path, status):
    match = re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{3,4})/', ingress)
    require(match and 1024 <= int(match[1]) <= 65535, 'test ingress must be loopback')
    client = http.client.HTTPConnection('127.0.0.1', int(match[1]), timeout=120)
    try:
        client.request(method, path)
        response = client.getresponse()
        data = response.read(1024 * 1024)
        require(response.status == status and len(data) < 1024 * 1024, 'unexpected ingress result for ' + path)
        return data
    finally:
        client.close()


def website(app, projects, api):
    name = 'dashboard' if api else 'brochure'
    folder = projects / name
    app.call(projects, 'web', 'new', name, *(['--api'] if api else []), approve=('download',))
    restored = app.call(folder, 'restore', '--plan')
    role = 'typescript' if api else 'typescript-site'
    require(set(restored['roles']) == {'linux', role, 'native'} and restored['localReceipt'],
            'wrong website package selection')
    plan = app.call(folder, 'web', 'plan')
    owned = [p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()
             and p.relative_to(folder).parts[0] in ('site', 'api')]
    history = measure.Project(folder, starter=False, author=owned)
    grants = (*journey.BUILD, 'website', 'access')
    result = app.call(folder, 'test', approve=grants)
    require(result['passed'] and bool(result.get('build')) == api, 'wrong site assembly')
    history.capture('tested')
    with foreground(app, folder, 'web', 'serve') as (wait, events):
        ready = wait('ready')
        ingress = ready['endpoint']
        require(request(ingress, 'GET', '/', 200), 'empty site')
        request(ingress, 'GET', '/missing-page', 404)
        if api:
            require(json.loads(request(ingress, 'GET', '/api/status', 200)) == {'status': 'available'},
                    'real status handler missing')
            request(ingress, 'GET', '/api/unknown', 404)
            request(ingress, 'POST', '/api/status', 405)
            css = folder / 'site/style.css'
            css.write_bytes(css.read_bytes() + b'\n/* reviewed refresh */\n')
            history.commit('asset-only-edit', {'site/style.css'})
            app.call(folder, 'web', 'refresh', '--apply', approve=grants)
            updated = wait('ready')
            require(updated['serving'] != ready['serving'] and updated['reusedApi'] and
                    b'reviewed refresh' in request(ingress, 'GET', '/style.css', 200), 'asset refresh rebuilt API')
    app.call(folder, 'clean', approve=('clean',))
    history.capture('stopped')
    return {'assets': plan['assets'], 'project': history.report(), 'events': events}
