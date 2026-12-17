"""Publication-scoped summaries of retained stream operations in a tenant journal."""
import re

from .client import successful
from .common import DevError, require

RESULTS = {'AUDIT_OPERATION_RESULT_COMMITTED': 'committed',
           'AUDIT_OPERATION_RESULT_REJECTED': 'rejected',
           'AUDIT_OPERATION_RESULT_NOT_STARTED': 'notStarted',
           'AUDIT_OPERATION_RESULT_UNKNOWN': 'unknown'}
MORE = {'AUDIT_PAGE_STOP_RECORD_LIMIT', 'AUDIT_PAGE_STOP_BYTE_LIMIT', 'AUDIT_PAGE_STOP_SCAN_LIMIT'}


def counter(value):
    require(isinstance(value, str) and re.fullmatch(r'0|[1-9][0-9]{0,19}', value)
            and int(value) < 2**64, 'stream-audit-invalid-counter')
    return int(value)


def selected(value, owner, root):
    identities = value.get('identities') or {}
    ctx = identities.get('capability') or {}
    provider = owner['provider']
    if (ctx.get('rootActivation') != root or ctx.get('capability') != provider['capability']
            or ctx.get('service') != owner['consumer'] or identities.get('publicationId') != owner['publication']
            or ctx.get('providerProfile') != provider['profile']
            or ctx.get('providerConfigurationDigest') != provider['configurationDigest']
            or ctx.get('providerConfigurationEpoch') != provider['configurationEpoch']
            or (ctx.get('binding') or {}).get('id') != owner['bindingId']):
        return None
    return ctx


def scan(client, owner, root, operations, *, start=None, end=None):
    """Read one bounded snapshot. Unpaired events never imply success, failure or a retry."""
    args = ['audit', 'query', '--scope', 'tenant', '--page-size', '64']
    if start is not None or end is not None:
        require(start is not None and end is not None and counter(start) <= counter(end),
                'stream-audit-invalid-window')
        args.extend(('--from-unix-millis', start, '--to-unix-millis', end))
    counts, pending, seen, token = {}, {}, set(), None
    snapshot, last, scanned = None, 0, 0
    scope = {'kind': 'AUDIT_SCOPE_KIND_TENANT', 'tenant': owner['tenant']}
    for pages in range(1, 65):
        extra = ('--page-token', token) if token is not None else ()
        page = successful(client.call(*args, *extra, timeout=5))
        coverage = page['coverage']
        current = (coverage['epoch'], counter(coverage['retainedFloor']), counter(coverage['highWatermark']))
        if snapshot is None:
            snapshot = current
        epoch, floor, high = snapshot
        require(current == snapshot and isinstance(epoch, str) and epoch and 0 < floor <= high + 1,
                'stream-audit-snapshot-changed')
        records = page['records']
        count = counter(coverage['scanned'])
        scanned += count
        require(isinstance(records, list) and len(records) <= min(64, count) and scanned <= high - floor + 1,
                'stream-audit-page-bound')
        for record in records:
            sequence = counter(record['sequence'])
            require(record['epoch'] == epoch and record['scope'] == scope
                    and last < sequence <= high and sequence >= floor, 'stream-audit-record-scope')
            last = sequence
            data = record['data']
            if 'observation' in data:
                continue
            require(('attempt' in data) != ('outcome' in data), 'stream-audit-record-kind')
            attempt = 'attempt' in data
            value = data['attempt' if attempt else 'outcome']
            ctx = selected(value, owner, root)
            if ctx is None:
                continue
            op = ctx['operation']
            require(op in operations, 'stream-audit-unrecognized-operation')
            row = counts.setdefault(op, dict.fromkeys(('attempts', *RESULTS.values(), 'unpairedAttempts',
                                                      'unpairedOutcomes'), 0))
            if attempt:
                pending[sequence] = (op, ctx['activation'])
                row['attempts'] += 1
                row['unpairedAttempts'] += 1
            else:
                original = counter(value['attemptSequence'])
                require(0 < original < sequence and value['result'] in RESULTS, 'stream-audit-invalid-outcome')
                if original in pending:
                    require(pending.pop(original) == (op, ctx['activation']), 'stream-audit-attempt-mismatch')
                    row['unpairedAttempts'] -= 1
                else:
                    require(original < floor or start is not None, 'stream-audit-attempt-missing')
                    row['unpairedOutcomes'] += 1
                row[RESULTS[value['result']]] += 1
        token = page['page']['nextPageToken']
        if token is None:
            require(coverage['stop'] == 'AUDIT_PAGE_STOP_END'
                    and type(coverage['previousSessionLossUnknown']) is bool, 'stream-audit-incomplete')
            return {'executionPermission': False, 'scope': 'tenant', 'operations': counts,
                    'coverage': {'pages': pages, 'scanned': scanned, 'retainedFloor': floor,
                                 'highWatermark': high, 'timeFiltered': start is not None,
                                 'droppedObservations': counter(coverage['droppedObservations']),
                                 'unknownOutcomes': counter(coverage['unknownOutcomes']),
                                 'previousSessionLossUnknown': coverage['previousSessionLossUnknown']}}
        require(coverage['stop'] in MORE and count > 0 and isinstance(token, str)
                and 0 < len(token) <= 256 and token not in seen, 'stream-audit-cursor')
        seen.add(token)
    raise DevError('stream-audit-narrow-window-required')
