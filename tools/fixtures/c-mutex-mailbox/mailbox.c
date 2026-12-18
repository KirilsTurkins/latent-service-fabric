#include "mailbox.h"
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <threads.h>

enum { rounds = 16, poll_limit = 65536 };

struct mailbox {
    union { pthread_mutex_t posix; mtx_t c11; } mutex;
    int use_c11;
    int stopped;
    unsigned step;
    unsigned value;
};

static _Thread_local int local_marker;

static void lock(struct mailbox *box)
{
    if (box->use_c11 ? mtx_lock(&box->mutex.c11) != thrd_success :
                       pthread_mutex_lock(&box->mutex.posix) != 0) abort();
}

static void unlock(struct mailbox *box)
{
    if (box->use_c11 ? mtx_unlock(&box->mutex.c11) != thrd_success :
                       pthread_mutex_unlock(&box->mutex.posix) != 0) abort();
}

static unsigned advance(unsigned value, unsigned step)
{
    return (3 * value + step + 1) % 65521;
}

static int exchange(struct mailbox *box, unsigned side)
{
    for (unsigned step = side; step < 2 * rounds; step += 2) {
        unsigned polls = 0;
        for (;;) {
            lock(box);
            if (box->stopped) {
                unlock(box);
                return -1;
            }
            if (box->step == step) {
                box->value = advance(box->value, step);
                ++box->step;
                unlock(box);
                break;
            }
            if (++polls == poll_limit) box->stopped = 1;
            unlock(box);
        }
    }
    return 0;
}

static int run_worker(void *arg)
{
    if (local_marker) abort();
    local_marker = 37;
    errno = EDOM;
    int result = exchange(arg, 1);
    if (local_marker != 37 || errno != EDOM) abort();
    return result;
}

static void *posix_worker(void *arg)
{
    return (void *)(intptr_t)run_worker(arg);
}

int mailbox_exchange(int api, unsigned seed)
{
    struct mailbox box = { .use_c11 = api == 2, .value = seed };
    if (box.use_c11 ? mtx_init(&box.mutex.c11, mtx_plain) != thrd_success :
                      pthread_mutex_init(&box.mutex.posix, NULL) != 0) return -2;
    local_marker = 19;
    errno = ERANGE;
    int status = 0;
    if (api == 0) {
        for (unsigned step = 0; step < 2 * rounds; ++step) {
            lock(&box);
            box.value = advance(box.value, step);
            ++box.step;
            unlock(&box);
        }
    } else {
        pthread_t posix;
        thrd_t c11;
        if (box.use_c11 ? thrd_create(&c11, run_worker, &box) != thrd_success :
                          pthread_create(&posix, NULL, posix_worker, &box) != 0) abort();
        int root_result = exchange(&box, 0);
        if (box.use_c11) {
            if (thrd_join(c11, &status) != thrd_success) abort();
        } else {
            void *worker_result;
            if (pthread_join(posix, &worker_result) != 0) abort();
            status = (int)(intptr_t)worker_result;
        }
        if (root_result != 0) status = root_result;
    }
    if (local_marker != 19 || errno != ERANGE) abort();
    if (box.use_c11) mtx_destroy(&box.mutex.c11);
    else if (pthread_mutex_destroy(&box.mutex.posix) != 0) abort();
    return status == 0 && box.step == 2 * rounds ? (int)box.value : -1;
}
