/* Private continuation of threads.c, selected only by its maintained profile.
 * Objects retain the pinned musl public layout. Wait nodes live on the actual
 * admitted C stack, and an original broker Wait precedes queue publication.
 * No allocator, broker call or user callback occurs while changing a queue.
 * Timed calls additionally require the compiler-selected standard clock PAL.
 * Robust and process-shared synchronization remain unsupported.
 */
#include <limits.h>
#if defined(LSF_C_SEMAPHORES) && LSF_C_SEMAPHORES && !defined(_SEMAPHORE_H)
#include <semaphore.h>
#endif

__attribute__((import_module("$root"),import_name("[thread-suspend]")))
uint32_t __lsf_c_sync_suspend(void);
__attribute__((import_module("$root"),import_name("[thread-resume-later]")))
void __lsf_c_sync_resume_later(uint32_t);

struct sync_wait {
    struct lsf_c_thread *thread;
    struct lsf_c_token owner;
    struct sync_wait *next;
    unsigned linked, notified, suspended;
#if LSF_C_TIMED_CLOCK
    struct lsf_c_token timer;
    uint64_t condition_sequence;
#endif
};
#if LSF_C_TIMED_CLOCK
#include <time.h>
#include <sys/select.h>
#include <wasi/api.h>
_Static_assert(sizeof(time_t)==8 && sizeof(clockid_t)==4 && sizeof(struct timespec)==16,
               "pinned clock and timespec ABI");
static void sync_timer_retire(struct sync_wait *node);
static int sync_mutex_timed(void *,const struct timespec *);
static int sync_cond_timed(void *,void *,const struct timespec *);
#endif
/* Access opaque C11 and pthread objects through memcpy, not incompatible
 * structure lvalues. Both public types have the authenticated memory32 layout.
 */
struct sync_mutex {
    uint32_t type, owner, waiters;
    struct sync_wait *head, *tail;
    uint32_t count;
};
struct sync_cond {
    struct sync_wait *head, *tail;
    void *mutex;
    uint32_t waiters, clock;
    uint32_t reserved[7];
};
_Static_assert(sizeof(struct sync_mutex)==sizeof(pthread_mutex_t),"pinned pthread mutex layout");
_Static_assert(sizeof(struct sync_mutex)==sizeof(mtx_t),"pinned C11 mutex layout");
_Static_assert(sizeof(struct sync_cond)==sizeof(pthread_cond_t),"pinned pthread condition layout");
_Static_assert(sizeof(struct sync_cond)==sizeof(cnd_t),"pinned C11 condition layout");
_Static_assert(sizeof(pthread_mutexattr_t)==sizeof(uint32_t),"pinned mutex attribute layout");
_Static_assert(sizeof(pthread_condattr_t)==sizeof(uint32_t),"pinned condition attribute layout");

static struct sync_mutex sync_mutex_read(const void *object) {
    struct sync_mutex value;memcpy(&value,object,sizeof(value));return value;
}
static void sync_mutex_write(void *object,struct sync_mutex value) {
    memcpy(object,&value,sizeof(value));
}
static struct sync_cond sync_cond_read(const void *object) {
    struct sync_cond value;memcpy(&value,object,sizeof(value));return value;
}
static void sync_cond_write(void *object,struct sync_cond value) {
    memcpy(object,&value,sizeof(value));
}
#if LSF_C_TIMED_CLOCK
static uint64_t sync_cond_sequence(struct sync_cond value) {
    return (uint64_t)value.reserved[0]|((uint64_t)value.reserved[1]<<32);
}
static int sync_cond_publish_sequence(struct sync_cond *value,struct sync_wait *node) {
    uint64_t sequence=sync_cond_sequence(*value);
    if (sequence==UINT64_MAX) return EAGAIN;
    ++sequence;value->reserved[0]=(uint32_t)sequence;value->reserved[1]=(uint32_t)(sequence>>32);
    node->condition_sequence=sequence;return 0;
}
#endif
static uint32_t sync_identity(void) { return (uint32_t)(uintptr_t)current(); }
static int sync_begin(struct sync_wait *node) {
    struct lsf_c_thread *caller=current();
    int error=ensure_root_owners(caller->root);
    if (error) return error;
    *node=(struct sync_wait){.thread=caller};
    error=acquire(LSF_C_WAIT,&caller->task,&node->owner);
    if (!error) require(current()==caller);
    return error;
}
static void sync_end(struct sync_wait *node) {
    require(!node->linked && !node->suspended && current()==node->thread);
#if LSF_C_TIMED_CLOCK
    sync_timer_retire(node);
#endif
    settle(&node->owner);
}
static void sync_await(struct sync_wait *node) {
    require(current()==node->thread);
    if (node->notified) return;
    /* The broker operation may await host execution. A notifier can run
     * during that call, so recheck AFTER it before canonical suspension.
     * Between publishing suspended and the intrinsic there is no host call.
     */
    park(node->thread->task);
    if (!node->notified) {
        node->suspended=1;
        uint32_t cancelled=__lsf_c_sync_suspend();
        node->suspended=0;
        /* Cancellation is terminal activation interruption, never a
         * successful lock/signal. A trap retains the original owners.
         */
        require(cancelled==0 && node->notified && current()==node->thread);
    }
    wake(node->thread->task);
}
static void sync_notify(struct sync_wait *node) {
    require(!node->linked && !node->notified);
    node->notified=1;
#if LSF_C_TIMED_CLOCK
    if (token_live(node->timer)) {
        require(!node->suspended);
        /* The timer is claimed before the call. Its waiter can return and
         * destroy this node while timer-stop is awaiting; never read it again. */
        sync_timer_retire(node);
        return;
    }
#endif
    if (node->suspended) {
        uint32_t target=node->thread->canonical_id;
        /* All state and links are final BEFORE exposing the continuation.
         * No node access follows the actual canonical wake operation.
         */
        __lsf_c_sync_resume_later(target);
    }
}
static int sync_mutex_valid(struct sync_mutex value) {
    return value.type<=PTHREAD_MUTEX_ERRORCHECK &&
        ((value.head==NULL)==(value.tail==NULL)) &&
        ((value.waiters==0)==(value.head==NULL)) &&
        ((value.owner==0)==(value.count==0));
}
static int sync_try(void *object,int blocking) {
    if (object==NULL) return EINVAL;
    struct sync_mutex value=sync_mutex_read(object);
    if (!sync_mutex_valid(value)) return EINVAL;
    uint32_t identity=sync_identity();
    if (!value.owner) {
        require(!value.waiters);value.owner=identity;value.count=1;
        sync_mutex_write(object,value);__atomic_signal_fence(__ATOMIC_ACQUIRE);return 0;
    }
    if (value.owner==identity) {
        if (value.type==PTHREAD_MUTEX_RECURSIVE) {
            if (value.count>=INT_MAX) return EAGAIN;
            ++value.count;sync_mutex_write(object,value);__atomic_signal_fence(__ATOMIC_ACQUIRE);return 0;
        }
        if (blocking && value.type==PTHREAD_MUTEX_ERRORCHECK) return EDEADLK;
    }
    return EBUSY;
}
static int sync_lock_with_wait(void *object,struct sync_wait *node) {
    int error=sync_try(object,1);
    if (error!=EBUSY) return error;
    struct sync_mutex value=sync_mutex_read(object);
    if (value.waiters==UINT32_MAX) return EAGAIN;
    node->next=NULL;node->linked=1;node->notified=0;
    if (value.tail) value.tail->next=node;else value.head=node;
    value.tail=node;++value.waiters;sync_mutex_write(object,value);
    sync_await(node);
    value=sync_mutex_read(object);
    require(!node->linked && value.owner==sync_identity() && value.count==1);
    __atomic_signal_fence(__ATOMIC_ACQUIRE);
    return 0;
}
static int sync_lock(void *object) {
    int error=sync_try(object,1);
    if (error!=EBUSY) return error;
    struct sync_wait node;
    error=sync_begin(&node);
    if (error) return error;
    /* Admission may await, so retry the actual mutex after it returns. */
    error=sync_lock_with_wait(object,&node);sync_end(&node);return error;
}
static int root_has_live_children(struct lsf_c_thread *root) {
    unsigned visited=0;
    for (struct lsf_c_thread *thread=root->next;thread!=NULL;thread=thread->next) {
        require(++visited<=RECORD_LIMIT);
        if (thread->phase!=LSF_C_FRAMES_EXITED) return 1;
    }
    return 0;
}

/* Shared only by the logical threads of this unshared Store. Count completed
 * public releases. Internal condition-wait transitions and partial recursive
 * releases must finish without this scheduling point. */
