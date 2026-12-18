"""Select the pinned single-thread Rust PAL for closed canonical async exports."""
import hashlib

from tools.dev_workflow.common import require

# Every reached worker operation stays as a distinct unimplemented link import.
# The direct-async component verifier refuses the import before publication.
MARKER = 'lsf-internal:rust-owned-thread-required'
THREAD = 'std/src/sys/thread/unsupported.rs'
PARK = 'std/src/sys/sync/thread_parking/unsupported.rs'
CONDVAR = 'std/src/sys/sync/condvar/no_threads.rs'
ONCE = 'std/src/sys/sync/once/no_threads.rs'
TLS = 'std/src/sys/thread_local/no_threads.rs'
PREIMAGES = {
    TLS: '5fbac3fec13b7c337411b7875c47d07538fdae7a53008310d48cd830a4718904',
    THREAD: 'cbdbe5561b93229d695732485c6a981e6d97f2a063436545bdbdea37848df268',
    PARK: '0528fd6c4687f69a5ee5661a4b7aa4521910a89b2c019ad4d928ee428a239745',
    CONDVAR: '4ace46f4b8b8e72b926df04614092b4742f045ef297f65bf59e1b00cb7bea1d6',
    ONCE: '1f9a6d4d8fcffac8c2b7a07ea5a33878a13701268d989bf756502cc1db452cff',
}
# The compiler discards an unused declaration. Each retained call has a
# specific diagnostic identity, including through a transitive crate.
OPERATIONS = {
    THREAD: (
        ('Err(io::Error::UNSUPPORTED_PLATFORM)', 'thread_spawn'),
        ('// do nothing', 'thread_yield'),
        ('panic!("can\'t sleep");', 'thread_sleep'),
    ),
    PARK: (
        ('pub unsafe fn park(self: Pin<&Self>) {}', 'thread_park'),
        ('pub unsafe fn park_timeout(self: Pin<&Self>, _dur: Duration) {}', 'thread_park_timeout'),
        ('pub fn unpark(self: Pin<&Self>) {}', 'thread_unpark'),
    ),
    CONDVAR: (
        ('panic!("condvar wait not supported")', 'condvar_wait'),
        ('sleep(dur);\n        false', 'condvar_wait_timeout'),
        ('pub fn notify_one(&self) {}', 'condvar_notify_one'),
        ('pub fn notify_all(&self) {}', 'condvar_notify_all'),
    ),
    ONCE: (('panic!("not implementable on this target");', 'once_wait'),),
}


def overlay(original):
    result = {}
    for name, operations in OPERATIONS.items():
        raw = original[name]
        require(hashlib.sha256(raw).hexdigest() == PREIMAGES[name], 'rust-single-root-original-source')
        source = raw.decode()
        declarations = []
        for before, operation in operations:
            require(source.count(before) == 1, 'rust-single-root-operation-preimage')
            call = 'unsafe { ' + operation + '() }'
            after = before[:-2] + '{ ' + call + ' }' if before.endswith('{}') else call
            source = source.replace(before, after)
            declarations.append('    fn ' + operation + '() -> !;')
        if name == THREAD:
            previous = 'Err(io::Error::UNKNOWN_THREAD_COUNT)'
            require(source.count(previous) == 1, 'rust-single-root-parallelism-preimage')
            source = source.replace(previous, 'Ok(NonZero::new(1).unwrap())')
        if name == CONDVAR:
            source = source.replace('use crate::thread::sleep;\n', '').replace('dur: Duration', '_dur: Duration')
        result[name] = (source + '\n#[link(wasm_import_module = "' + MARKER + '")]\nunsafe extern "C" {\n'
                        + '\n'.join(declarations) + '\n}\n').encode()
    # Upstream stores TLS in instance statics on this target and has no
    # thread-exit destructor. Keep that representation only when T has no
    # destructor. A returning declaration preserves later reachable worker calls
    # in the refusal report. For scalar locals the guard monomorphizes away.
    tls = original[TLS]
    require(hashlib.sha256(tls).hexdigest() == PREIMAGES[TLS], 'rust-single-root-original-tls')
    eager = '&__RUST_STD_INTERNAL_VAL.value'
    lazy = "pub fn get(&'static self, i: Option<&mut Option<T>>, f: impl FnOnce() -> T) -> *const T {"
    source = tls.decode()
    require(source.count(eager) == source.count(lazy) == 1, 'rust-single-root-tls-accessors')
    source = source.replace(eager, '__RUST_STD_INTERNAL_VAL.single_root_value()')
    source = source.replace(lazy, lazy + '\n        check_single_root_tls::<T>();')
    source += '''
impl<T> EagerStorage<T> {
    #[inline]
    pub fn single_root_value(&'static self) -> *const T {
        check_single_root_tls::<T>();
        &self.value
    }
}

#[inline]
fn check_single_root_tls<T>() {
    if crate::mem::needs_drop::<T>() {
        unsafe { tls_destructor() }
    }
}
'''
    result[TLS] = (source + '\n#[link(wasm_import_module = "' + MARKER + '")]\n'
                   + 'unsafe extern "C" { fn tls_destructor(); }\n').encode()
    return result
