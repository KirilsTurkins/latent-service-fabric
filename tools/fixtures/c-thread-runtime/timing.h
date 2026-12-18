/* Ordinary pthread/C11 calls. The declared observe API supplies actual owner
 * witnesses; no private continuation or thread-runtime intrinsic is called. */
#include <time.h>
#include <sys/select.h>
#include <semaphore.h>
#include <unistd.h>

static union { pthread_mutex_t pthread; mtx_t c11; } timed_gate;
static union { pthread_cond_t pthread; cnd_t c11; } timed_condition;
static unsigned timed_c11, timed_kind, timed_children_count;
enum timed_sleep_api { ORDINARY_SLEEP, SELECT_SLEEP, RELATIVE_CLOCK_SLEEP, ABSOLUTE_CLOCK_SLEEP };
static enum timed_sleep_api timed_sleep_api;
static bool timed_semaphore, timed_semaphore_notify;
static sem_t timed_permits;
enum timed_rw_mode { RW_NONE, RW_SHARED, RW_WRITER, RW_READ_TIMEOUT, RW_WRITE_TIMEOUT, RW_MIXED_EXPIRY };
static enum timed_rw_mode timed_rw;
static pthread_rwlock_t timed_rwlock;
#define timed_sibling fixture_counter_read(2)
#define timed_completed fixture_counter_read(3)
static latent_runtime_activation_observation_t timed_snapshot;

static struct timespec timed_deadline(clockid_t clock, long millis) {
    struct timespec value; require(clock_gettime(clock, &value) == 0);
    value.tv_sec += millis / 1000;
    value.tv_nsec += (millis % 1000) * 1000000L;
    value.tv_sec += value.tv_nsec / 1000000000L;
    value.tv_nsec %= 1000000000L; return value;
}
static int timed_compare(struct timespec a, struct timespec b) {
    return a.tv_sec > b.tv_sec || (a.tv_sec == b.tv_sec && a.tv_nsec >= b.tv_nsec);
}
static void timed_lock(void) {
    if (timed_c11) require(mtx_lock(&timed_gate.c11) == thrd_success);
    else require(pthread_mutex_lock(&timed_gate.pthread) == 0);
}
static void timed_unlock(void) {
    if (timed_c11) require(mtx_unlock(&timed_gate.c11) == thrd_success);
    else require(pthread_mutex_unlock(&timed_gate.pthread) == 0);
}
static void timed_pause(long millis) {
    struct timespec value = {millis / 1000, (millis % 1000) * 1000000L};
    struct timespec remaining = {91, 92};
    if (timed_c11) require(thrd_sleep(&value, &remaining) == 0);
    else require(nanosleep(&value, &remaining) == 0);
    require(remaining.tv_sec == 0 && remaining.tv_nsec == 0);
}
static void timed_observe(void) {
    latent_runtime_activation_error_t error = 255;
    for (unsigned attempt = 0; attempt < 32; ++attempt) {
        require(latent_runtime_activation_observe(&timed_snapshot, &error));
        require(timed_snapshot.tasks == timed_children_count + 1 && timed_snapshot.results == timed_children_count);
        require(timed_snapshot.native_owners == 2 + 2 * timed_children_count);
        require(timed_snapshot.native_memory_bytes > 0 && timed_snapshot.stale_wakes == 0);
        if (timed_snapshot.timers >= (timed_kind == 5 ? 2u : 1u)
                && timed_snapshot.waits >= timed_children_count
                && timed_snapshot.parked_tasks >= timed_children_count) return;
        /* Admission and clock imports can await before queue publication.
         * An ordinary bounded sleep lets that eligible sibling finish its
         * registration; no scheduling-order assumption fabricates readiness. */
        timed_pause(1);
    }
    __builtin_trap();
}


/* Only the blocked child's operation can own this timer. The observer yields
 * while the root is joining that child. */
static void timed_observe_single_timer(void) {
    latent_runtime_activation_error_t error = 255;
    for (unsigned attempt = 0; attempt < 256; ++attempt) {
        require(latent_runtime_activation_observe(&timed_snapshot, &error));
        require(timed_snapshot.tasks == 3 && timed_snapshot.results == 2);
        require(timed_snapshot.native_owners == 6 && timed_snapshot.native_memory_bytes > 0);
        require(timed_snapshot.stale_wakes == 0 && timed_snapshot.timers <= 1);
        unsigned phase = timed_completed;
        require(phase <= 1);
        if (phase == 1 && timed_snapshot.timers == 1 && timed_snapshot.waits >= 2
                && timed_snapshot.parked_tasks >= 2) return;
        thrd_yield();
    }
    __builtin_trap();
}