static unsigned sync_public_releases;
static unsigned sync_contended_probes;
static void sync_scheduling_checkpoint(struct lsf_c_thread *caller,unsigned *count) {
    if (caller->root->next==NULL || ++*count<64u) return;
    *count=0;
    if (root_has_live_children(caller->root))
        require(lsf_c_thread_yield()==0 && current()==caller);
}
#if defined(LSF_C_SOURCE_CHECKPOINTS)
/* Clang inserts this call at control-flow edges in application and dependency
 * objects. The runtime, allocator, generated ABI and thread switch are built
 * separately. Their bookkeeping can never reenter this hook. */
void __sanitizer_cov_trace_pc(void) {
    static unsigned edges;
    if (++edges < 256u) return;
    edges=0;
    struct lsf_c_thread *caller=lsf_c_context_get();
    if (caller==NULL || caller->phase!=LSF_C_RUNNING || caller->root==NULL ||
            !root_has_live_children(caller->root)) return;
    int saved=errno;
    require(lsf_c_thread_yield()==0 && current()==caller);
    errno=saved;
}
#endif
#if defined(LSF_C11_INT_ATOMICS)
static unsigned sync_atomic_accesses;

void __lsf_c11_atomic_checkpoint(void) {
    struct lsf_c_thread *caller=lsf_c_context_get();
    if (caller==NULL || caller->root==NULL || caller->root->next==NULL) return;
    int saved=errno;
    sync_scheduling_checkpoint(current(),&sync_atomic_accesses);
    errno=saved;
}
#endif

static int sync_release_mutex(void *object,int public_release) {
    if (object==NULL) return EINVAL;
    struct sync_mutex value=sync_mutex_read(object);
    if (!sync_mutex_valid(value)) return EINVAL;
    struct lsf_c_thread *caller=current();
    if (value.owner!=(uint32_t)(uintptr_t)caller) return EPERM;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    if (value.count>1) { --value.count;sync_mutex_write(object,value);return 0; }
    struct sync_wait *next=value.head;
    if (next) {
        value.head=next->next;if (!value.head) value.tail=NULL;
        require(value.waiters!=0);--value.waiters;
        value.owner=(uint32_t)(uintptr_t)next->thread;value.count=1;
        next->next=NULL;next->linked=0;
    } else { value.owner=0;value.count=0; }
    sync_mutex_write(object,value);
    if (next) sync_notify(next);
    if (public_release) sync_scheduling_checkpoint(caller,&sync_public_releases);
    return 0;
}
static int sync_unlock(void *object) { return sync_release_mutex(object,0); }
static int sync_mutex_init(void *object,uint32_t type) {
    if (object==NULL || type>PTHREAD_MUTEX_ERRORCHECK) return EINVAL;
    sync_mutex_write(object,(struct sync_mutex){.type=type});return 0;
}
static int sync_mutex_destroy(void *object) {
    if (object==NULL) return EINVAL;
    struct sync_mutex value=sync_mutex_read(object);
    if (!sync_mutex_valid(value)) return EINVAL;
    if (value.owner || value.waiters) return EBUSY;
    sync_mutex_write(object,(struct sync_mutex){0});return 0;
}
int pthread_mutex_init(pthread_mutex_t *restrict object,const pthread_mutexattr_t *restrict attr) {
    int saved=errno;uint32_t type=0;if (attr) memcpy(&type,attr,sizeof(type));
    int error=type>PTHREAD_MUTEX_ERRORCHECK?ENOTSUP:sync_mutex_init(object,type);
    errno=saved;return error;
}
int __pthread_mutex_lock(pthread_mutex_t *object) { int saved=errno,error=sync_lock(object);errno=saved;return error; }
int pthread_mutex_lock(pthread_mutex_t *object) { return __pthread_mutex_lock(object); }
int __pthread_mutex_trylock(pthread_mutex_t *object) { int saved=errno,error=sync_try(object,0);errno=saved;return error; }
/* Record the completed nonblocking attempt before another logical thread can run.
 * No object, queue entry or Wait owner is retained across this checkpoint. */
static int sync_public_try(int error,int unavailable) {
    if (error==unavailable) sync_scheduling_checkpoint(current(),&sync_contended_probes);
    return error;
}
#if defined(LSF_C_SPINLOCKS) && LSF_C_SPINLOCKS
#include "spinlocks.c"
#endif
int pthread_mutex_trylock(pthread_mutex_t *object) {
    int saved=errno,error=sync_public_try(sync_try(object,0),EBUSY);
    errno=saved;return error;
}
int __pthread_mutex_unlock(pthread_mutex_t *object) { int saved=errno,error=sync_unlock(object);errno=saved;return error; }
int pthread_mutex_unlock(pthread_mutex_t *object) {
    int saved=errno,error=sync_release_mutex(object,1);errno=saved;return error;
}
int pthread_mutex_destroy(pthread_mutex_t *object) { int saved=errno,error=sync_mutex_destroy(object);errno=saved;return error; }
int pthread_mutex_timedlock(pthread_mutex_t *restrict object,const struct timespec *restrict deadline) {
#if LSF_C_TIMED_CLOCK
    int saved=errno,error=sync_mutex_timed(object,deadline);errno=saved;return error;
#else
    /* Immediate acquisition needs neither a clock read nor a Wait owner. */
    (void)deadline;int saved=errno,error=sync_try(object,1);errno=saved;
    return error==EBUSY?ENOTSUP:error;
#endif
}
int mtx_init(mtx_t *object,int type) {
#if LSF_C_TIMED_CLOCK
    int saved=errno;int error=type<0 || type>(mtx_recursive|mtx_timed)?ENOTSUP:
        sync_mutex_init(object,(type&mtx_recursive)?PTHREAD_MUTEX_RECURSIVE:PTHREAD_MUTEX_NORMAL);
#else
    int saved=errno;int error=(type!=mtx_plain && type!=mtx_recursive)?ENOTSUP:
        sync_mutex_init(object,type==mtx_recursive?PTHREAD_MUTEX_RECURSIVE:PTHREAD_MUTEX_NORMAL);
#endif
    errno=saved;return error?thrd_error:thrd_success;
}
int mtx_lock(mtx_t *object) { int saved=errno,error=sync_lock(object);errno=saved;return error?thrd_error:thrd_success; }
int mtx_trylock(mtx_t *object) {
    int saved=errno,error=sync_public_try(sync_try(object,0),EBUSY);
    errno=saved;return !error?thrd_success:error==EBUSY?thrd_busy:thrd_error;
}
int mtx_unlock(mtx_t *object) { int saved=errno,error=sync_release_mutex(object,1);errno=saved;return error?thrd_error:thrd_success; }
void mtx_destroy(mtx_t *object) { int saved=errno;(void)sync_mutex_destroy(object);errno=saved; }
int mtx_timedlock(mtx_t *restrict object,const struct timespec *restrict deadline) {
#if LSF_C_TIMED_CLOCK
    int saved=errno,error=sync_mutex_timed(object,deadline);errno=saved;
    return error==0?thrd_success:error==ETIMEDOUT?thrd_timedout:error==ENOMEM?thrd_nomem:thrd_error;
#else
    (void)object;(void)deadline;return thrd_error;
#endif
}

