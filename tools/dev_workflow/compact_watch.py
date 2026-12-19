"""A foreground, one-worker edit loop with durable promotion and drain."""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import sys
import time

from . import compact_project as project, compact_session as session, compact_store as store, foreground, state
from .common import DevError, encode, require

WATCH = 'watch.json'
STOP = 'watch-stop.json'


def request_stop(home):
    if not os.path.lexists(home / WATCH):
        return False
    current = state.load(home, WATCH)
    if not current.get('running'):
        return False
    try:
        with state.lock(home, 'watch.lock', create=False):
            return False  # A crashed watcher has no live lease.
    except PermissionError:
        pass
    except BlockingIOError:
        pass
    state.atomic(home, STOP, {'generation': current['generation']})
    return True


def capture(directory, root=None):
    spec, pins = project.manifest(directory)
    return project.observe(directory, spec, pins, root)[0]['identity']


def event(terminal, stage, **detail):
    if terminal.machine:
        sys.stdout.buffer.write(encode({'schemaVersion': 'latent.app.watch.v1', 'event': stage, **detail}))
        sys.stdout.buffer.flush()
    else:
        text = ' '.join(str(detail[key]) for key in ('code', 'endpoint', 'serving', 'next') if detail.get(key))
        terminal.progress((stage + ' ' + text).rstrip())
        if detail.get('response') or detail.get('diagnostics'):
            from .compact_cli import human
            human(detail)


class Live:
    """Hold only the current node and at most one candidate."""
    def __init__(self, owner):
        self.owner = owner
        self.resources = ExitStack()
        self.started = False

    def close(self):
        try:
            if self.started:
                status = self.owner.connection.call('down', {}, timeout=180)
                require(status['state'] == 'stopped' and status['reaped'], 'watch-drain-unconfirmed')
                self.started = False
        except BaseException as error:
            raise DevError('watch-drain-unconfirmed', uncertain=True) from error
        finally:
            self.resources.close()

    def attach(self):
        self.alive = self.resources.enter_context(foreground.lease(self.owner.connection))
        self.resources.enter_context(state.lock(self.owner.ws, 'foreground.lock'))

    def start(self):
        self.alive()
        self.started = True
        self.owner.activate()
        self.alive()

    def endpoint(self):
        return '127.0.0.1:' + str(self.owner.item['port'])