static void timed_semaphore_worker(unsigned slot) {
    if (slot == 0) {
        struct timespec deadline = timed_deadline(CLOCK_REALTIME, timed_semaphore_notify ? 1800 : 350);
        fixture_counter_set(3, 1);
        int status = sem_timedwait(&timed_permits, &deadline);
        if (timed_semaphore_notify) {
            require(status == 0 && errno == 37);
        } else {
            struct timespec now;
            require(status == -1 && errno == ETIMEDOUT);
            errno = 37;
            require(clock_gettime(CLOCK_REALTIME, &now) == 0 && timed_compare(now, deadline));
        }
        require(timed_sibling == 1 && timed_completed == 2);
    } else {
        timed_observe_single_timer();
        fixture_counter_set(2, 1);
        fixture_counter_set(3, 2);
        if (timed_semaphore_notify) require(sem_post(&timed_permits) == 0);
    }
}

static void timed_observe_two_rw_waiters(void) {
    latent_runtime_activation_error_t error = 255;
    for (unsigned attempt = 0; attempt < 512; ++attempt) {
        require(latent_runtime_activation_observe(&timed_snapshot, &error));
        require(timed_snapshot.tasks == 4 && timed_snapshot.results == 3 &&
                timed_snapshot.native_owners == 8 && timed_snapshot.native_memory_bytes > 0 &&
                timed_snapshot.stale_wakes == 0 && timed_snapshot.timers <= 2);
        if (timed_snapshot.timers == 2 && timed_snapshot.waits >= 3 &&
                timed_snapshot.parked_tasks == 3) {
            fixture_counter_set(2, 1);
            return;
        }
        thrd_yield();
    }
    __builtin_trap();
}

static void timed_rwlock_worker(unsigned slot) {
    if (timed_rw == RW_SHARED || timed_rw == RW_MIXED_EXPIRY) {
        if (slot == 2) {
            timed_observe_two_rw_waiters();
            return;
        }
        struct timespec deadline = timed_deadline(CLOCK_REALTIME,
            timed_rw == RW_MIXED_EXPIRY && slot == 0 ? 600 : 2400);
        if (timed_rw == RW_SHARED) {
            require(pthread_rwlock_timedrdlock(&timed_rwlock, &deadline) == 0 && errno == 37);
            fixture_counter_add(3);
            /* Both readers must own the lock before either can release it. */
            while (timed_completed != 2) thrd_yield();
        } else if (slot == 0) {
            struct timespec now;
            require(pthread_rwlock_timedrdlock(&timed_rwlock, &deadline) == ETIMEDOUT && errno == 37);
            require(clock_gettime(CLOCK_REALTIME, &now) == 0 && timed_compare(now, deadline));
            require(timed_sibling == 1 && timed_completed == 0);
            fixture_counter_set(3, 1);
            return;
        } else {
            require(pthread_rwlock_timedwrlock(&timed_rwlock, &deadline) == 0 && errno == 37);
            require(timed_completed == 1);
            fixture_counter_set(3, 2);
        }
        require(pthread_rwlock_unlock(&timed_rwlock) == 0);
        return;
    }
    if (slot == 0) {
        bool reader = timed_rw == RW_READ_TIMEOUT;
        struct timespec deadline = timed_deadline(CLOCK_REALTIME, timed_rw == RW_WRITER ? 1800 : 350);
        fixture_counter_set(3, 1);
        int status = reader ? pthread_rwlock_timedrdlock(&timed_rwlock, &deadline)
                            : pthread_rwlock_timedwrlock(&timed_rwlock, &deadline);
        require(errno == 37 && timed_completed == 2 && timed_sibling == 1);
        if (timed_rw == RW_WRITER) {
            require(status == 0 && pthread_rwlock_tryrdlock(&timed_rwlock) == EBUSY);
            require(pthread_rwlock_unlock(&timed_rwlock) == 0);
        } else {
            struct timespec now;
            require(status == ETIMEDOUT && clock_gettime(CLOCK_REALTIME, &now) == 0 &&
                    timed_compare(now, deadline));
        }
    } else {
        timed_observe_single_timer();
        fixture_counter_set(2, 1);
        fixture_counter_set(3, 2);
    }
}