static int sync_cond_valid(struct sync_cond value) {
    return value.clock<=1 && ((value.head==NULL)==(value.tail==NULL)) &&
        ((value.waiters==0)==(value.head==NULL)) && ((value.mutex==NULL)==(value.head==NULL));
}
static int sync_cond_init(void *object,uint32_t clock) {
    if (object==NULL || clock>1) return EINVAL;
    sync_cond_write(object,(struct sync_cond){.clock=clock});return 0;
}
static int sync_cond_destroy(void *object) {
    if (object==NULL) return EINVAL;
    struct sync_cond value=sync_cond_read(object);
    if (!sync_cond_valid(value)) return EINVAL;
    if (value.waiters) return EBUSY;
    sync_cond_write(object,(struct sync_cond){0});return 0;
}
static int sync_cond_wait(void *object,void *mutex) {
    if (object==NULL || mutex==NULL) return EINVAL;
    struct sync_cond value=sync_cond_read(object);
    struct sync_mutex locked=sync_mutex_read(mutex);
    if (!sync_cond_valid(value) || !sync_mutex_valid(locked)) return EINVAL;
    if (locked.owner!=sync_identity()) return EPERM;
    /* The selected profile requires one held recursive level at wait entry. */
    if (locked.count!=1 || (value.mutex && value.mutex!=mutex)) return EINVAL;
    struct sync_wait node;int error=sync_begin(&node);
    if (error) return error; /* Mutex remains held on admission refusal. */
    value=sync_cond_read(object);locked=sync_mutex_read(mutex);
    if (!sync_cond_valid(value) || !sync_mutex_valid(locked) || locked.owner!=sync_identity() ||
            locked.count!=1 || (value.mutex && value.mutex!=mutex) || value.waiters==UINT32_MAX) {
        sync_end(&node);return EINVAL;
    }
#if LSF_C_TIMED_CLOCK
    error=sync_cond_publish_sequence(&value,&node);
    if (error) { sync_end(&node);return error; }
#endif
    node.linked=1;node.next=NULL;
    if (value.tail) value.tail->next=&node;else value.head=&node;
    value.tail=&node;value.mutex=mutex;++value.waiters;sync_cond_write(object,value);
    /* Publish the waiter BEFORE releasing the associated mutex. */
    require(sync_unlock(mutex)==0);sync_await(&node);
    require(!node.linked);
    /* Keep the SAME admitted Wait through mutex reacquisition. A fresh Wait
     * refusal must not return from cond_wait with the mutex still unlocked.
     */
    error=sync_lock_with_wait(mutex,&node);require(error==0);
    sync_end(&node);return 0;
}
static int sync_cond_wake(void *object,int all) {
    if (object==NULL) return EINVAL;
    struct sync_cond value=sync_cond_read(object);
    if (!sync_cond_valid(value)) return EINVAL;
#if LSF_C_TIMED_CLOCK
    /* timer-stop may await. Never detach a list of stack nodes or retain its
     * next pointer across notification: a different timer may expire and
     * destroy that stack. Each removal linearizes against the live queue.
     * The closed sequence wave excludes waiters published during the call. */
    uint64_t cutoff=sync_cond_sequence(value);unsigned visited=0;
    for (;;) {
        struct sync_wait *first=value.head;
        if (!first || first->condition_sequence>cutoff) break;
        require(++visited<=RECORD_LIMIT+1u && first->condition_sequence!=0);
        value.head=first->next;require(value.waiters!=0);--value.waiters;
        if (!value.head) { value.tail=NULL;value.mutex=NULL; }
        sync_cond_write(object,value);first->next=NULL;first->linked=0;
        sync_notify(first); /* No access to first or cached next after await. */
        if (!all) break;
        value=sync_cond_read(object);require(sync_cond_valid(value));
    }
#else
    struct sync_wait *first=value.head;
    if (first) {
        if (all) { value.head=value.tail=NULL;value.waiters=0; }
        else { value.head=first->next;require(value.waiters!=0);--value.waiters;
            if (!value.head) value.tail=NULL; }
        if (!value.head) value.mutex=NULL;
        sync_cond_write(object,value);
        do {
            struct sync_wait *next=all?first->next:NULL;
            first->next=NULL;first->linked=0;sync_notify(first);first=next;
        } while (first);
    }
#endif
    return 0;
}
int pthread_cond_init(pthread_cond_t *restrict object,const pthread_condattr_t *restrict attr) {
    int saved=errno;uint32_t clock=0;if (attr) memcpy(&clock,attr,sizeof(clock));
    int error=clock>1?ENOTSUP:sync_cond_init(object,clock);errno=saved;return error;
}
int pthread_cond_destroy(pthread_cond_t *object) { int saved=errno,error=sync_cond_destroy(object);errno=saved;return error; }
int pthread_cond_wait(pthread_cond_t *restrict object,pthread_mutex_t *restrict mutex) {
    int saved=errno,error=sync_cond_wait(object,mutex);errno=saved;return error;
}
int pthread_cond_signal(pthread_cond_t *object) { int saved=errno,error=sync_cond_wake(object,0);errno=saved;return error; }
int pthread_cond_broadcast(pthread_cond_t *object) { int saved=errno,error=sync_cond_wake(object,1);errno=saved;return error; }
int pthread_cond_timedwait(pthread_cond_t *restrict object,pthread_mutex_t *restrict mutex,const struct timespec *restrict deadline) {
#if LSF_C_TIMED_CLOCK
    int saved=errno,error=sync_cond_timed(object,mutex,deadline);errno=saved;return error;
#else
    (void)object;(void)mutex;(void)deadline;return ENOTSUP;
#endif
}
int cnd_init(cnd_t *object) { int saved=errno,error=sync_cond_init(object,0);errno=saved;return error?thrd_error:thrd_success; }
void cnd_destroy(cnd_t *object) { int saved=errno;(void)sync_cond_destroy(object);errno=saved; }
int cnd_wait(cnd_t *object,mtx_t *mutex) { int saved=errno,error=sync_cond_wait(object,mutex);errno=saved;return error?thrd_error:thrd_success; }
int cnd_signal(cnd_t *object) { int saved=errno,error=sync_cond_wake(object,0);errno=saved;return error?thrd_error:thrd_success; }
int cnd_broadcast(cnd_t *object) { int saved=errno,error=sync_cond_wake(object,1);errno=saved;return error?thrd_error:thrd_success; }
int cnd_timedwait(cnd_t *restrict object,mtx_t *restrict mutex,const struct timespec *restrict deadline) {
#if LSF_C_TIMED_CLOCK
    int saved=errno,error=sync_cond_timed(object,mutex,deadline);errno=saved;
    return error==0?thrd_success:error==ETIMEDOUT?thrd_timedout:thrd_error;
#else
    (void)object;(void)mutex;(void)deadline;return thrd_error;
#endif
}

#if defined(LSF_C_RWLOCKS) && LSF_C_RWLOCKS
/* Selected-source, invocation-local pthread rwlocks. The public memory32
 * object carries only bounded state; each parked caller owns its original
 * admitted Wait and stack node. New readers have priority over queued writers,
 * so a sustained stream of readers may delay a writer indefinitely. */
struct sync_rwlock {
    uint32_t writer,readers,waiters;
    struct sync_wait *head,*tail;
    uint32_t reserved[3];
};
struct sync_rw_wait { struct sync_wait wait; unsigned writer; };
_Static_assert(sizeof(struct sync_rwlock)==sizeof(pthread_rwlock_t),"pinned pthread rwlock layout");
_Static_assert(sizeof(pthread_rwlockattr_t)==2*sizeof(uint32_t),"pinned pthread rwlock attribute layout");

static struct sync_rwlock sync_rw_read(const void *object) {
    struct sync_rwlock value;memcpy(&value,object,sizeof(value));return value;
}
static void sync_rw_write(void *object,struct sync_rwlock value) { memcpy(object,&value,sizeof(value)); }
static int sync_rw_valid(struct sync_rwlock value) {
    return !(value.writer && value.readers) && value.waiters<=RECORD_LIMIT+1u &&
        ((value.head==NULL)==(value.tail==NULL)) && ((value.waiters==0)==(value.head==NULL)) &&
        (!value.waiters || value.writer || value.readers) &&
        !value.reserved[0] && !value.reserved[1] && !value.reserved[2];
}
static int sync_rw_try(void *object,int writer,int blocking) {
    if (!object) return EINVAL;
    struct sync_rwlock value=sync_rw_read(object);
    if (!sync_rw_valid(value)) return EINVAL;
    uint32_t identity=sync_identity();
    if (value.writer==identity) return blocking?EDEADLK:EBUSY;
    if (value.writer || (writer && value.readers)) return EBUSY;
    if (writer) {
        require(!value.waiters);value.writer=identity;
    } else {
        if (value.readers==UINT32_MAX) return EAGAIN;
        ++value.readers;
    }
    sync_rw_write(object,value);__atomic_signal_fence(__ATOMIC_ACQUIRE);return 0;
}
static int sync_rw_queue(void *object,struct sync_rw_wait *node) {
    struct sync_rwlock value=sync_rw_read(object);
    if (!sync_rw_valid(value)) return EINVAL;
    if (value.waiters>=RECORD_LIMIT+1u) return EAGAIN;
    node->wait.linked=1;
    if (value.tail) value.tail->next=&node->wait;else value.head=&node->wait;
    value.tail=&node->wait;++value.waiters;
    sync_rw_write(object,value);
    return 0;
}

/* Commit exactly one grant before exposing the continuation. A timer stop
 * can suspend, so never retain the next waiter's stack address across it. */
