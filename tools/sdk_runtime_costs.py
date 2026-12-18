"""Measure activation reservations and physical stack mappings on a quiescent single-call node."""
from tools.phase2_operator_process import require
from tools.dev_workflow import runtime_costs as costs
from tools.dev_workflow.runtime_costs import (
    CLOSED, CUMULATIVE, EVENTS, FIELDS, KINDS, LIFECYCLE, MEMORY, STACKS, STORE,
)


SESSION_BYTES = ('session_native_reserved_bytes', 'session_native_confirmed_bytes',
                 'session_runtime_peak_sum_bytes', 'session_pending_growth_bytes')


def session_memory(counters):
    """Use one tenant observation. Do not mix direct charges with delegated envelopes."""
    require(counters.get('session_memory_available') == '1', 'session-memory-unavailable')
    result = {}
    for key in SESSION_BYTES:
        value = counters.get(key)
        require(type(value) is str and 0 < len(value) <= 20 and value.isascii()
                and value.isdigit() and str(int(value)) == value and int(value) < 2**64,
                'session-memory-counter')
        result[key] = int(value)
    require(result['session_native_confirmed_bytes'] <= result['session_native_reserved_bytes'],
            'session-memory-reservation')
    return result


def held_session(usage):
    """Report one occupied tenant slot without attributing process RSS to a guest."""
    tenant = usage['tenantUsage']
    counters = tenant['counters']
    require(tenant['scope'] == 'tenant' and not tenant['unavailable']
            and counters['occupied_session_slots'] == counters['sessions'] == '1',
            'held-session-ownership')
    if counters.get('session_memory_available') == '0':
        return {'unavailable': 'accounting-busy'}
    return session_memory(counters)


def guarded_stacks(before, after):
    return costs.guarded_stacks(before, after, require=require)


def retired_cost(before, after, *, roots=1, require_stacks=True, include_lifecycle=True):
    return costs.retired_cost(before, after, require=require, roots=roots,
                              require_stacks=require_stacks, include_lifecycle=include_lifecycle)


def snapshot(usage):
    require(not usage['unavailable'], 'sdk-runtime-usage-unavailable')
    return {key: int(usage['counters'][key]) for key in (*FIELDS, *MEMORY)}


def isolated_call(before, held, after, *, competing_refusal=False, synchronous=False):
    """Sample one held reply and, if requested, a competing refused call after the scan."""
    samples = before, held, after
    require(all(isinstance(row, dict) for row in samples), 'sdk-runtime-invalid-sample')
    # Historical archives may precede the entire event group. Every current
    # snapshot still requires it. Never fill absent observations with zeroes.
    events = any(key in row for key in LIFECYCLE for row in samples)
    if any(key in row for row in samples for key in MEMORY):
        require(all(type(row.get(key)) is int and 0 <= row[key] < 2**64 - 1
                    for row in samples for key in MEMORY)
                and all(before[key] == held[key] for key in MEMORY),
                'sdk-runtime-overlapping-memory-release')
    omitted = () if events else LIFECYCLE
    for row in samples:
        require(all(type(row.get(key)) is int and 0 <= row[key] < 2**64 - 1
                    for key in FIELDS if key not in omitted), 'sdk-runtime-invalid-sample')
    require(all(before[key] <= held[key] <= after[key] for key in CUMULATIVE if key not in omitted)
            and all(before[key] == held[key] for key in (*STORE, *CLOSED, *LIFECYCLE) if key not in omitted),
            'sdk-runtime-overlapping-call')
    limit = held['broker_session_limit']
    require(0 < limit == before['broker_session_limit'] == after['broker_session_limit']
            and held['runtime_roots'] == (0 if synchronous else 1)
            and held['broker_reusable_session_slots'] == limit - 1,
            'sdk-runtime-session-not-held')
    # Only profiles that use the native stack allocator have mappings. An
    # empty observation never implies zero resident or guest stack bytes.
    cost = retired_cost(before, after, roots=2 if competing_refusal else 1, require_stacks=False,
                        include_lifecycle=events)
    live = {name: held['runtime_' + name] for name in KINDS}
    if synchronous:
        require(not competing_refusal and not any(live.values())
                and all(before[key] == after[key] for key in (*STACKS, *CLOSED, *LIFECYCLE) if key not in omitted),
                'sdk-runtime-unexpected-synchronous-work')
    require(all(not before['runtime_' + k] and not after['runtime_' + k]
                and live[k] <= cost['peakSums'][k] for k in KINDS), 'sdk-runtime-live-reservations')
    maps = held['broker_stack_maps'] - held['broker_stack_unmaps']
    size = held['broker_stack_mapped_bytes'] - held['broker_stack_unmapped_bytes']
    require(0 <= maps <= cost['guardedStacks']['mappings'] and 0 <= size <= cost['guardedStacks']['mappedBytes']
            and bool(maps) == bool(size), 'sdk-runtime-live-mappings')
    return {**cost, 'pendingReservations': live, 'pendingMappings': maps, 'pendingMappedBytes': size,
            'sessionLimit': limit, 'reusableSlotsWhilePending': limit - 1, 'pendingRuntimeRoots': held['runtime_roots']}
