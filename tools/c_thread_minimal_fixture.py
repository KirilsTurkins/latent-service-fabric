"""Minimal ordinary children alongside unchanged original C workers; diagnostic only."""
from pathlib import Path
import hashlib
from tools import c_thread_runtime_fixture as original
from tools.rust_capsule_project import ROOT, read_file

# Closed maintained source variants: untimed synchronization and its explicitly
# selected clock overlay. The diagnostic inserts only its two original blocks.
BASE_SHA256='059e6cbe3745de72102dbde6ab2fedf3b8de840359759fb87a6b6b33f36192f9'
TIMED_BASE_SHA256='952ea08c07bee537511a0746c572367879029e2c2576a65b43af00b764453edc'
# The two new branches are compiled only by the separately captured mailbox application.
MAILBOX_BASE_SHA256='f84d8528e7a74ba81a4f61532644c4ec3f669f2dd6f9fae9656dd0446b1128f7'
# The cooperative polling variant extends only the optional mailbox block.
POLL_MAILBOX_BASE_SHA256='3ff0fba9cfa7ef5e2ebbe491cbeb9bc9f08249fbc6a3b26ca400ec409443c450'
# Captured libraries own the case names for this application layout.
LIBRARY_CASES_BASE_SHA256='3bd8c9e375cef03bb2b41b47217f8959a4e05eaa257fcd1dce3ff0f61a9376f2'
MODES=('application-error','minimal-c11','minimal-pthread','c11','pthread')
FUNCTIONS=b"""
/* Diagnostic-only child bodies: no TLS/key/errno/self-join/observe assertions.
 * The original maintained thread trampoline, TLS finish and frame retirement
 * still run, and the caller still performs ordinary join before returning. */
static volatile unsigned minimal_entered;
static void *minimal_pthread(void *argument) {
    ++minimal_entered;
    return argument;
}
static int minimal_c11(void *argument) {
    ++minimal_entered;
    return *(const int *)argument;
}
"""
CASES=b"""
    if (mode(input, "minimal-pthread") || mode(input, "minimal-c11")) {
        int argument = 42;
        unsigned entered_after_create;
        require(minimal_entered == 0);
        if (mode(input, "minimal-pthread")) {
            pthread_t child;
            void *actual = NULL;
            require(pthread_create(&child, NULL, minimal_pthread, &argument) == 0);
            entered_after_create = minimal_entered;
            require(entered_after_create <= 1 && errno == 23);
            require(!pthread_equal(child, root_id));
            require(pthread_join(child, &actual) == 0 && actual == &argument);
        } else {
            thrd_t child;
            int actual = 0;
            require(thrd_create(&child, minimal_c11, &argument) == thrd_success);
            entered_after_create = minimal_entered;
            require(entered_after_create <= 1 && errno == 23);
            require(!thrd_equal(child, thrd_current()));
            require(thrd_join(child, &actual) == thrd_success && actual == 42);
        }
        require(minimal_entered == 1 && entered == 0 && destructed == 0);
        require(root_frame == 0x744 && local == 70 && errno == 23);
        require(pthread_getspecific(key) == (void *)(uintptr_t)77);
        require(pthread_setspecific(key, NULL) == 0 && pthread_key_delete(key) == 0);
        probe_string_dup(result, mode(input, "minimal-pthread")
            ? (entered_after_create == 0 ? "minimal-pthread:42:1:create=0" : "minimal-pthread:42:1:create=1")
            : (entered_after_create == 0 ? "minimal-c11:42:1:create=0" : "minimal-c11:42:1:create=1"));
        probe_string_free(input);
        return true;
    }
"""

def selected_source(raw):
    if type(raw) is not bytes or hashlib.sha256(raw).hexdigest() not in (
            BASE_SHA256, TIMED_BASE_SHA256, MAILBOX_BASE_SHA256, POLL_MAILBOX_BASE_SHA256, LIBRARY_CASES_BASE_SHA256):
        raise ValueError('c-minimal-original-main-preimage')
    first=b'static int c11_worker(void *argument) { return (int)(uintptr_t)worker(argument); }\n'
    second=b'    unsigned children = 1;\n'
    if raw.count(first)!=1 or raw.count(second)!=1:
        raise ValueError('c-minimal-exact-two-insertion-sites')
    return raw.replace(first,first+FUNCTIONS,1).replace(second,CASES+second,1)

def prepare(directory:Path)->Path:
    app=original.prepare(directory)
    main=read_file(ROOT/(original.FIXTURE+'main.c'))
    (app/'src/main.c').write_bytes(selected_source(main))
    return app