static void sync_rw_notify_head(void *object,struct sync_rwlock value) {
    struct sync_rw_wait *node=(struct sync_rw_wait *)value.head;
    require(node && value.waiters && !value.writer);
    value.head=node->wait.next;
    if (!value.head) value.tail=NULL;
    --value.waiters;
    node->wait.next=NULL;node->wait.linked=0;
    if (node->writer) {
        require(!value.readers);
        value.writer=(uint32_t)(uintptr_t)node->wait.thread;
    } else {
        require(value.readers<UINT32_MAX);
        ++value.readers;
    }
    sync_rw_write(object,value);
    sync_notify(&node->wait);
}

static void sync_rw_acquired(void *object,int writer) {
    struct sync_rwlock value=sync_rw_read(object);
    require(sync_rw_valid(value) &&
        (writer ? value.writer==sync_identity() : value.readers!=0));
    __atomic_signal_fence(__ATOMIC_ACQUIRE);
    /* The current reader owns the lock until its caller can unlock. Offer
     * the next queued reader shared ownership before returning to that caller.
     * Each new reader sees the current queue after any intervening timeout. */
    if (!writer && value.head && !((struct sync_rw_wait *)value.head)->writer &&
            value.readers<UINT32_MAX)
        sync_rw_notify_head(object,value);
}

static int sync_rw_lock(void *object,int writer) {
    int error=sync_rw_try(object,writer,1);
    if (error!=EBUSY) return error;
    struct sync_rw_wait node={.writer=(unsigned)writer};
    error=sync_begin(&node.wait);
    if (error) return error;
    error=sync_rw_try(object,writer,1);
    if (error==EBUSY) {
        error=sync_rw_queue(object,&node);
        if (!error) {
            sync_await(&node.wait);
            require(node.wait.notified && !node.wait.linked);
            sync_rw_acquired(object,writer);
        }
    }
    sync_end(&node.wait);return error;
}
static int sync_rw_unlock(void *object) {
    if (!object) return EINVAL;
    struct sync_rwlock value=sync_rw_read(object);
    if (!sync_rw_valid(value)) return EINVAL;
    if (value.writer) {
        if (value.writer!=sync_identity()) return EPERM;
        value.writer=0;
    } else if (value.readers) --value.readers;
    else return EPERM;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    if (!value.readers && value.head) sync_rw_notify_head(object,value);
    else sync_rw_write(object,value);
    return 0;
}
int pthread_rwlock_init(pthread_rwlock_t *restrict object,const pthread_rwlockattr_t *restrict attr) {
    int saved=errno,error=0;
    if (!object) error=EINVAL;
    else if (attr) { uint32_t flags[2];memcpy(flags,attr,sizeof(flags));if (flags[0] || flags[1]) error=ENOTSUP; }
    if (!error) sync_rw_write(object,(struct sync_rwlock){0});
    errno=saved;return error;
}
int pthread_rwlock_destroy(pthread_rwlock_t *object) {
    int saved=errno,error=0;
    if (!object) error=EINVAL;
    else { struct sync_rwlock value=sync_rw_read(object);
        if (!sync_rw_valid(value)) error=EINVAL;
        else if (value.writer || value.readers || value.waiters) error=EBUSY;
        else sync_rw_write(object,(struct sync_rwlock){0}); }
    errno=saved;return error;
}
int pthread_rwlock_rdlock(pthread_rwlock_t *object) { int saved=errno,error=sync_rw_lock(object,0);errno=saved;return error; }
int pthread_rwlock_wrlock(pthread_rwlock_t *object) { int saved=errno,error=sync_rw_lock(object,1);errno=saved;return error; }
int pthread_rwlock_tryrdlock(pthread_rwlock_t *object) {
    int saved=errno,error=sync_public_try(sync_rw_try(object,0,0),EBUSY);
    errno=saved;return error;
}
int pthread_rwlock_trywrlock(pthread_rwlock_t *object) {
    int saved=errno,error=sync_public_try(sync_rw_try(object,1,0),EBUSY);
    errno=saved;return error;
}
int pthread_rwlock_unlock(pthread_rwlock_t *object) { int saved=errno,error=sync_rw_unlock(object);errno=saved;return error; }
#if LSF_C_TIMED_CLOCK
static int sync_rw_timed_wait(void *,int,const struct timespec *);
#endif
static int sync_rw_timed(void *object,int writer,const struct timespec *deadline) {
    int saved=errno,error=sync_rw_try(object,writer,1);
    if (error==EBUSY) {
#if LSF_C_TIMED_CLOCK
        error=sync_rw_timed_wait(object,writer,deadline);
#else
        (void)deadline;error=ENOTSUP;
#endif
    }
    errno=saved;return error;
}
int pthread_rwlock_timedrdlock(pthread_rwlock_t *restrict object,const struct timespec *restrict deadline) {
    return sync_rw_timed(object,0,deadline);
}
int pthread_rwlock_timedwrlock(pthread_rwlock_t *restrict object,const struct timespec *restrict deadline) {
    return sync_rw_timed(object,1,deadline);
}
#endif

#if defined(LSF_C_BARRIERS) && LSF_C_BARRIERS
/* A generation keeps each admitted waiter on its original charged stack. The
 * last participant detaches that generation before exposing any continuation,
 * so a fast caller can enter the next generation without borrowing old nodes. */
#define SYNC_BARRIER_MARKER UINT32_C(0x4c534642)
struct sync_barrier {
    uint32_t threshold,arrived;
    struct sync_wait *head,*tail;
    uint32_t marker;
};
_Static_assert(sizeof(struct sync_barrier)==sizeof(pthread_barrier_t),"pinned barrier layout");
_Static_assert(sizeof(pthread_barrierattr_t)==sizeof(uint32_t),"pinned barrier attribute layout");
static struct sync_barrier sync_barrier_read(const pthread_barrier_t *object) {
    struct sync_barrier value;memcpy(&value,object,sizeof(value));return value;
}
static void sync_barrier_write(pthread_barrier_t *object,struct sync_barrier value) {
    memcpy(object,&value,sizeof(value));
}
static int sync_barrier_valid(struct sync_barrier value) {
    return value.marker==SYNC_BARRIER_MARKER && value.threshold>0 && value.threshold<=RECORD_LIMIT+1u &&
        value.arrived<value.threshold && ((value.head==NULL)==(value.tail==NULL)) &&
        ((value.arrived==0)==(value.head==NULL));
}
int pthread_barrier_init(pthread_barrier_t *restrict object,const pthread_barrierattr_t *restrict attr,
                         unsigned count) {
    int saved=errno,error=0;uint32_t flags=0;
    if (!object || !count) error=EINVAL;
    else if (count>RECORD_LIMIT+1u) error=EAGAIN;
    else {
        if (attr) memcpy(&flags,attr,sizeof(flags));
        if (flags) error=ENOTSUP;
        else sync_barrier_write(object,(struct sync_barrier){.threshold=count,.marker=SYNC_BARRIER_MARKER});
    }
    errno=saved;return error;
}
int pthread_barrier_destroy(pthread_barrier_t *object) {
    int saved=errno,error=0;
    if (!object) error=EINVAL;
    else {
        struct sync_barrier value=sync_barrier_read(object);
        if (!sync_barrier_valid(value)) error=EINVAL;
        else if (value.arrived) error=EBUSY;
        else sync_barrier_write(object,(struct sync_barrier){0});
    }
    errno=saved;return error;
}
static void sync_barrier_release(pthread_barrier_t *object,struct sync_barrier value) {
    struct sync_wait *node=value.head;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    value.arrived=0;value.head=value.tail=NULL;sync_barrier_write(object,value);
    while (node) {
        struct sync_wait *next=node->next;
        node->next=NULL;node->linked=0;
#if LSF_C_TIMED_CLOCK
        /* Barrier waits have no timer; notification therefore cannot await. */
        require(!token_live(node->timer));
#endif
        sync_notify(node);node=next;
    }
    __atomic_signal_fence(__ATOMIC_ACQUIRE);
}
int pthread_barrier_wait(pthread_barrier_t *object) {
    int saved=errno,error;
    if (!object) { errno=saved;return EINVAL; }
    struct sync_barrier value=sync_barrier_read(object);
    if (!sync_barrier_valid(value)) { errno=saved;return EINVAL; }
    if (value.arrived+1u==value.threshold) {
        sync_barrier_release(object,value);errno=saved;return PTHREAD_BARRIER_SERIAL_THREAD;
    }
    struct sync_wait node;error=sync_begin(&node);
    if (error) { errno=saved;return error; }
    /* Admission can suspend. Re-read the active generation before arrival. */
    value=sync_barrier_read(object);
    if (!sync_barrier_valid(value)) error=EINVAL;
    else if (value.arrived+1u==value.threshold) {
        sync_barrier_release(object,value);error=PTHREAD_BARRIER_SERIAL_THREAD;
    } else {
        node.next=NULL;node.linked=1;node.notified=0;
        if (value.tail) value.tail->next=&node;else value.head=&node;
        value.tail=&node;++value.arrived;
        __atomic_signal_fence(__ATOMIC_RELEASE);sync_barrier_write(object,value);
        sync_await(&node);require(!node.linked && node.notified);
        __atomic_signal_fence(__ATOMIC_ACQUIRE);error=0;
    }
    sync_end(&node);errno=saved;return error;
}
#endif