static void *timed_worker(void *opaque) {
    struct argument *argument = opaque;
    volatile unsigned frame = 0x7194;
    require(local == 7 && (uintptr_t)&frame != root_stack_address);
    require(pthread_equal(pthread_self(), argument->identity));
    require(!pthread_equal(pthread_self(), root_id) && pthread_getspecific(key) == NULL);
    local += argument->slot + 1; errno = argument->api == 1 ? 37 : 41;
    require(pthread_setspecific(key, (void *)(uintptr_t)1) == 0); FIXTURE_ENTER();
    if (timed_rw != RW_NONE) {
        timed_rwlock_worker(argument->slot);
    } else if (timed_semaphore) {
        timed_semaphore_worker(argument->slot);
    } else if (timed_kind == 0) { /* Sleep or select parks one child while its sibling runs. */
        if (argument->slot == 0) {
            if (timed_sleep_api != ORDINARY_SLEEP) {
                struct timespec deadline = timed_deadline(CLOCK_MONOTONIC, 200), after;
                fixture_counter_set(3, 1);
                if (timed_sleep_api == SELECT_SLEEP) {
                    struct timeval duration = {.tv_sec = 0, .tv_usec = 200000};
                    require(select(0, NULL, NULL, NULL, &duration) == 0);
                } else {
                    const struct timespec duration = {0, 200000000L};
                    struct timespec remaining = {17, 23};
                    bool absolute = timed_sleep_api == ABSOLUTE_CLOCK_SLEEP;
                    require(clock_nanosleep(CLOCK_MONOTONIC, absolute ? TIMER_ABSTIME : 0,
                                            absolute ? &deadline : &duration, &remaining) == 0);
                    require(errno == 37 && remaining.tv_sec == 17 && remaining.tv_nsec == 23);
                }
                require(clock_gettime(CLOCK_MONOTONIC, &after) == 0 && timed_compare(after, deadline));
                require(timed_completed == 2);
            } else timed_pause(200);
            require(timed_sibling == 1);
        } else {
            if (timed_sleep_api != ORDINARY_SLEEP) timed_observe_single_timer(); else timed_observe();
            fixture_counter_set(2, 1);
            if (timed_sleep_api != ORDINARY_SLEEP) fixture_counter_set(3, 2);
        }
    } else if (timed_kind == 1) { /* Root holds mutex throughout timeout. */
        if (argument->slot == 0) {
            struct timespec deadline = timed_deadline(CLOCK_REALTIME, 200), now;
            if (timed_c11) require(mtx_timedlock(&timed_gate.c11, &deadline) == thrd_timedout);
            else require(pthread_mutex_timedlock(&timed_gate.pthread, &deadline) == ETIMEDOUT);
            require(clock_gettime(CLOCK_REALTIME, &now) == 0 && timed_compare(now, deadline));
            require(timed_sibling == 1); fixture_counter_add(3);
        } else { timed_observe(); fixture_counter_set(2, 1); }
    } else if (timed_kind == 2) { /* Mutex handoff closes the waiter's Timer. */
        if (argument->slot == 0) {
            timed_lock(); timed_pause(200); timed_observe();
            fixture_counter_set(2, 1); timed_unlock();
        } else {
            struct timespec deadline = timed_deadline(CLOCK_REALTIME, 1000);
            if (timed_c11) require(mtx_timedlock(&timed_gate.c11, &deadline) == thrd_success);
            else require(pthread_mutex_timedlock(&timed_gate.pthread, &deadline) == 0);
            require(timed_sibling == 1); fixture_counter_add(3); timed_unlock();
        }
    } else if (timed_kind == 5) { /* Two timed consumers and a broadcaster. */
        if (argument->slot < 2) {
            timed_lock(); struct timespec deadline = timed_deadline(CLOCK_REALTIME, 1000);
            if (timed_c11) require(cnd_timedwait(&timed_condition.c11, &timed_gate.c11, &deadline) == thrd_success);
            else require(pthread_cond_timedwait(&timed_condition.pthread, &timed_gate.pthread, &deadline) == 0);
            require(timed_sibling == 1); fixture_counter_add(3); timed_unlock();
        } else {
            timed_observe(); timed_lock();
            if (timed_c11) require(cnd_broadcast(&timed_condition.c11) == thrd_success);
            else require(pthread_cond_broadcast(&timed_condition.pthread) == 0);
            timed_pause(200); require(timed_completed == 0);
            fixture_counter_set(2, 1); timed_unlock();
        }
    } else { /* Condition notification/expiry must reacquire the SAME mutex. */
        if (argument->slot == 0) {
            timed_lock();
            struct timespec deadline = timed_deadline(CLOCK_REALTIME, timed_kind == 3 ? 1000 : 200);
            int code = timed_c11 ? cnd_timedwait(&timed_condition.c11, &timed_gate.c11, &deadline)
                : pthread_cond_timedwait(&timed_condition.pthread, &timed_gate.pthread, &deadline);
            require(code == (timed_kind == 3 ? (timed_c11 ? thrd_success : 0)
                : (timed_c11 ? thrd_timedout : ETIMEDOUT)));
            require(timed_sibling == 1); fixture_counter_add(3);
            /* Only the owner can unlock; returning unlocked must fail here. */
            timed_unlock();
        } else {
            timed_observe(); timed_lock();
            if (timed_kind == 3) {
                if (timed_c11) require(cnd_signal(&timed_condition.c11) == thrd_success);
                else require(pthread_cond_signal(&timed_condition.pthread) == 0);
            }
            /* Keep the mutex through signal and timeout. The consumer must
             * remain blocked until actual reacquisition becomes possible. */
            timed_pause(timed_kind == 3 ? 200 : 400);
            require(timed_completed == 0); fixture_counter_set(2, 1); timed_unlock();
        }
    }
    require(frame == 0x7194 && local == 8 + argument->slot);
    require(errno == (argument->api == 1 ? 37 : 41));
    return (void *)(uintptr_t)(local + (unsigned)errno);
}
static int timed_c11_worker(void *opaque) { return (int)(uintptr_t)timed_worker(opaque); }

