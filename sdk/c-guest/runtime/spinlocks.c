/* Included by the cooperative PAL. The one-word public lock contains the
 * current context identity. A contended caller keeps its admitted Wait and
 * queue link on its own charged stack. Only parked callers occupy the queue.
 */
_Static_assert(sizeof(pthread_spinlock_t)==sizeof(uint32_t), "pinned pthread spin lock layout");
struct spin_wait {
    struct sync_wait wait;
    pthread_spinlock_t *lock;
    struct spin_wait *next;
};
static struct spin_wait *spin_waiters;

int pthread_spin_init(pthread_spinlock_t *lock,int shared) {
    if (lock==NULL) return EINVAL;
    if (shared==PTHREAD_PROCESS_SHARED) return ENOTSUP;
    if (shared!=PTHREAD_PROCESS_PRIVATE) return EINVAL;
    *lock=0;
    return 0;
}

int pthread_spin_destroy(pthread_spinlock_t *lock) {
    if (lock==NULL || *lock==-1) return EINVAL;
    if (*lock!=0) return EBUSY;
    *lock=-1;
    return 0;
}

static int spin_try(pthread_spinlock_t *lock) {
    if (lock==NULL || *lock==-1) return EINVAL;
    if (*lock!=0) return EBUSY;
    *lock=(int)sync_identity();
    __atomic_signal_fence(__ATOMIC_ACQUIRE);
    return 0;
}

int pthread_spin_trylock(pthread_spinlock_t *lock) {
    int saved=errno;
    int result=sync_public_try(spin_try(lock),EBUSY);
    errno=saved;
    return result;
}

static int spin_acquire(pthread_spinlock_t *lock) {
    int result=spin_try(lock);
    if (result!=EBUSY) return result;
    if ((uint32_t)*lock==sync_identity()) return EDEADLK;
    struct spin_wait node={.lock=lock};
    result=sync_begin(&node.wait);
    if (result) return result;
    /* Registration may run the owner. Recheck before publishing the waiter. */
    result=spin_try(lock);
    if (result==EBUSY) {
        struct spin_wait **tail=&spin_waiters;
        while (*tail!=NULL) tail=&(*tail)->next;
        node.wait.linked=1;
        *tail=&node;
        sync_await(&node.wait);
        require(node.wait.notified && !node.wait.linked && (uint32_t)*lock==sync_identity());
        __atomic_signal_fence(__ATOMIC_ACQUIRE);
        result=0;
    }
    sync_end(&node.wait);
    return result;
}

int pthread_spin_lock(pthread_spinlock_t *lock) {
    int saved=errno;
    int result=spin_acquire(lock);
    errno=saved;
    return result;
}

int pthread_spin_unlock(pthread_spinlock_t *lock) {
    if (lock==NULL || *lock==-1) return EINVAL;
    if ((uint32_t)*lock!=sync_identity()) return EPERM;
    int saved=errno;
    struct spin_wait **link=&spin_waiters;
    while (*link!=NULL && (*link)->lock!=lock) link=&(*link)->next;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    struct spin_wait *next=*link;
    if (next==NULL) {
        *lock=0;
    } else {
        *link=next->next;
        next->wait.linked=0;
        *lock=(int)(uintptr_t)next->wait.thread;
        sync_notify(&next->wait);
    }
    sync_scheduling_checkpoint(current(),&sync_public_releases);
    errno=saved;
    return 0;
}
