use super::client_profile::{CONNECTION_ALLOWANCE, ROOT_ALLOWANCE};
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering::SeqCst};

struct Budget {
    limit: usize,
    live: AtomicUsize,
    peak: AtomicUsize,
    refused: AtomicUsize,
}

impl Budget {
    const fn new(limit: usize) -> Self {
        Self {
            limit,
            live: AtomicUsize::new(0),
            peak: AtomicUsize::new(0),
            refused: AtomicUsize::new(0),
        }
    }

    fn reserve(&self, bytes: usize) -> bool {
        match self.live.fetch_update(SeqCst, SeqCst, |n| {
            n.checked_add(bytes).filter(|v| *v <= self.limit)
        }) {
            Ok(old) => {
                self.peak.fetch_max(old + bytes, SeqCst);
                true
            }
            Err(_) => {
                self.refused.fetch_add(1, SeqCst);
                false
            }
        }
    }
}

static ROOTS: Budget = Budget::new(ROOT_ALLOWANCE);
static STREAM: Budget = Budget::new(CONNECTION_ALLOWANCE);
static DNS: Budget = Budget::new(latent_network::dns::RESOLUTION_BYTES);
type Owner = Option<&'static Budget>;
thread_local! {
    static OWNER: std::cell::Cell<Owner> = const { std::cell::Cell::new(None) };
}

fn scoped<T>(owner: Owner, f: impl FnOnce() -> T) -> T {
    let old = OWNER.replace(owner);
    let result = f();
    OWNER.set(old);
    result
}

pub(super) fn peer<T>(f: impl FnOnce() -> T) -> T {
    scoped(None, f)
}

pub(super) fn trust<T>(f: impl FnOnce() -> T) -> T {
    scoped(Some(&ROOTS), f)
}

pub(super) fn qualify(f: impl FnOnce() -> bool) -> bool {
    measured(&[&ROOTS, &STREAM], &STREAM, f)
}

pub(super) fn resolver<T>(f: impl FnOnce() -> T) -> T {
    measured(&[&DNS], &DNS, f)
}

fn measured<T>(budgets: &[&'static Budget], owner: &'static Budget, f: impl FnOnce() -> T) -> T {
    for &budget in budgets {
        let rejected = scoped(Some(budget), || {
            Vec::<u8>::new()
                .try_reserve_exact(budget.limit + 1)
                .is_err()
        });
        assert!(rejected && budget.refused.load(SeqCst) == 1);
        assert_eq!(budget.live.load(SeqCst), 0);
    }
    let passed = scoped(Some(owner), f);
    for &budget in budgets {
        assert!((1..=budget.limit).contains(&budget.peak.load(SeqCst)));
        assert_eq!(budget.refused.load(SeqCst), 1);
        assert_eq!(budget.live.load(SeqCst), 0);
    }
    passed
}

struct Tagged;
#[global_allocator]
static ALLOCATOR: Tagged = Tagged;

unsafe impl GlobalAlloc for Tagged {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let Ok((full, offset)) = Layout::new::<Owner>().extend(layout) else {
            return std::ptr::null_mut();
        };
        let owner = OWNER.try_with(|x| x.get()).unwrap_or(None);
        if owner.is_some_and(|budget| !budget.reserve(full.size())) {
            return std::ptr::null_mut();
        }
        let base = System.alloc(full);
        if base.is_null() {
            if let Some(budget) = owner {
                budget.live.fetch_sub(full.size(), SeqCst);
            }
            return base;
        }
        base.cast::<Owner>().write(owner);
        base.add(offset)
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        let Ok((full, offset)) = Layout::new::<Owner>().extend(layout) else {
            std::process::abort();
        };
        let base = ptr.sub(offset);
        let owner = base.cast::<Owner>().read();
        System.dealloc(base, full);
        if let Some(budget) = owner {
            budget.live.fetch_sub(full.size(), SeqCst);
        }
    }
}
