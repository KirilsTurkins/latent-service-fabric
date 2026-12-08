#include "mailbox.h"
#include <errno.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <threads.h>

enum { rounds = 32, poll_limit = 1000000 };
struct exchange {
    atomic_int turn;
    atomic_uint updates;
    unsigned checksum;
    int use_cas;
};
static _Thread_local int local_identity;

static int advance(struct exchange *box, int side)
{
    for (int step = side; step < rounds; step += 2) {
        unsigned polls = 0;
        while (atomic_load_explicit(&box->turn, memory_order_acquire) != step) {
            if (++polls == poll_limit) return -1;
        }
        box->checksum = (3 * box->checksum + (unsigned)step + 1) % 65521;
        if (atomic_fetch_add_explicit(&box->updates, 1u, memory_order_relaxed) != (unsigned)step)
            abort();
        if (box->use_cas) {
            int expected = -1;
            if (atomic_compare_exchange_strong(&box->turn, &expected, step + 1) || expected != step) abort();
            while (!atomic_compare_exchange_weak_explicit(&box->turn, &expected, step + 1,
                                                          memory_order_release, memory_order_relaxed)) {
                if (expected != step) abort();
            }
        } else {
            atomic_store_explicit(&box->turn, step + 1, memory_order_release);
        }
    }
    return 0;
}

static int worker(void *arg)
{
    if (local_identity != 0) abort();
    local_identity = 37;
    errno = EDOM;
    int result = advance(arg, 1);
    if (local_identity != 37 || errno != EDOM) abort();
    return result;
}

int atomic_handoff(int mode, unsigned seed)
{
    struct exchange box = { .turn = 0, .updates = 0, .checksum = seed, .use_cas = mode == 2 };
    if (mode == 0) {
        volatile atomic_uint value = 0;
        for (unsigned step = 0; step < rounds; ++step) {
            unsigned next = (3 * box.checksum + step + 1) % 65521;
            if (atomic_exchange(&value, next) != (step ? box.checksum : 0)) abort();
            box.checksum = atomic_load(&value);
        }
    } else {
        thrd_t child;
        local_identity = 19;
        errno = ERANGE;
        if (thrd_create(&child, worker, &box) != thrd_success) abort();
        int result = advance(&box, 0), child_result;
        if (thrd_join(child, &child_result) != thrd_success || result || child_result
                || local_identity != 19 || errno != ERANGE || atomic_load(&box.updates) != rounds
                || atomic_exchange(&box.turn, -1) != rounds) return -1;
    }
    return (int)box.checksum;
}