#if defined(LSF_C_SEMAPHORES) && LSF_C_SEMAPHORES
/* Unnamed, process-local semaphores in the pinned memory32 sem_t. A posted
 * permit is handed to one original admitted Wait before it can resume; it is
 * never recreated if the activation is cancelled while that waiter owns it. */
#define SYNC_SEM_INITIALIZED UINT32_C(0x80000000)
struct sync_sem {
    uint32_t tagged_value;
    struct sync_wait *head,*tail;
    uint32_t waiters;
};
_Static_assert(sizeof(struct sync_sem)==sizeof(sem_t),"pinned semaphore layout");
_Static_assert(INT_MAX==2147483647,"pinned semaphore value bound");
#ifdef SEM_VALUE_MAX
_Static_assert(SEM_VALUE_MAX==INT_MAX,"pinned public semaphore maximum");
#endif
static struct sync_sem sync_sem_read(const sem_t *object) {
    struct sync_sem value;memcpy(&value,object,sizeof(value));return value;
}
static void sync_sem_write(sem_t *object,struct sync_sem value) { memcpy(object,&value,sizeof(value)); }
static int sync_sem_valid(struct sync_sem value) {
    return (value.tagged_value&SYNC_SEM_INITIALIZED) && value.waiters<=RECORD_LIMIT+1u &&
        ((value.head==NULL)==(value.tail==NULL)) && ((value.waiters==0)==(value.head==NULL)) &&
        (!value.waiters || value.tagged_value==SYNC_SEM_INITIALIZED);
}
static int sync_sem_error(int error) { errno=error;return -1; }
int sem_init(sem_t *object,int shared,unsigned initial) {
    if (!object || initial>(unsigned)INT_MAX) return sync_sem_error(EINVAL);
    if (shared) return sync_sem_error(ENOTSUP);
    sync_sem_write(object,(struct sync_sem){.tagged_value=SYNC_SEM_INITIALIZED|initial});return 0;
}
int sem_destroy(sem_t *object) {
    if (!object) return sync_sem_error(EINVAL);
    struct sync_sem value=sync_sem_read(object);
    if (!sync_sem_valid(value)) return sync_sem_error(EINVAL);
    if (value.waiters) return sync_sem_error(EBUSY);
    sync_sem_write(object,(struct sync_sem){0});return 0;
}
int sem_getvalue(sem_t *restrict object,int *restrict result) {
    if (!object || !result) return sync_sem_error(EINVAL);
    struct sync_sem value=sync_sem_read(object);
    if (!sync_sem_valid(value)) return sync_sem_error(EINVAL);
    *result=(int)(value.tagged_value&~SYNC_SEM_INITIALIZED);return 0;
}
static int sync_sem_take(sem_t *object) {
    if (!object) return EINVAL;
    struct sync_sem value=sync_sem_read(object);
    if (!sync_sem_valid(value)) return EINVAL;
    if (value.tagged_value==SYNC_SEM_INITIALIZED) return EAGAIN;
    --value.tagged_value;sync_sem_write(object,value);
    __atomic_signal_fence(__ATOMIC_ACQUIRE);return 0;
}
int sem_trywait(sem_t *object) {
    int error=sync_public_try(sync_sem_take(object),EAGAIN);
    return error?sync_sem_error(error):0;
}
static int sync_sem_queue(sem_t *object,struct sync_wait *node) {
    struct sync_sem value=sync_sem_read(object);
    require(sync_sem_valid(value) && value.tagged_value==SYNC_SEM_INITIALIZED);
    if (value.waiters>=RECORD_LIMIT+1u) return EAGAIN;
    node->next=NULL;node->linked=1;
    if (value.tail) value.tail->next=node;else value.head=node;
    value.tail=node;++value.waiters;sync_sem_write(object,value);
    return 0;
}
int sem_wait(sem_t *object) {
    int saved=errno,error=sync_sem_take(object);
    if (!error) { errno=saved;return 0; }
    if (error!=EAGAIN) return sync_sem_error(error);
    struct sync_wait node;error=sync_begin(&node);
    if (error) return sync_sem_error(error);
    /* Owner admission can suspend; consume a newly posted permit first. */
    error=sync_sem_take(object);
    if (error==EAGAIN) {
        error=sync_sem_queue(object,&node);
        if (!error) {
            sync_await(&node);require(!node.linked && node.notified);
            __atomic_signal_fence(__ATOMIC_ACQUIRE);
        }
    }
    sync_end(&node);
    if (error) return sync_sem_error(error);
    errno=saved;return 0;
}
int sem_post(sem_t *object) {
    if (!object) return sync_sem_error(EINVAL);
    int saved=errno;struct sync_sem value=sync_sem_read(object);
    if (!sync_sem_valid(value)) return sync_sem_error(EINVAL);
    struct sync_wait *next=value.head;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    if (next) {
        value.head=next->next;if (!value.head) value.tail=NULL;
        require(value.waiters);--value.waiters;next->next=NULL;next->linked=0;
        sync_sem_write(object,value);
        sync_notify(next); /* no access to its stack node after notification */
    } else {
        if ((value.tagged_value&~SYNC_SEM_INITIALIZED)==(uint32_t)INT_MAX) return sync_sem_error(EOVERFLOW);
        ++value.tagged_value;sync_sem_write(object,value);
    }
    errno=saved;return 0;
}
#if LSF_C_TIMED_CLOCK
static int sync_sem_timed(sem_t *object,const struct timespec *deadline);
#endif
int sem_timedwait(sem_t *restrict object,const struct timespec *restrict deadline) {
    int saved=errno,error=sync_sem_take(object);
    if (error==EAGAIN) {
#if LSF_C_TIMED_CLOCK
        error=sync_sem_timed(object,deadline);
#else
        (void)deadline;error=ENOTSUP;
#endif
    }
    if (error) return sync_sem_error(error);
    errno=saved;return 0;
}
#endif

/* The pinned pthread_once_t and once_flag are the same memory32 int. A
 * running initializer publishes a record on its already-admitted C stack;
 * 0 and 1 retain the original libc's initial and completed representations.
 * Waiters use their existing charged Wait and stack, never a fabricated
 * successful result or an unowned process-global condition variable. */
_Static_assert(_Generic((pthread_once_t *)0,once_flag *:1,default:0),
               "unsupported pthread/C11 once ABI");