/* Keep the child unfinished during the first join. The fixture barrier uses
 * normal public primitives and the runtime owns the child's final C/TLS exit. */
static void *join_ready_worker(void *unused) {
    (void)unused;
    require(local == 7 && pthread_getspecific(key) == NULL);
    local = 8; errno = 37;
    require(pthread_setspecific(key, (void *)(uintptr_t)1) == 0);
    while (!fixture_counter_read(2)) thrd_yield();
    return (void *)(uintptr_t)42;
}

static int join_ready_c11_worker(void *unused) {
    return (int)(uintptr_t)join_ready_worker(unused);
}

static bool join_ready_under_pressure(probe_string_t *input, probe_string_t *result, bool c11) {
    latent_runtime_activation_token_t waits[16];
    latent_runtime_activation_observation_t pending, joined, released;
    latent_runtime_activation_error_t error = 255;
    for (unsigned i = 0; i < 16; ++i) {
        require(latent_runtime_activation_register(LATENT_RUNTIME_ACTIVATION_OWNER_KIND_WAIT,
            NULL, &waits[i], &error));
    }

    thrd_t c_child = {0};
    pthread_t p_child = {0};
    int c_result = -1;
    void *p_result = (void *)(uintptr_t)1;
    if (c11) {
        require(thrd_create(&c_child, join_ready_c11_worker, NULL) == thrd_success);
        require(thrd_join(c_child, &c_result) == thrd_error && c_result == -1);
    } else {
        require(pthread_create(&p_child, NULL, join_ready_worker, NULL) == 0);
        require(pthread_join(p_child, &p_result) == EAGAIN && p_result == (void *)(uintptr_t)1);
    }
    require(errno == 23 && destructed == 0);
    require(latent_runtime_activation_observe(&pending, &error));
    require(pending.waits == 16 && pending.tasks == 2 && pending.results == 1
        && pending.parked_tasks == 0 && pending.admission_failures > 0);

    fixture_counter_set(2, 1);
    unsigned attempts = 0;
    for (;;) {
        require(++attempts <= 32);
        thrd_yield();
        if (c11) {
            int status = thrd_join(c_child, &c_result);
            if (status == thrd_success) { require(c_result == 42); break; }
            require(status == thrd_error && c_result == -1);
        } else {
            int status = pthread_join(p_child, &p_result);
            if (status == 0) { require(p_result == (void *)(uintptr_t)42); break; }
            require(status == EAGAIN && p_result == (void *)(uintptr_t)1);
        }
    }
    require(errno == 23 && destructed == 1 && local == 70);
    if (c11) {
        c_result = -1;
        require(thrd_join(c_child, &c_result) == thrd_error && c_result == -1);
    } else {
        p_result = (void *)(uintptr_t)1;
        require(pthread_join(p_child, &p_result) == EINVAL && p_result == (void *)(uintptr_t)1);
    }
    require(errno == 23 && pthread_getspecific(key) == (void *)(uintptr_t)77);
    require(pthread_setspecific(key, NULL) == 0 && pthread_key_delete(key) == 0);
    require(latent_runtime_activation_observe(&joined, &error));
    require(joined.waits == pending.waits && joined.tasks == 1 && joined.results == 0);
    for (unsigned i = 0; i < 16; ++i) require(latent_runtime_activation_settle(&waits[i], &error));
    require(latent_runtime_activation_observe(&released, &error) && released.waits == 0);

    char output[128], *cursor = output;
    memcpy(cursor, input->ptr, input->len); cursor += input->len; *cursor++ = ':';
    number(&cursor, pending.waits); *cursor++ = ':'; number(&cursor, joined.waits); *cursor++ = ':';
    number(&cursor, released.waits); *cursor++ = ':'; number(&cursor, destructed); *cursor = 0;
    probe_string_dup(result, output); probe_string_free(input); return true;
}

