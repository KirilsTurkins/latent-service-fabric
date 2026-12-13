"""Measure activation reservations and physical stack mappings on a quiescent single-call node."""
from tools.phase2_operator_process import require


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
    """Measure guarded mappings across quiescent boundaries on an isolated broker."""
    counts = {}
    for suffix in ('maps', 'mapped_bytes', 'unmaps', 'unmapped_bytes'):
        key = 'broker_stack_' + suffix
        start, end = int(before[key]), int(after[key])
        require(0 <= start <= end < 2**64 - 1, 'guarded-stack-reset-or-saturation')
        counts[suffix] = end - start
    require(all(int(row['broker_stack_maps']) == int(row['broker_stack_unmaps'])
                and int(row['broker_stack_mapped_bytes']) == int(row['broker_stack_unmapped_bytes'])
                for row in (before, after)) and bool(counts['maps']) == bool(counts['mapped_bytes']),
            'guarded-stack-incomplete-retirement')
    return {'mappings': counts['maps'], 'mappedBytes': counts['mapped_bytes'],
            'unmaps': counts['unmaps'], 'unmappedBytes': counts['unmapped_bytes']}


KINDS = ('tasks', 'executors', 'queued_work', 'waits', 'timers', 'results', 'native_owners')
MEMORY = ('broker_memory_registered', 'broker_memory_released',
          'broker_native_reserved_peak_sum', 'broker_native_confirmed_peak_sum')
EVENTS = ('draining', 'cancelling', 'stale_wake', 'retire_blocked', 'retired')


def retired_cost(before, after, *, roots=1, require_stacks=True, include_lifecycle=True):
    """Measure a known number of roots between two quiescent samples."""

    def delta(key):
        first, last = int(before[key]), int(after[key])
        require(0 <= first <= last < 2**64 - 1, 'sdk-runtime-reset-or-saturated-counter')
        return last - first

    require(delta('broker_store_reuse_reports') == roots and delta('broker_store_quarantine_reports') == 0
            and all(int(row['runtime_roots']) == 0
                    and int(row['broker_reusable_session_slots']) == int(row['broker_session_limit'])
                    for row in (before, after)), 'sdk-runtime-settled-store-count')
    peaks = {name: delta('closed_runtime_' + name + '_peak_sum') for name in KINDS}
    refused = {name: delta('closed_runtime_' + name + '_refused_roots') for name in KINDS}
    lifecycle = {name: delta('closed_runtime_' + name + '_roots') for name in EVENTS} if include_lifecycle else {}
    require(all(count <= roots for count in (*refused.values(), *lifecycle.values()))
            and sum(peaks.values()) <= 8192 * roots,
            'sdk-runtime-closed-root-accounting')
    stacks = guarded_stacks(before, after)
    memory = {}
    if any(key in row for key in MEMORY for row in (before, after)):
        require(all(all(key in row for key in MEMORY)
                    and int(row[MEMORY[0]]) == int(row[MEMORY[1]])
                    and int(row[MEMORY[2]]) >= int(row[MEMORY[3]]) for row in (before, after)),
                'sdk-runtime-pending-memory-release')
        registered, released, reserved, confirmed = map(delta, MEMORY)
        require(registered == released == roots and confirmed <= reserved,
                'sdk-runtime-native-peak-attribution')
        memory['nativeMemory'] = {'releasedLedgers': released, 'reservedPeakSumBytes': reserved,
                                  'confirmedPeakSumBytes': confirmed}
    require(not require_stacks or stacks['mappings'] >= roots, 'sdk-runtime-guarded-stack-retirement')
    return {'reusableStores': roots, 'peakSums': peaks, 'refusedRoots': refused, 'guardedStacks': stacks, **memory,
            **({'lifecycleRoots': lifecycle} if include_lifecycle else {})}


STACKS = ('broker_stack_maps', 'broker_stack_mapped_bytes', 'broker_stack_unmaps', 'broker_stack_unmapped_bytes')
STORE = ('broker_store_reuse_reports', 'broker_store_quarantine_reports')
CLOSED = tuple('closed_runtime_' + name + suffix for name in KINDS for suffix in ('_peak_sum', '_refused_roots'))
LIFECYCLE = tuple('closed_runtime_' + event + '_roots' for event in EVENTS)
CUMULATIVE = (*STACKS, *STORE, *CLOSED, *LIFECYCLE)
FIELDS = (*CUMULATIVE, 'runtime_roots', 'broker_session_limit', 'broker_reusable_session_slots',
          *('runtime_' + kind for kind in KINDS))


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