_Static_assert(sizeof(pthread_once_t)==sizeof(uint32_t),"unsupported once word ABI");
struct sync_once {
    struct lsf_c_thread *owner;
    int *control;
    struct sync_wait *head,*tail;
};
static uint32_t sync_once_read(const int *control) {
    uint32_t value;memcpy(&value,control,sizeof(value));return value;
}
static void sync_once_write(int *control,uint32_t value) {
    memcpy(control,&value,sizeof(value));
}
static struct sync_once *sync_once_find(int *control,uint32_t address) {
    if (address<=1) return NULL;
    if (address%_Alignof(struct sync_once)) return NULL;
    struct lsf_c_thread *thread=current()->root;unsigned visited=0;
    while (thread) {
        require(++visited<=RECORD_LIMIT+1u);
        if (thread->phase==LSF_C_RUNNING && address>=thread->low &&
            (uint64_t)address+sizeof(struct sync_once)<=thread->high) {
            struct sync_once *state=(struct sync_once *)(uintptr_t)address;
            return state->owner==thread && state->control==control?state:NULL;
        }
        thread=thread->next;
    }
    return NULL;
}
static void sync_once_complete(struct sync_once *state) {
    require(current()==state->owner && sync_once_read(state->control)==(uint32_t)(uintptr_t)state);
    __atomic_signal_fence(__ATOMIC_RELEASE);
    sync_once_write(state->control,1);
    while (state->head) {
        struct sync_wait *node=state->head;state->head=node->next;
        if (!state->head) state->tail=NULL;
        require(node->linked);node->linked=0;node->next=NULL;
        /* These are untimed Waits. Notification can only mark or
         * resume-later; it cannot switch inline or retain node. */
        sync_notify(node);
    }
}
static int sync_once(int *control,void (*initialize)(void)) {
    if (!control || !initialize) return EINVAL;
    for (;;) {
        uint32_t value=sync_once_read(control);
        if (value==1) { __atomic_signal_fence(__ATOMIC_ACQUIRE);return 0; }
        struct lsf_c_thread *caller=current();
        if (value==0) {
            struct sync_once state={.owner=caller,.control=control};
            uint32_t address=(uint32_t)(uintptr_t)&state;
            require(address>1 && address%_Alignof(struct sync_once)==0 && address>=caller->low &&
                    (uint64_t)address+sizeof(state)<=caller->high);
            sync_once_write(control,address);
            initialize();
            sync_once_complete(&state);
            return 0;
        }
        if (!sync_once_find(control,value)) return EINVAL;
        struct sync_wait node;int error=sync_begin(&node);
        if (error) return error;
        /* Admission can await. The original initializer might have finished
         * and its stack record disappeared while this caller was away. */
        value=sync_once_read(control);
        if (value==1) {
            sync_end(&node);__atomic_signal_fence(__ATOMIC_ACQUIRE);return 0;
        }
        if (value==0) { sync_end(&node);continue; }
        struct sync_once *state=sync_once_find(control,value);
        if (!state) { sync_end(&node);return EINVAL; }
        node.linked=1;node.next=NULL;
        if (state->tail) state->tail->next=&node;else state->head=&node;
        state->tail=&node;
        /* Recursing on the initializing thread parks as well: it cannot
         * return success before the outer initializer has returned. */
        sync_await(&node);
        require(!node.linked && sync_once_read(control)==1);
        sync_end(&node);__atomic_signal_fence(__ATOMIC_ACQUIRE);return 0;
    }
}
int __pthread_once(pthread_once_t *control,void (*initialize)(void)) {
    int saved=errno,error=sync_once(control,initialize);errno=saved;return error;
}
int pthread_once(pthread_once_t *control,void (*initialize)(void)) {
    return __pthread_once(control,initialize);
}
void call_once(once_flag *control,void (*initialize)(void)) {
    int saved=errno,error=sync_once(control,initialize);errno=saved;require(error==0);
}

#if LSF_C_TIMED_CLOCK
/* Timed waits use the real timer-next host await, never manual promotion of a
 * canonical thread whose engine host future is still live. A signal closes
 * that exact Timer, and the waiter rechecks authoritative Task liveness. */
struct sync_timer_result {
    uint8_t tag,pad[7];
    union { uint64_t skipped; uint8_t error; } value;
};
_Static_assert(sizeof(struct sync_timer_result)==16,"canonical timer-next result");
__attribute__((import_module("latent:runtime/activation@0.1.0"),import_name("timer-start")))
void sync_host_timer_start(uint64_t,uint32_t,uint64_t,uint32_t,uint64_t,uint64_t,struct token_result *);
__attribute__((import_module("latent:runtime/activation@0.1.0"),import_name("timer-next")))
void sync_host_timer_next(uint64_t,uint64_t,struct sync_timer_result *);
__attribute__((import_module("latent:runtime/activation@0.1.0"),import_name("timer-stop")))
void sync_host_timer_stop(uint64_t,uint64_t,struct unit_result *);

