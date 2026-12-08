/* Invocation-local recurring callbacks in the transitive library. The caller
 * selects a schedule; the worker uses ordinary POSIX deadlines and joins. */
#define _POSIX_C_SOURCE 200809L
#include "mailbox.h"
#include <errno.h>
#include <pthread.h>
#include <stdlib.h>
#include <time.h>

struct periodic {
    pthread_mutex_t mutex;
    pthread_cond_t changed;
    int mode, ticks, armed, revision, stopped, checksum;
    void (*callback)(struct periodic *);
};

static void checked(int error) {
    if (error) abort();
}

static struct timespec after_ms(struct timespec point, long millis) {
    point.tv_nsec += millis * 1000000L;
    point.tv_sec += point.tv_nsec / 1000000000L;
    point.tv_nsec %= 1000000000L;
    return point;
}

static struct timespec monotonic_now(void) {
    struct timespec sample;
    if (clock_gettime(CLOCK_MONOTONIC, &sample)) abort();
    return sample;
}

static void record_tick(struct periodic *timer) {
    ++timer->ticks;
    timer->checksum = timer->checksum * 3 + timer->ticks;
}

static void *run_timer(void *argument) {
    struct periodic *timer = argument;
    checked(pthread_mutex_lock(&timer->mutex));
    struct timespec due = after_ms(monotonic_now(), 20);
    while (!timer->stopped) {
        int revision = timer->revision;
        timer->armed = 1;
        checked(pthread_cond_broadcast(&timer->changed));
        int result = pthread_cond_timedwait(&timer->changed, &timer->mutex, &due);
        timer->armed = 0;
        if (result != 0 && result != ETIMEDOUT) abort();
        if (timer->stopped) break;
        if (revision != timer->revision) {
            due = after_ms(monotonic_now(), 15);
            continue;
        }
        if (!result) continue;
        timer->callback(timer);
        if (timer->ticks == 3) break;
        /* The caller can cancel or restart an already armed second tick. */
        if (timer->mode && timer->ticks == 1) due = after_ms(monotonic_now(), 900);
        else due = after_ms(due, 20);
    }
    checked(pthread_mutex_unlock(&timer->mutex));
    return timer;
}

int periodic_callbacks(int mode) {
    struct periodic timer = { .mutex = PTHREAD_MUTEX_INITIALIZER, .mode = mode,
                              .callback = record_tick };
    pthread_condattr_t attributes;
    checked(pthread_condattr_init(&attributes));
    checked(pthread_condattr_setclock(&attributes, CLOCK_MONOTONIC));
    checked(pthread_cond_init(&timer.changed, &attributes));
    checked(pthread_condattr_destroy(&attributes));
    pthread_t worker;
    checked(pthread_create(&worker, NULL, run_timer, &timer));
    if (mode) {
        checked(pthread_mutex_lock(&timer.mutex));
        while (!timer.ticks || !timer.armed)
            checked(pthread_cond_wait(&timer.changed, &timer.mutex));
        if (timer.ticks != 1) abort();
        if (mode == 1) timer.stopped = 1;
        else ++timer.revision;
        checked(pthread_cond_broadcast(&timer.changed));
        checked(pthread_mutex_unlock(&timer.mutex));
    }
    void *result = NULL;
    checked(pthread_join(worker, &result));
    checked(pthread_cond_destroy(&timer.changed));
    checked(pthread_mutex_destroy(&timer.mutex));
    if (result != &timer || timer.ticks != (mode == 1 ? 1 : 3)) abort();
    return timer.checksum;
}
