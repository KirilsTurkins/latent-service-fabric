"""Inspect the recorded operation on its original application node. Never submit it again."""
from __future__ import annotations

from . import foreground, state
from .common import DevError, MAX_START_SECONDS, require


def unresolved(current):
    # A process killed during a call cannot write the normal exception record.
    return bool(current.get('uncertain') or current.get('stage') in ('deploy', 'invoke', 'test'))


def inspect(workspace, connection):
    from .compact_session import stopped

    with foreground.lease(connection) as alive, state.lock(workspace, 'foreground.lock'), state.lock(workspace):
        alive()
        status = connection.call('status', {})
        workflow = status['workflow']
        pending = workflow['pendingOperation'] or workflow.get('localService', {}).get('pendingOperation')
        expected = pending['id'] if pending else None
        start = pending and status['state'] == 'stopped'
        started = False
        try:
            if start:
                require(stopped(status, allow_idle=True), 'confirm-stopped-owner-before-recovery')
                status = connection.call('up', {}, timeout=MAX_START_SECONDS + 15)
                started = True
            if pending:
                require(status['state'] == 'ready' and status.get('readiness', {}).get('authenticated') is True,
                        'original-node-not-ready-for-recovery')
            alive()
            observed = connection.call('recover', {'expectedOperation': expected}, timeout=180)
            if pending:
                require(observed.get('id') == expected and observed.get('kind') == pending['kind']
                        and observed.get('state') == 'recovered', 'original-operation-not-confirmed')
            else:
                require(observed.get('state') == 'no-pending-operation', 'operation-changed-during-recovery')
            return {k: observed[k] for k in ('state', 'id', 'kind', 'category', 'dependency') if k in observed}
        finally:
            if start:
                down = connection.call('down', {}, timeout=180)
                if not stopped(down, allow_idle=not started):
                    raise DevError('recovery-node-shutdown-unconfirmed', uncertain=True)