static void sync_timer_retire(struct sync_wait *node) {
    struct lsf_c_token timer=node->timer;
    if (!token_live(timer)) return;
    node->timer=(struct lsf_c_token){0};
    struct unit_result result={255,255};
    sync_host_timer_stop(timer.generation,timer.id,&result);
    require(result.tag==0); /* No access to node after the awaiting host call. */
}
static int sync_timer_start(struct sync_wait *node,uint64_t nanos) {
    require(!node->linked && !node->suspended && !token_live(node->timer));
    struct token_result result={0};
    sync_host_timer_start(nanos,0,0,1,node->owner.generation,node->owner.id,&result);
    require(current()==node->thread);
    if (result.tag==1) return runtime_error(result.value.error);
    require(result.tag==0 && token_live(result.value.token));
    node->timer=result.value.token;return 0;
}
static int sync_duration(const struct timespec *value,uint64_t *nanos) {
    if (!value || value->tv_sec<0 || value->tv_nsec<0 || value->tv_nsec>=1000000000) return EINVAL;
    uint64_t seconds=(uint64_t)value->tv_sec,fraction=(uint64_t)value->tv_nsec;
    if (seconds>(UINT64_MAX-fraction)/1000000000u) return EOVERFLOW;
    *nanos=seconds*1000000000u+fraction;return 0;
}
static int sync_remaining(uint32_t clock,const struct timespec *deadline,uint64_t *nanos) {
    uint64_t now;struct timespec sample;
    if (!deadline || deadline->tv_nsec<0 || deadline->tv_nsec>=1000000000) return EINVAL;
    /* The original WASI libc clockid_t is an authenticated pointer, while its
     * pthread condition attribute stores the clock's numeric WASI id. */
    if (clock>1) return ENOTSUP;
    if (clock_gettime(clock==0?CLOCK_REALTIME:CLOCK_MONOTONIC,&sample)!=0) return errno;
    int error=sync_duration(&sample,&now);if (error) return error;
    if (deadline->tv_sec<sample.tv_sec ||
            (deadline->tv_sec==sample.tv_sec && deadline->tv_nsec<=sample.tv_nsec)) {
        *nanos=0;return 0;
    }
    /* Both seconds are nonnegative here. Subtract before multiplying so a
     * representable remaining interval is not rejected merely because its
     * absolute timestamp exceeds the Timer's nanosecond representation. */
    uint64_t seconds=(uint64_t)deadline->tv_sec-(uint64_t)sample.tv_sec;
    uint64_t fraction;
    if (deadline->tv_nsec<sample.tv_nsec) {
        --seconds;fraction=1000000000u+(uint64_t)deadline->tv_nsec-(uint64_t)sample.tv_nsec;
    } else fraction=(uint64_t)deadline->tv_nsec-(uint64_t)sample.tv_nsec;
    if (seconds>(UINT64_MAX-fraction)/1000000000u) return EOVERFLOW;
    *nanos=seconds*1000000000u+fraction;return 0;
}
static int sync_timer_outcome(struct sync_wait *node,int *parked) {
    require(current()==node->thread && !node->suspended);
    *parked=0;if (node->notified) return 0;
    struct lsf_c_token timer=node->timer;require(token_live(timer));
    int refusal=0;
    park(node->thread->task);*parked=1;
    if (!node->notified) {
        struct sync_timer_result result={.tag=255};
        sync_host_timer_next(timer.generation,timer.id,&result);
        require(current()==node->thread);
        /* Local stop is accepted only after this exact queue notification.
         * The host may separately refuse the physical TimerWait's original
         * Wait after this C Wait and Timer were admitted. All other errors,
         * including global cancellation and deadline, remain terminal. */
        if (result.tag==1 && result.value.error==2) refusal=runtime_error(result.value.error);
        else require((result.tag==0 && result.value.skipped==0) ||
            (result.tag==1 && result.value.error==3 && node->notified));
    }
    /* A notification already observed during the host call owns the handoff. */
    return node->notified?0:refusal?refusal:ETIMEDOUT;
}
static int sync_await_timer(struct sync_wait *node) {
    int parked,error=sync_timer_outcome(node,&parked);
    if (parked) wake(node->thread->task);
    return error;
}
static void sync_remove(struct sync_wait **head,struct sync_wait **tail,uint32_t *count,
                        struct sync_wait *node) {
    struct sync_wait *previous=NULL,*cursor=*head;unsigned visited=0;
    require(node->linked && *count!=0);
    while (cursor && cursor!=node) {
        require(++visited<=RECORD_LIMIT+1u);previous=cursor;cursor=cursor->next;
    }
    require(cursor==node);
    if (previous) previous->next=node->next;else *head=node->next;
    if (*tail==node) *tail=previous;
    --*count;node->linked=0;node->next=NULL;
}
#if defined(LSF_C_RWLOCKS) && LSF_C_RWLOCKS
static int sync_rw_timed_wait(void *object,int writer,const struct timespec *deadline) {
    if (!deadline) return EINVAL;
    struct timespec limit=*deadline;
    uint64_t nanos;
    int error=sync_remaining(0,&limit,&nanos);
    if (error || !nanos) return error?error:ETIMEDOUT;

    struct sync_rw_wait node={.writer=(unsigned)writer};
    error=sync_begin(&node.wait);
    if (error) return error;
    error=sync_rw_try(object,writer,1);
    if (error!=EBUSY) goto done;
    error=sync_remaining(0,&limit,&nanos);
    if (error) goto done;
    if (!nanos) { error=ETIMEDOUT;goto done; }
    error=sync_timer_start(&node.wait,nanos);
    if (error) goto done;
    error=sync_rw_try(object,writer,1);
    if (error!=EBUSY) goto done;
    error=sync_rw_queue(object,&node);
    if (error) goto done;

    int parked;
    error=sync_timer_outcome(&node.wait,&parked);
    if (error) {
        require(error==ETIMEDOUT || error==EAGAIN);
        struct sync_rwlock value=sync_rw_read(object);
        require(sync_rw_valid(value));
        sync_remove(&value.head,&value.tail,&value.waiters,&node.wait);
        sync_rw_write(object,value);
        /* A reader can acquire shared ownership while an earlier reader is
         * still completing its handoff. No expired node remains in the queue. */
        if (error==ETIMEDOUT && !writer && !value.writer)
            error=sync_rw_try(object,0,1);
    } else require(node.wait.notified && !node.wait.linked);
    if (parked) wake(node.wait.thread->task);
    if (!error) sync_rw_acquired(object,writer);
done:
    sync_end(&node.wait);return error;
}
#endif
#if defined(LSF_C_SEMAPHORES) && LSF_C_SEMAPHORES
static int sync_sem_timed(sem_t *object,const struct timespec *deadline) {
    if (!deadline) return EINVAL;
    /* Copy the absolute deadline before the first potentially suspending call. */
    struct timespec limit=*deadline;
    uint64_t nanos;
    int error=sync_remaining(0,&limit,&nanos);
    if (error || !nanos) return error?error:ETIMEDOUT;

    struct sync_wait node;
    error=sync_begin(&node);
    if (error) return error;
    error=sync_sem_take(object);
    if (error!=EAGAIN) goto done;
    error=sync_remaining(0,&limit,&nanos);
    if (error) goto done;
    if (!nanos) { error=ETIMEDOUT;goto done; }
    error=sync_timer_start(&node,nanos);
    if (error) goto done;
    /* A post during Wait or Timer admission is still an available permit. */
    error=sync_sem_take(object);
    if (error!=EAGAIN) goto done;
    error=sync_sem_queue(object,&node);
    if (error) goto done;

    int parked;
    error=sync_timer_outcome(&node,&parked);
    if (error) {
        require(error==ETIMEDOUT || error==EAGAIN);
        struct sync_sem value=sync_sem_read(object);
        require(sync_sem_valid(value));
        /* Unlink before waking the task can suspend and admit another post. */
        sync_remove(&value.head,&value.tail,&value.waiters,&node);
        sync_sem_write(object,value);
    } else {
        require(node.notified && !node.linked);
        __atomic_signal_fence(__ATOMIC_ACQUIRE);
    }
    if (parked) wake(node.thread->task);
done:
    sync_end(&node);return error;
}
#endif
static int sync_mutex_timed(void *object,const struct timespec *deadline) {
    int error=sync_try(object,1);if (error!=EBUSY) return error;
    uint64_t nanos;error=sync_remaining(0,deadline,&nanos);
    if (error || nanos==0) return error?error:ETIMEDOUT;
    struct sync_wait node;error=sync_begin(&node);if (error) return error;
    error=sync_try(object,1);if (error!=EBUSY) { sync_end(&node);return error; }
    error=sync_remaining(0,deadline,&nanos);
    if (!error && nanos!=0) error=sync_timer_start(&node,nanos);
    if (error || nanos==0) { sync_end(&node);return error?error:ETIMEDOUT; }
    /* Timer admission may await. Recheck the actual mutex before publication. */
    error=sync_try(object,1);if (error!=EBUSY) { sync_end(&node);return error; }
    struct sync_mutex value=sync_mutex_read(object);
    if (value.waiters==UINT32_MAX) { sync_end(&node);return EAGAIN; }
    node.linked=1;node.next=NULL;
    if (value.tail) value.tail->next=&node;else value.head=&node;
    value.tail=&node;++value.waiters;sync_mutex_write(object,value);
    int parked;error=sync_timer_outcome(&node,&parked);value=sync_mutex_read(object);
    if (error) {
        require(error==ETIMEDOUT || error==EAGAIN);
        /* The elapsed/refused waiter must leave the queue before wake can
         * suspend and allow a later unlock to transfer this mutex. */
        sync_remove(&value.head,&value.tail,&value.waiters,&node);
        sync_mutex_write(object,value);
    }
    if (parked) wake(node.thread->task);
    if (!error) {
        value=sync_mutex_read(object);
        require(!node.linked && value.owner==sync_identity() && value.count==1);
        __atomic_signal_fence(__ATOMIC_ACQUIRE);
    }
    sync_end(&node);return error;
}
static int sync_cond_timed(void *object,void *mutex,const struct timespec *deadline) {
    if (!object || !mutex) return EINVAL;
    struct sync_cond value=sync_cond_read(object);struct sync_mutex locked=sync_mutex_read(mutex);
    if (!sync_cond_valid(value) || !sync_mutex_valid(locked)) return EINVAL;
    if (locked.owner!=sync_identity()) return EPERM;
    if (locked.count!=1 || (value.mutex && value.mutex!=mutex)) return EINVAL;
    uint64_t nanos;int error=sync_remaining(value.clock,deadline,&nanos);
    if (error) return error;
    struct sync_wait node;error=sync_begin(&node);if (error) return error;
    value=sync_cond_read(object);locked=sync_mutex_read(mutex);
    if (!sync_cond_valid(value) || !sync_mutex_valid(locked) || locked.owner!=sync_identity() ||
            locked.count!=1 || (value.mutex && value.mutex!=mutex) || value.waiters==UINT32_MAX) {
        sync_end(&node);return EINVAL;
    }
    error=sync_remaining(value.clock,deadline,&nanos);
    if (!error && nanos!=0) error=sync_timer_start(&node,nanos);
    if (error) { sync_end(&node);return error; }
    /* Preserve the actual mutex through admission refusal and recheck after
     * every potentially awaiting admission, before touching the queue. */
    value=sync_cond_read(object);locked=sync_mutex_read(mutex);
    if (!sync_cond_valid(value) || !sync_mutex_valid(locked) || locked.owner!=sync_identity() ||
            locked.count!=1 || (value.mutex && value.mutex!=mutex) || value.waiters==UINT32_MAX) {
        sync_end(&node);return EINVAL;
    }
    if (nanos!=0) {
        error=sync_cond_publish_sequence(&value,&node);
        if (error) { sync_end(&node);return error; }
        node.linked=1;node.next=NULL;
        if (value.tail) value.tail->next=&node;else value.head=&node;
        value.tail=&node;value.mutex=mutex;++value.waiters;sync_cond_write(object,value);
    }
    require(sync_unlock(mutex)==0);
    int parked=0;error=nanos==0?ETIMEDOUT:sync_timer_outcome(&node,&parked);
    if (node.linked) {
        require(error==ETIMEDOUT || error==EAGAIN);value=sync_cond_read(object);
        /* A signal after the result cannot consume this expired waiter while
         * the wake call is suspended. */
        sync_remove(&value.head,&value.tail,&value.waiters,&node);
        if (!value.head) value.mutex=NULL;
        sync_cond_write(object,value);
    }
    if (parked) wake(node.thread->task);
    /* Timer close precedes untimed reacquisition. Retain the SAME Wait so a
     * second admission refusal cannot return with the mutex still unlocked. */
    sync_timer_retire(&node);
    require(sync_lock_with_wait(mutex,&node)==0);
    sync_end(&node);return error;
}
static int sync_sleep_interval(uint64_t nanos,const struct timespec *monotonic_deadline) {
    if (!nanos) return 0;
    struct sync_wait node;
    int error=sync_begin(&node);
    if (error) return error;
    /* Admission can yield. An absolute sleep uses the time left after the
     * caller owns its Wait and can require no Timer at all. */
    if (monotonic_deadline) error=sync_remaining(1,monotonic_deadline,&nanos);
    if (!error && nanos) {
        error=sync_timer_start(&node,nanos);
        if (!error) {
            int outcome=sync_await_timer(&node);
            if (outcome==EAGAIN) error=outcome;else require(outcome==ETIMEDOUT);
        }
    }
    sync_end(&node);
    return error;
}
static int sync_sleep(const struct timespec *duration,struct timespec *remaining) {
    uint64_t nanos;
    int error=sync_duration(duration,&nanos);
    if (!error) error=sync_sleep_interval(nanos,NULL);
    if (!error && remaining) *remaining=(struct timespec){0};
    return error;
}

