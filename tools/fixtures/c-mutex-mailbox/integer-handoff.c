#include "mailbox.h"
#include <iso646.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <threads.h>

enum { rounds = 32, poll_limit = 1000000 };
static const unsigned long long first_ticket = 0x1234567800000000ULL;

static unsigned advance(unsigned checksum, unsigned step)
{
    return (3 * checksum + step + 1) % 65521;
}

/* The generic operations must evaluate the address and the operand once,
 * exchange the complete value and return its correctly typed predecessor. */
#define CHECK_INTEGER(type) do { \
    volatile _Atomic(type) values[2] = { 7, 0 }; \
    unsigned index = 0, operand = 3; \
    if (atomic_fetch_add(&values[index++], operand++) != 7 || index != 1 || operand != 4 || \
        atomic_fetch_sub_explicit(&values[0], 4, memory_order_relaxed) != 10 || \
        atomic_fetch_or(&values[0], 9) != 6 || atomic_fetch_and(&values[0], 13) != 15 || \
        atomic_fetch_xor(&values[0], 12) != 13) abort(); \
    type expected = 0; \
    if (atomic_compare_exchange_strong(&values[0], &expected, 12) || expected != 1 || \
        !atomic_compare_exchange_strong(&values[0], &expected, 12) || \
        atomic_exchange(&values[0], 9) != 12) abort(); \
    atomic_store_explicit(&values[0], 5, memory_order_release); \
    const volatile _Atomic(type) *saved = values; \
    if (atomic_load_explicit(saved, memory_order_acquire) != 5) abort(); \
} while (0)

static void check_integer_types(void)
{
    CHECK_INTEGER(char);
    CHECK_INTEGER(signed char);
    CHECK_INTEGER(unsigned char);
    CHECK_INTEGER(short);
    CHECK_INTEGER(unsigned short);
    CHECK_INTEGER(int);
    CHECK_INTEGER(unsigned int);
    CHECK_INTEGER(long);
    CHECK_INTEGER(unsigned long);
    CHECK_INTEGER(long long);
    CHECK_INTEGER(unsigned long long);
    CHECK_INTEGER(uint_fast16_t);
    CHECK_INTEGER(intptr_t);
    atomic_llong edge = LLONG_MAX;
    if (atomic_fetch_add(&edge, 1) != LLONG_MAX || atomic_fetch_sub(&edge, 1) != LLONG_MIN ||
        atomic_load(&edge) != LLONG_MAX) abort();
    atomic_bool ready = false;
    bool expected = true;
    if (atomic_compare_exchange_strong(&ready, &expected, true) || expected ||
        !atomic_compare_exchange_strong(&ready, &expected, true) || !atomic_exchange(&ready, false)) abort();
    atomic_store(&ready, true);
    if (!atomic_load(&ready)) abort();
}

struct handoff {
    atomic_flag flags[2];
    atomic_ullong ticket;
    atomic_uchar bits;
    unsigned checksum;
    int mode;
};

static bool take_turn(struct handoff *state, unsigned side, unsigned step)
{
    if (state->mode == 1)
        return !atomic_flag_test_and_set_explicit(&state->flags[side], memory_order_acquire);
    if (state->mode == 2) {
        unsigned long long expected = first_ticket + step;
        return atomic_compare_exchange_weak_explicit(&state->ticket, &expected, ULLONG_MAX,
                                                     memory_order_acquire, memory_order_relaxed);
    }
    unsigned char mask = (unsigned char)(1u << side);
    return (atomic_fetch_and_explicit(&state->bits, (unsigned char)~mask, memory_order_acquire) & mask) != 0;
}

static int exchange_turns(struct handoff *state, unsigned side)
{
    for (unsigned step = side; step < rounds; step += 2) {
        unsigned polls = 0;
        while (!take_turn(state, side, step))
            if (++polls == poll_limit) return -1;
        state->checksum = advance(state->checksum, step);
        if (state->mode == 1)
            atomic_flag_clear_explicit(&state->flags[1 - side], memory_order_release);
        else if (state->mode == 2)
            atomic_store_explicit(&state->ticket, first_ticket + step + 1, memory_order_release);
        else
            atomic_fetch_or_explicit(&state->bits, (unsigned char)(1u << (1 - side)), memory_order_release);
    }
    return 0;
}

static int worker(void *context)
{
    return exchange_turns(context, 1);
}

int integer_handoff(int mode, unsigned seed)
{
    if (mode == 0) {
        check_integer_types();
        for (unsigned step = 0; step < rounds; ++step) seed = advance(seed, step);
        return (int)seed;
    }
    struct handoff state = { .flags = { ATOMIC_FLAG_INIT, ATOMIC_FLAG_INIT },
                             .ticket = first_ticket, .bits = 1, .checksum = seed, .mode = mode };
    if (atomic_flag_test_and_set(&state.flags[1])) abort();
    thrd_t child;
    if (thrd_create(&child, worker, &state) != thrd_success) abort();
    int parent = exchange_turns(&state, 0), other;
    if (thrd_join(child, &other) != thrd_success || parent || other) return -1;
    return (int)state.checksum;
}