static unsigned timed_validation(void) {
    struct timespec zero = {0}, bad = {0, 1000000000L}, remaining = {91, 92};
    latent_runtime_activation_observation_t before, after;
    latent_runtime_activation_error_t error = 255;
    if (!latent_runtime_activation_observe(&before, &error)) return 2;
    if (!(nanosleep(&zero, &remaining) == 0 && errno == 23)) return 3;
    if (!(remaining.tv_sec == 0 && remaining.tv_nsec == 0)) return 4;
    remaining = (struct timespec){91, 92};
    if (!(nanosleep(&bad, &remaining) == -1 && errno == EINVAL)) return 5;
    if (!(remaining.tv_sec == 91 && remaining.tv_nsec == 92)) return 6; errno = 23;
    if (!(thrd_sleep(&bad, &remaining) == -2 && errno == 23)) return 7;
    if (!(remaining.tv_sec == 91 && remaining.tv_nsec == 92)) return 8;
    if (!(thrd_sleep(&zero, &remaining) == 0 && errno == 23)) return 9;
    if (!(remaining.tv_sec == 0 && remaining.tv_nsec == 0)) return 10;
    if (!(latent_runtime_activation_observe(&after, &error))) return 11;
    if (!(before.tasks == after.tasks && before.waits == after.waits && before.timers == after.timers)) return 12;
    if (!(before.results == after.results && before.native_owners == after.native_owners)) return 13;
    if (before.executors != after.executors || before.queued_work != after.queued_work
            || before.parked_tasks != after.parked_tasks || before.admission_failures != after.admission_failures) return 14;
    /* The host can retain another physical stack even between two observe
     * replies alone. All seven original logical buckets stay equal here.
     * Each invocation must also retire its actual native memory at the node. */
    if (!before.native_memory_bytes || !after.native_memory_bytes
            || before.native_memory_bytes > 32u * 1024u * 1024u
            || after.native_memory_bytes > 32u * 1024u * 1024u) return 15;
    /* This real provider call can retain native transport memory after its
     * reply. Run it outside the measurement of the local zero/invalid waits. */
    unsigned char entropy[8];
    if (!(getentropy(entropy, sizeof(entropy)) == 0 && errno == 23)) return 1;
    return 0;
}

