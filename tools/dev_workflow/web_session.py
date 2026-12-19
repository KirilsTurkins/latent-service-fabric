"""Approved, isolated browser builds and recoverable local cutovers."""
from __future__ import annotations

import base64
import time

from . import (compact_revisions as revisions, compact_session as session, compact_store as store,
               compact_watch as watch, state)
from .common import require


def choices(application, installation, port, *, execute, provision):
    view = application.view
    decisions = session.decisions(view, installation, execute=execute, provision=provision)
    # A site never uses trusted-local admission, even without a guest component.
    decisions = [d for d in decisions if d.scope != 'fixture']
    if execute:
        decisions.append(store.Decision('website',
            f'Sign this local test revision and serve {application.site.package} on 127.0.0.1:{port}',
            {**store.approval_scope(view, installation), 'site': application.site_id, 'api': application.api_id,
             'localhost': port, 'routes': application.site.plan(), 'revision': view.identity}))
    return decisions


class Owner(session.Session):
    def __init__(self, root, directory, application, port, terminal, *, execute=True):
        super().__init__(root, directory, application.view, ask=terminal.ask, progress=terminal.progress, execute=execute)
        self.application, self.port = application, port
        self.decisions = choices(application, self.installation, port, execute=execute, provision=self.provision)

    def check_inputs(self):
        require(store.project_home(self.root, self.directory) == self.home and
                store.lookup(self.root, self.view.spec, self.view.pins) == self.installation,
                'website or toolkit changed')
        self.application.check(self.directory)

    def needs_fresh(self, item):
        if not item or item.get('selection') != self.installation['receipt']:
            return True
        if not item.get('webPort'):
            return bool(item.get('identity') or item.get('configured'))
        return (item['webPort'] != self.port or item.get('identity') != self.view.identity or
                item.get('configured') and time.time() + 60 >= item['expires'])

    def call(self, action, **args):
        return self.connection.call('web', {'action': action, 'descriptor': self.view.descriptor, **args}, timeout=480)

    def stage(self):
        item, app = self.item, self.application
        if item.get('configured'):
            return
        previous = self.data.get('active')
        prior = None
        if (previous and previous != item and previous.get('host') and previous['host'] == item.get('host')
                and previous['selection'] == item['selection']):
            prior = revisions.open_workspace(self.root, previous)[1].context
        item.update(webPort=self.port, admission='signed-fixture', identity=self.view.identity,
                    siteIdentity=app.site_id, apiIdentity=app.api_id)
        self.save('assembling')
        if app.api_id and not item.get('build'):
            if prior and previous.get('apiIdentity') == app.api_id:
                key = previous['build']['buildKey']
                with state.lock(self.ws):
                    self.check()
                    result = self.call('reuse', prior=prior, buildKey=key)
                    require(result['buildKey'] == key, 'different-api-build')
                item['reusedApi'] = key
            compiled = self.compile()
            if item.get('reusedApi'):
                require(compiled['buildKey'] == item['reusedApi'], 'unexpected-api-cache-miss')
        reuse = {}
        if prior and previous.get('siteIdentity') == app.site_id:
            reuse['prior'] = prior
        with self.step('assemble'), state.lock(self.ws):
            self.check()
            result = self.call('prepare' if self.execute else 'build', site=app.site_id,
                manifest=app.manifest.decode(), port=self.port, consent=self.execute,
                fixtures=self.view.access.fixtures if self.view.access else {},
                assets={path: base64.b64encode(raw).decode() for path, raw in app.public.items()}, **reuse)
            require(result['site'] == app.site_id and result['api'] == bool(app.api_id), 'wrong-static-package')
            if reuse:
                require(result['package'] == previous['package'], 'site-package-changed')
                item['reusedSite'] = result['package']
            item['package'] = result['package']
            if self.execute:
                item.update(configured=True, expires=result['expires'])
            self.save('prepared' if self.execute else 'built')

    def up(self):
        require(self.item['expires'] > time.time(), 'expired-test-profile')
        status = self.connection.call('up', {}, timeout=195)
        require(status['readiness']['authenticated'] and status['readiness']['activationReady'], 'node not ready')

    def original(self):
        """Reopen only a previously verified route set. No signing, writes or replay."""
        self.up()
        report = self.call('status', site=self.item['siteIdentity'])
        require(report['ready'] and report['sitePackage'] == self.item['package']
                and report['routeSet'] == self.item['routes']['routeSet'], 'original-routes-unavailable')
        return report

    def activate(self):
        self.check()
        if 'routes' in self.item:
            self.report = self.original()
            return
        if self.application.api_id:
            # The signed web profile was prepared during staging.
            if not self.item.get('deployment'):
                super().activate()
            else:
                self.up()
            if not self.item.get('guardChecked'):
                require(self.test([])['passed'], 'web-handler-scenario-failed')
                self.item['guardChecked'] = True
                self.save('guard-checked')
        else:
            self.up()
        with self.step('route-set'), state.lock(self.ws):
            self.check()
            self.report = self.call('apply', site=self.application.site_id)
            require(self.report['ready'] and self.report['sitePackage'] == self.item['package'],
                    'review-web-route-set')
            self.item['routes'] = self.report
            self.save('routed')

    def result(self):
        return {'site': self.application.site.package, 'workspace': self.item['workspace'],
                'reusedApi': bool(self.item.get('reusedApi')), 'reusedSite': bool(self.item.get('reusedSite')),
                'timingsMillis': self.timings, 'package': self.item.get('package'),
                **({'build': self.item['build']} if self.item.get('build') else {})}

    def recover(self, apply):
        item = self.data.get('pending') or self.data.get('active')
        require(item and item.get('configured') and item['identity'] == self.view.identity
                and item['webPort'] == self.port, 'restore the exact pending web revision to inspect it')
        self.item = item
        self.ws, self.connection = session.verify_workspace(self.root, item, self.installation)
        live = watch.Live(self)
        try:
            live.attach()
            live.started = True
            self.up()
            if item.get('apiIdentity') and not item.get('deployment'):
                recovered = self.connection.call('recover', {}, timeout=180)
                return {'stage': 'inspect original API deployment', 'operation': recovered.get('state'),
                        'next': 'lsf status'}
            report = self.call('status', site=item['siteIdentity'])
            if apply and not report['ready']:
                require(not item.get('apiIdentity') or item.get('guardChecked'), 'inspect API checks first')
                self.check()
                report = self.call('apply', site=item['siteIdentity'])
            if report['ready'] and apply:
                require(report['sitePackage'] == item['package'], 'different-web-recovery-target')
                item['routes'] = report
                self.save('reconciled', uncertain=False)
                self.promote()
            return {**report, 'next': 'lsf web serve' if apply and report['ready'] else 'lsf web recover --apply'}
        finally:
            live.close()

    def start(self, previous=None):
        """Prepare in isolation, hold the old port until cutover, restore it if readiness fails."""
        self.data = session.load(self.home)
        require(not self.data.get('uncertain') and self.data.get('stage') not in ('deploy', 'route-set'),
                'inspect the original operation with lsf web recover')
        self.approve()
        state.atomic(self.home, 'pin.json', {k: self.installation[k] for k in (
            'language', 'profile', 'bundle', 'version', 'backend')})
        self.prepare()
        live = watch.Live(self)
        drained = False
        try:
            live.attach()
            self.stage()
            self.check()
            live.alive()
            if not self.execute:
                live.close()
                return None
            if previous:
                previous.close()
                drained = True
            live.start()
            self.check()
            self.promote()
            self.save('serving', uncertain=False)
            return live
        except BaseException as exc:
            last = self.data.get('stage')
            try:
                live.close()
            finally:
                self.save('failed', failedAt=last, uncertain=bool(getattr(exc, 'uncertain', False)) or
                          last in ('deploy', 'route-set'))
                if drained and self.data.get('active') != self.item:
                    previous.attach()
                    previous.started = True
                    previous.owner.original()
            raise
