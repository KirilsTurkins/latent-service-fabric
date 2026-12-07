#define _POSIX_C_SOURCE 200809L
#include "mailbox.h"
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdlib.h>
#include <threads.h>

enum operation { posix_mutex, c11_mutex, read_lock, write_lock, semaphore, spin_poll, spin_block };

struct handoff {
    enum operation operation;
    union { pthread_mutex_t posix; mtx_t c11; pthread_rwlock_t rw; sem_t permit; pthread_spinlock_t spin; } object;
    sem_t ready, release;
    unsigned checksum;
};

static void initialize(struct handoff *h)
{
    switch (h->operation) {
    case posix_mutex: if (pthread_mutex_init(&h->object.posix, NULL)) abort(); break;
    case c11_mutex: if (mtx_init(&h->object.c11, mtx_plain) != thrd_success) abort(); break;
    case read_lock: case write_lock: if (pthread_rwlock_init(&h->object.rw, NULL)) abort(); break;
    case semaphore: if (sem_init(&h->object.permit, 0, 0)) abort(); break;
    case spin_poll: case spin_block: if (pthread_spin_init(&h->object.spin, PTHREAD_PROCESS_PRIVATE)) abort(); break;
    }
}

static void release_object(struct handoff *h)
{
    switch (h->operation) {
    case posix_mutex: if (pthread_mutex_unlock(&h->object.posix)) abort(); break;
    case c11_mutex: if (mtx_unlock(&h->object.c11) != thrd_success) abort(); break;
    case read_lock: case write_lock: if (pthread_rwlock_unlock(&h->object.rw)) abort(); break;
    case semaphore: if (sem_post(&h->object.permit)) abort(); break;
    case spin_poll: case spin_block: if (pthread_spin_unlock(&h->object.spin)) abort(); break;
    }
}

static void *publish(void *argument)
{
    struct handoff *h = argument;
    switch (h->operation) {
    case posix_mutex: if (pthread_mutex_lock(&h->object.posix)) abort(); break;
    case c11_mutex: if (mtx_lock(&h->object.c11) != thrd_success) abort(); break;
    case read_lock: if (pthread_rwlock_wrlock(&h->object.rw)) abort(); break;
    case write_lock: if (pthread_rwlock_rdlock(&h->object.rw)) abort(); break;
    case semaphore: break;
    case spin_poll: case spin_block: if (pthread_spin_lock(&h->object.spin)) abort(); break;
    }
    if (sem_post(&h->ready) || sem_wait(&h->release)) abort();
    for (unsigned step = 0; step < 32; ++step) {
        h->checksum = (3 * h->checksum + step + 1) % 65521;
    }
    release_object(h);
    return NULL;
}

static int try_once(struct handoff *h)
{
    int result;
    switch (h->operation) {
    case posix_mutex: result = pthread_mutex_trylock(&h->object.posix); break;
    case c11_mutex:
        result = mtx_trylock(&h->object.c11);
        if (result == thrd_busy) return EBUSY;
        return result == thrd_success ? 0 : EINVAL;
    case read_lock: result = pthread_rwlock_tryrdlock(&h->object.rw); break;
    case write_lock: result = pthread_rwlock_trywrlock(&h->object.rw); break;
    case spin_poll: case spin_block: result = pthread_spin_trylock(&h->object.spin); break;
    case semaphore:
        if (!sem_trywait(&h->object.permit)) return 0;
        return errno == EAGAIN ? EBUSY : errno;
    default: abort();
    }
    if (errno != ERANGE) abort();
    return result;
}

int polling_handoff(int operation, unsigned seed)
{
    struct handoff h = { .operation = (enum operation)operation, .checksum = seed };
    pthread_t worker;
    initialize(&h);
    if (sem_init(&h.ready, 0, 0) || sem_init(&h.release, 0, 0)
            || pthread_create(&worker, NULL, publish, &h) || sem_wait(&h.ready)) abort();
    errno = ERANGE;
    if (try_once(&h) != EBUSY || sem_post(&h.release)) abort();
    int result = h.operation == spin_block ? pthread_spin_lock(&h.object.spin) : EBUSY;
    for (unsigned i = 0; i < 65536 && result == EBUSY; ++i) {
        result = try_once(&h);
    }
    if (!result && h.operation != semaphore) release_object(&h);
    if (pthread_join(worker, NULL) || sem_destroy(&h.ready) || sem_destroy(&h.release)) abort();
    switch (h.operation) {
    case posix_mutex: if (pthread_mutex_destroy(&h.object.posix)) abort(); break;
    case c11_mutex: mtx_destroy(&h.object.c11); break;
    case read_lock: case write_lock: if (pthread_rwlock_destroy(&h.object.rw)) abort(); break;
    case semaphore: if (sem_destroy(&h.object.permit)) abort(); break;
    case spin_poll: case spin_block: if (pthread_spin_destroy(&h.object.spin)) abort(); break;
    }
    return result ? -1 : (int)h.checksum;
}