class Watch:
    def __init__(self, root, directory, terminal, args):
        self.root, self.directory = root, directory
        self.terminal, self.args = terminal, args
        self.home = store.project_home(root, directory, create=True)
        self.generation = secrets.token_hex(16)
        self.live = None
        self.initial = True

    def stopping(self):
        return ((self.home / STOP).exists() and
                state.load(self.home, STOP)['generation'] == self.generation)

    def publish(self, stage, **details):
        if self.live:
            details.setdefault('serving', self.live.owner.item['identity'])
            details.setdefault('endpoint', self.live.endpoint())
        state.atomic(self.home, WATCH, {'running': stage != 'stopped', 'generation': self.generation,
                                      'stage': stage, **{k: details[k] for k in (
                                          'serving', 'endpoint', 'revision', 'code') if k in details}})
        event(self.terminal, stage, **details)

    def capture(self):
        return capture(self.directory, self.root)

    def resolve(self, observed):
        view = project.resolve(self.directory, self.root)
        require(view.authored == observed, 'guest-build-superseded')
        return view

    def controller(self, view, **kwargs):
        return session.Session(self.root, self.directory, view, **kwargs)

    def advance(self, observed):
        view = self.resolve(observed)
        if self.live and self.live.owner.view.access and self.live.owner.view.access != view.access:
            self.close()
            self.publish('stopped', next='review the changed access before restarting')
        build_only = view.spec.profile != 'standard' or self.args.build_only
        owner = self.controller(view,
            ask=self.terminal.ask if self.initial else lambda _: False,
            progress=lambda name: self.publish(name, revision=view.identity), execute=not build_only)
        owner.unchanged = lambda: not self.stopping() and self.capture() == observed
        owner.data = session.load(self.home)
        for role in ('active', 'pending', 'retiring'):
            existing = owner.data.get(role) or {}
            if existing.get('persistent'):
                from .compact_state import storage
                require(build_only and view.spec.template == 'counter' and not existing.get('original')
                        and existing['persistent'] == storage(view, owner.installation).inputs,
                        'keep retained state unchanged and recover the original counter before watching')
        require(not owner.data.get('uncertain') and owner.data.get('stage') not in ('deploy', 'invoke', 'test'),
                'inspect the previous operation with lsf recover')
        if self.args.offline:
            require(owner.installation['backend'] in ('linux', 'wsl2'), 'offline mode refuses remote backends')
        owner.approve()
        state.atomic(owner.home, 'pin.json', {k: owner.installation[k] for k in (
            'language', 'profile', 'bundle', 'version', 'backend')})
        self.initial = False
        if self.live and not owner.needs_fresh(self.live.owner.item):
            self.publish('serving', revision=view.identity)
            return
        trial = Live(owner)
        try:
            owner.prepare()
            trial.attach()
            owner.compile()
            self.publish('built', revision=view.identity)
            if build_only:
                owner.save('built')
                self.publish('build-only', revision=view.identity)
                return
            trial.start()
            self.publish('prepared', revision=view.identity)
            checked = owner.test([])
            if not checked['passed']:
                owner.save('rejected', passed=False)
                self.publish('rejected', revision=view.identity, tests=checked['results'], next='edit the failing case')
                return
            owner.check()
            response = owner.invoke(session.arguments(view, self.args.operation, self.args.values, self.args.input))
            require(response['category'] == 'success', 'sample-call-rejected')
            self.publish('checked', revision=view.identity)
            owner.check()
            prior = self.live
            if owner.data.get('pending'):
                owner.save('serving', active=owner.item, pending=None, retiring=owner.data.get('active'))
            else:
                owner.save('serving')
            self.live, trial = trial, None
            try:
                self.publish('serving', revision=view.identity, response=response)
            finally:
                if prior:
                    prior.close()
            owner.retire()
        except BaseException as exc:
            last = owner.data.get('stage')
            uncertain = getattr(exc, 'uncertain', last in ('deploy', 'invoke', 'test'))
            owner.save('uncertain' if uncertain else 'failed', failedAt=last, uncertain=uncertain)
            raise
        finally:
            if trial:
                trial.close()

    def close(self):
        if self.live:
            self.live.close()
            self.live = None

    def run(self):
        with state.lock(self.home, 'watch.lock'), state.lock(self.home):
            self.publish('watching', next='save to rebuild, Ctrl+C to stop')
            previous = None
            next_health = 0.0
            failed_read = None
            renewed = None
            try:
                while not self.stopping():
                    now = time.monotonic()
                    if self.live:
                        self.live.alive()
                        if now >= next_health:
                            health = self.live.owner.connection.call('status', {}, timeout=30)
                            require(health.get('state') == 'ready', 'watch-node-no-longer-serving')
                            next_health = time.monotonic() + 10
                        expires = self.live.owner.item.get('expires', float('inf'))
                        if self.live.owner.view.access and not all(
                                d.granted(self.home) for d in self.live.owner.decisions if d.scope == 'access'):
                            expires = 0
                        if time.time() >= expires:
                            self.close()
                            self.publish('expired', next='review the signed fixture')
                            previous = None
                        elif time.time() + 60 >= expires and renewed != expires:
                            previous, renewed = None, expires
                    try:
                        observed = self.capture()
                        failed_read = None
                        if observed != previous:
                            time.sleep(0.25)
                            if self.stopping() or observed != self.capture():
                                continue
                            previous = observed
                            self.advance(observed)
                    except (DevError, OSError, ValueError) as error:
                        code = error.code if isinstance(error, DevError) else 'incomplete-application-files'
                        if getattr(error, 'uncertain', False) or hasattr(error, 'request') or self.initial:
                            raise
                        if code != failed_read:
                            self.publish('failed', code=code, diagnostics=getattr(error, 'diagnostics', []),
                                         next='edit and save or stop to review')
                        failed_read = code
                    time.sleep(0.4)
            finally:
                try:
                    self.close()
                except DevError:
                    state.atomic(self.home, session.SESSION, {**session.load(self.home), 'stage': 'uncertain', 'uncertain': True})
                    self.publish('uncertain', next='lsf recover')
                    raise
                data = session.load(self.home)
                if data and not data.get('uncertain'):
                    state.atomic(self.home, session.SESSION, {**data, 'stage': 'stopped'})
                self.publish('stopped')
        return {'stage': 'stopped'}
