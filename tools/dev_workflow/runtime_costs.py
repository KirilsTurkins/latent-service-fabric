"""Shared arithmetic for isolated signed-node intervals. No process access."""


def guarded_stacks(before, after, *, require):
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


def retired_cost(before, after, *, require, roots=1, require_stacks=True, include_lifecycle=True):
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
    stacks = guarded_stacks(before, after, require=require)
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