static bool timed_children(probe_string_t *input, probe_string_t *result, probe_string_t *error) {
    if (mode(input, "timed-join-ready-pthread")) return join_ready_under_pressure(input, result, false);
    if (mode(input, "timed-join-ready-c11")) return join_ready_under_pressure(input, result, true);
    timed_rw = mode(input, "timed-rwlock-shared-handoff") ? RW_SHARED
        : mode(input, "timed-rwlock-writer-handoff") ? RW_WRITER
        : mode(input, "timed-rwlock-read-timeout") ? RW_READ_TIMEOUT
        : mode(input, "timed-rwlock-write-timeout") ? RW_WRITE_TIMEOUT
        : mode(input, "timed-rwlock-expiry-before-writer") ? RW_MIXED_EXPIRY : RW_NONE;
    timed_semaphore_notify = mode(input, "timed-semaphore-post");
    timed_semaphore = timed_semaphore_notify || mode(input, "timed-semaphore-timeout");
    timed_sleep_api = mode(input, "timed-select") ? SELECT_SLEEP
        : mode(input, "timed-clock-relative") ? RELATIVE_CLOCK_SLEEP
        : mode(input, "timed-clock-absolute") ? ABSOLUTE_CLOCK_SLEEP : ORDINARY_SLEEP;
    timed_c11 = mode(input, "timed-sleep-c11") || mode(input, "timed-mutex-timeout-c11")
        || mode(input, "timed-mutex-notify-c11") || mode(input, "timed-condition-notify-c11")
        || mode(input, "timed-condition-timeout-c11") || mode(input, "timed-condition-broadcast-c11");
    timed_kind = timed_sleep_api != ORDINARY_SLEEP || timed_semaphore || timed_rw != RW_NONE || mode(input, "timed-sleep") || mode(input, "timed-sleep-c11") ? 0
        : mode(input, "timed-mutex-timeout") || mode(input, "timed-mutex-timeout-c11") ? 1
        : mode(input, "timed-mutex-notify") || mode(input, "timed-mutex-notify-c11") ? 2
        : mode(input, "timed-condition-notify") || mode(input, "timed-condition-notify-c11") ? 3
        : mode(input, "timed-condition-broadcast") || mode(input, "timed-condition-broadcast-c11") ? 5 : 4;
    timed_children_count = timed_kind == 5 || timed_rw == RW_SHARED || timed_rw == RW_MIXED_EXPIRY ? 3 : 2;
    if (timed_rw != RW_NONE) {
        const struct timespec invalid = {0, 1000000000L}, expired = {0, 0};
        require(pthread_rwlock_init(&timed_rwlock, NULL) == 0);
        require(pthread_rwlock_timedwrlock(&timed_rwlock, &invalid) == 0);
        require(pthread_rwlock_unlock(&timed_rwlock) == 0);
        require(pthread_rwlock_timedrdlock(&timed_rwlock, &invalid) == 0);
        require(pthread_rwlock_timedwrlock(&timed_rwlock, &invalid) == EINVAL);
        require(pthread_rwlock_timedwrlock(&timed_rwlock, &expired) == ETIMEDOUT);
        require(pthread_rwlock_unlock(&timed_rwlock) == 0 && errno == 23);
    }
    if (timed_semaphore) {
        const struct timespec invalid = {0, 1000000000L}, expired = {0, 0};
        require(sem_init(&timed_permits, 0, 1) == 0);
        require(sem_timedwait(&timed_permits, &invalid) == 0 && errno == 23);
        require(sem_timedwait(&timed_permits, &invalid) == -1 && errno == EINVAL);
        require(sem_timedwait(&timed_permits, &expired) == -1 && errno == ETIMEDOUT);
        errno = 23;
    }
    unsigned failure = timed_validation();
    if (failure) {
        unsigned failure_errno = (unsigned)errno;
        require(pthread_setspecific(key, NULL) == 0 && pthread_key_delete(key) == 0);
        char output[96], *cursor = output;
        memcpy(cursor, "timed-validation:", 17); cursor += 17;
        number(&cursor, failure); *cursor++ = ':'; number(&cursor, failure_errno); *cursor = 0;
        probe_string_dup(error, output); probe_string_free(input); return false;
    }
    if (timed_c11) {
        require(mtx_init(&timed_gate.c11, mtx_timed) == thrd_success);
        require(cnd_init(&timed_condition.c11) == thrd_success);
    } else {
        require(pthread_mutex_init(&timed_gate.pthread, NULL) == 0);
        require(pthread_cond_init(&timed_condition.pthread, NULL) == 0);
    }
    if (timed_kind == 1) timed_lock();
    if (timed_rw == RW_SHARED || timed_rw == RW_READ_TIMEOUT || timed_rw == RW_MIXED_EXPIRY)
        require(pthread_rwlock_wrlock(&timed_rwlock) == 0);
    if (timed_rw == RW_WRITER || timed_rw == RW_WRITE_TIMEOUT)
        require(pthread_rwlock_rdlock(&timed_rwlock) == 0);
    for (unsigned slot = 0; slot < timed_children_count; ++slot) {
        struct argument *argument = &arguments[slot]; argument->slot = slot;
        argument->api = timed_c11 ? 2 : 1;
        if (timed_c11) {
            thrd_t child; require(thrd_create(&child, timed_c11_worker, argument) == thrd_success);
            argument->identity = (pthread_t)child;
        } else require(pthread_create(&argument->identity, NULL, timed_worker, argument) == 0);
        require(entered == 0 && errno == 23);
    }
    /* Handoff mode must join the waiter, leaving the holder independently
     * eligible. All other modes first join the actual timed consumer. */
    if (timed_rw == RW_MIXED_EXPIRY) {
        join_pthread(0);
        join_pthread(2);
        require(timed_completed == 1 && pthread_rwlock_unlock(&timed_rwlock) == 0);
        join_pthread(1);
    } else if (timed_rw == RW_SHARED || timed_rw == RW_WRITER) {
        unsigned observer = timed_rw == RW_SHARED ? 2 : 1;
        join_pthread(observer);
        require(timed_sibling == 1 && pthread_rwlock_unlock(&timed_rwlock) == 0);
        join_pthread(0);
        if (timed_rw == RW_SHARED) join_pthread(1);
    } else {
        unsigned first = timed_kind == 2 ? 1 : 0;
        if (timed_c11) { join_c11(first); join_c11(1 - first); }
        else { join_pthread(first); join_pthread(1 - first); }
        if (timed_children_count == 3) {
            if (timed_c11) join_c11(2); else join_pthread(2);
        }
        if (timed_rw != RW_NONE) require(pthread_rwlock_unlock(&timed_rwlock) == 0);
    }
    if (timed_rw != RW_NONE) {
        require(pthread_rwlock_trywrlock(&timed_rwlock) == 0);
        require(pthread_rwlock_unlock(&timed_rwlock) == 0 && pthread_rwlock_destroy(&timed_rwlock) == 0);
    }
    if (timed_kind == 1) timed_unlock();
    require(entered == timed_children_count && destructed == timed_children_count && timed_sibling == 1);
    if (timed_semaphore) {
        int value = -1;
        require(sem_getvalue(&timed_permits, &value) == 0 && value == 0);
        require(sem_post(&timed_permits) == 0 && sem_trywait(&timed_permits) == 0);
        require(sem_trywait(&timed_permits) == -1 && errno == EAGAIN);
        require(sem_destroy(&timed_permits) == 0);
        errno = 23;
    }
    require(timed_completed == (timed_sleep_api != ORDINARY_SLEEP || timed_semaphore || timed_rw != RW_NONE ? 2u : timed_kind == 0 ? 0u : timed_kind == 5 ? 2u : 1u));
    if (timed_c11) { mtx_destroy(&timed_gate.c11); cnd_destroy(&timed_condition.c11); }
    else {
        require(pthread_mutex_destroy(&timed_gate.pthread) == 0);
        require(pthread_cond_destroy(&timed_condition.pthread) == 0);
    }
    require(local == 70 && errno == 23 && pthread_getspecific(key) == (void *)(uintptr_t)77);
    require(pthread_setspecific(key, NULL) == 0 && pthread_key_delete(key) == 0);
    char output[160], *cursor = output;
    memcpy(cursor, "timed:", 6); cursor += 6;
    memcpy(cursor, input->ptr, input->len); cursor += input->len; *cursor++ = ':';
    number(&cursor, timed_snapshot.timers); *cursor++ = ':';
    number(&cursor, timed_snapshot.waits); *cursor++ = ':';
    number(&cursor, timed_snapshot.parked_tasks); *cursor++ = ':';
    number(&cursor, timed_snapshot.native_memory_bytes); *cursor = 0;
    probe_string_dup(result, output); probe_string_free(input); return true;
}
