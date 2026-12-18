#include "mailbox.h"
#include <errno.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <threads.h>

enum { phases = 4, chunk = 262144, attempts = 32 };
struct rendezvous { atomic_uint turn; unsigned seed; int callbacks; };
static _Thread_local int marker;

/* Both callers execute the same installed dependency. Each chunk has only
 * local arithmetic. Its intermediate state is private to the calling stack. */
static uint32_t mix(uint32_t seed) {
    volatile uint32_t state = seed;
    for (unsigned i = 0; i < chunk; ++i) {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
    }
    return state;
}
typedef uint32_t (*transform)(uint32_t);
static uint32_t dispatch(transform run, uint32_t state) {
    volatile uint32_t saved = state;
    transform volatile callback = run;
    uint32_t result = callback(state);
    if (saved != state) abort();
    return result;
}
static int wait_for(struct rendezvous *shared, unsigned turn) {
    for (int attempt = 0; attempt < attempts; ++attempt) {
        uint32_t state = shared->callbacks ? dispatch(mix, shared->seed) : mix(shared->seed);
        if (!state) return -1;
        if (atomic_load_explicit(&shared->turn, memory_order_acquire) == turn) return 0;
    }
    return -1;
}
static int reply(void *argument) {
    struct rendezvous *shared = argument;
    if (marker) abort();
    marker = 23;
    errno = EDOM;
    for (unsigned phase = 1; phase <= phases; ++phase) {
        if (wait_for(shared, 2 * phase - 1)) return -1;
        atomic_store_explicit(&shared->turn, 2 * phase, memory_order_release);
    }
    return marker == 23 && errno == EDOM ? 0 : -1;
}
int compiled_progress(int callbacks, unsigned seed) {
    struct rendezvous shared = {.seed = seed, .callbacks = callbacks};
    thrd_t worker;
    int status;
    marker = 41;
    errno = ERANGE;
    if (thrd_create(&worker, reply, &shared) != thrd_success) return -1;
    unsigned completed = 0;
    for (unsigned phase = 1; phase <= phases; ++phase) {
        atomic_store_explicit(&shared.turn, 2 * phase - 1, memory_order_release);
        if (wait_for(&shared, 2 * phase)) break;
        completed = phase;
    }
    if (thrd_join(worker, &status) != thrd_success || status || completed != phases ||
        marker != 41 || errno != ERANGE) return -1;
    return (int)(mix(seed) % 65521u);
}