#if defined(clock_nanosleep)
int clock_nanosleep(clockid_t clock,int flags,const struct timespec *request,struct timespec *remaining) {
    (void)remaining; /* This profile has no signal interruption that can publish a remainder. */
    if (flags!=0 && flags!=TIMER_ABSTIME) return EINVAL;
    if (clock!=CLOCK_MONOTONIC && clock!=CLOCK_REALTIME) return ENOTSUP;
    if (!request || request->tv_sec<0 || request->tv_nsec<0 || request->tv_nsec>=1000000000L) return EINVAL;
    if (flags==TIMER_ABSTIME && clock!=CLOCK_MONOTONIC) return ENOTSUP;
    const struct timespec value=*request;
    uint64_t nanos;
    int saved=errno;
    int error=flags==TIMER_ABSTIME ? sync_remaining(1,&value,&nanos) : sync_duration(&value,&nanos);
    if (!error) error=sync_sleep_interval(nanos,flags==TIMER_ABSTIME ? &value : NULL);
    errno=saved;
    return error;
}
#endif

/* The pinned libc rounds select/pselect down to whole milliseconds (and caps
 * long intervals). Route only finite calls with no selected descriptors to
 * the same owned sleep, preserving the requested precision. All other shapes
 * retain the original libc path; non-NULL signal masks are unsupported.
 *
 * Input duration is copied before suspension. The descriptor sets are
 * modified only after the timer really completes and its owners retire.
 */
extern int sync_original_select(int,fd_set *restrict,fd_set *restrict,fd_set *restrict,
                                struct timeval *restrict) __asm__("select");
extern int sync_original_pselect(int,fd_set *restrict,fd_set *restrict,fd_set *restrict,
                                 const struct timespec *restrict,
                                 const sigset_t *restrict) __asm__("pselect");
static int sync_inactive_fd_set(const fd_set *set,int nfds) {
    if (!set) return 1;
    if (set->__nfds>FD_SETSIZE) return 0;
    for (size_t index=0;index<set->__nfds;++index) {
        int fd=set->__fds[index];
        if (fd>=0 && fd<nfds) return 0;
    }
    return 1;
}
static int sync_select_timer_only(int nfds,const fd_set *readfds,
                                  const fd_set *writefds,const fd_set *errorfds) {
    return nfds>=0 && (nfds==0 || (sync_inactive_fd_set(readfds,nfds) &&
        sync_inactive_fd_set(writefds,nfds) && sync_inactive_fd_set(errorfds,nfds)));
}
static void sync_clear_fd_sets(fd_set *readfds,fd_set *writefds,fd_set *errorfds) {
    if (readfds) FD_ZERO(readfds);
    if (writefds) FD_ZERO(writefds);
    if (errorfds) FD_ZERO(errorfds);
}
#if defined(LSF_C_STREAM_NETWORK) && LSF_C_STREAM_NETWORK
int __lsf_c_net_select(int,fd_set *,fd_set *,fd_set *,const struct timeval *);
int __lsf_c_net_pselect(int,fd_set *,fd_set *,fd_set *,const struct timespec *);
#endif
int __lsf_c_select(int nfds,fd_set *restrict readfds,fd_set *restrict writefds,
                   fd_set *restrict errorfds,struct timeval *restrict timeout) {
    if (timeout && sync_select_timer_only(nfds,readfds,writefds,errorfds)) {
        struct timeval value=*timeout;
        if (value.tv_usec<0 || value.tv_usec>=1000000) { errno=EINVAL;return -1; }
        struct timespec delay={.tv_sec=value.tv_sec,.tv_nsec=value.tv_usec*1000};
        int saved=errno,error=sync_sleep(&delay,NULL);
        if (!error) sync_clear_fd_sets(readfds,writefds,errorfds);
        errno=error?error:saved;return error?-1:0;
    }
#if defined(LSF_C_STREAM_NETWORK) && LSF_C_STREAM_NETWORK
    return __lsf_c_net_select(nfds,readfds,writefds,errorfds,timeout);
#else
    return sync_original_select(nfds,readfds,writefds,errorfds,timeout);
#endif
}
int __lsf_c_pselect(int nfds,fd_set *restrict readfds,fd_set *restrict writefds,
                    fd_set *restrict errorfds,const struct timespec *restrict timeout,
                    const sigset_t *restrict sigmask) {
    if (nfds<0) return sync_original_pselect(nfds,readfds,writefds,errorfds,timeout,sigmask);
    if (sigmask) { errno=ENOTSUP;return -1; }
    if (timeout && sync_select_timer_only(nfds,readfds,writefds,errorfds)) {
        struct timespec value=*timeout;
        int saved=errno,error=sync_sleep(&value,NULL);
        if (!error) sync_clear_fd_sets(readfds,writefds,errorfds);
        errno=error?error:saved;return error?-1:0;
    }
#if defined(LSF_C_STREAM_NETWORK) && LSF_C_STREAM_NETWORK
    return __lsf_c_net_pselect(nfds,readfds,writefds,errorfds,timeout);
#else
    return sync_original_pselect(nfds,readfds,writefds,errorfds,timeout,sigmask);
#endif
}

/* The pinned libc's select(0, ...) and poll without descriptors request one
 * relative REALTIME clock subscription. This bridge supports only that finite
 * case. It does not provide descriptors or an ambient WASI host. Copy the
 * original subscription before timer admission/await; publish no result until
 * the existing owned sleep has really completed and retired its timer.
 */
static int sync_poll_range(uint32_t address,uint32_t size) {
    uint64_t memory=(uint64_t)__builtin_wasm_memory_size(0)*65536u;
    return address!=0 && (uint64_t)address<=memory && size<=memory-(uint64_t)address;
}
static __wasi_errno_t sync_poll_error(int error) {
    switch (error) {
    case 0: return 0;
    case EAGAIN: return __WASI_ERRNO_AGAIN;
    case ECANCELED: return __WASI_ERRNO_CANCELED;
    case EINVAL: return __WASI_ERRNO_INVAL;
    case ENOTSUP: return __WASI_ERRNO_NOTSUP;
    case EOVERFLOW: return __WASI_ERRNO_OVERFLOW;
    case EPERM: return __WASI_ERRNO_PERM;
    case ETIMEDOUT: return __WASI_ERRNO_TIMEDOUT;
    default: return __WASI_ERRNO_IO;
    }
}
__attribute__((used))
int32_t __imported_wasi_snapshot_preview1_poll_oneoff(int32_t input,int32_t output,
                                                      int32_t count,int32_t result) {
    uint32_t in=(uint32_t)input,out=(uint32_t)output,nevents=(uint32_t)result;
    if ((uint32_t)count==0) return __WASI_ERRNO_INVAL;
    if ((uint32_t)count!=1) return __WASI_ERRNO_NOTSUP;
    if (!sync_poll_range(in,sizeof(__wasi_subscription_t)) ||
        !sync_poll_range(out,sizeof(__wasi_event_t)) ||
        !sync_poll_range(nevents,sizeof(__wasi_size_t))) return __WASI_ERRNO_FAULT;
    if ((uint64_t)out<((uint64_t)nevents+sizeof(__wasi_size_t)) &&
        (uint64_t)nevents<((uint64_t)out+sizeof(__wasi_event_t))) return __WASI_ERRNO_INVAL;
    __wasi_subscription_t selected;
    memcpy(&selected,(const void *)(uintptr_t)in,sizeof(selected));
    if (selected.u.tag!=__WASI_EVENTTYPE_CLOCK ||
        selected.u.u.clock.id!=__WASI_CLOCKID_REALTIME || selected.u.u.clock.flags!=0)
        return __WASI_ERRNO_NOTSUP;
    uint64_t nanos=selected.u.u.clock.timeout;
    struct timespec duration={(time_t)(nanos/1000000000u),(long)(nanos%1000000000u)};
    int error=sync_sleep(&duration,NULL);
    if (error) return sync_poll_error(error);
    __wasi_event_t event={.userdata=selected.userdata,.type=__WASI_EVENTTYPE_CLOCK};
    __wasi_size_t one=1;
    memcpy((void *)(uintptr_t)out,&event,sizeof(event));
    memcpy((void *)(uintptr_t)nevents,&one,sizeof(one));
    return 0;
}
int nanosleep(const struct timespec *duration,struct timespec *remaining) {
    int saved=errno,error=sync_sleep(duration,remaining);
    errno=error?error:saved;return error?-1:0;
}
int thrd_sleep(const struct timespec *duration,struct timespec *remaining) {
    int saved=errno,error=sync_sleep(duration,remaining);errno=saved;return error?-2:0;
}
#endif
