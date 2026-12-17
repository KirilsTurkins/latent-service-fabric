//! Fixed backing for the unprivileged Linux provider test process. No client
//! request, including realloc, may spill over to the peer's system allocator.
use super::client_profile::{CONNECTION_ALLOWANCE, ROOT_ALLOWANCE};
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::{Cell, UnsafeCell};
use std::sync::atomic::{AtomicBool, Ordering};

const UNIT: usize = 16;
const DNS_ALLOWANCE: usize = latent_network::dns::RESOLUTION_BYTES;

struct Usage {
    live: usize,
    peak: usize,
    exchange_peak: usize,
    refused: usize,
}

struct Map<const WORDS: usize> {
    bits: [u64; WORDS],
    usage: Usage,
}

impl<const WORDS: usize> Map<WORDS> {
    fn change(&mut self, start: usize, units: usize, allocate: bool) {
        for index in start..start + units {
            let bit = 1u64 << (index % 64);
            let word = &mut self.bits[index / 64];
            if (*word & bit != 0) == allocate {
                std::process::abort();
            }
            *word ^= bit;
        }
        let bytes = units * UNIT;
        if allocate {
            self.usage.live += bytes;
            self.usage.peak = self.usage.peak.max(self.usage.live);
        } else {
            self.usage.live -= bytes;
        }
    }

    fn find(&self, capacity: usize, units: usize, stride: usize) -> Option<usize> {
        let last = capacity.checked_sub(units)?;
        let mut start = 0;
        while start <= last {
            // Skip the entire occupied prefix through the first conflict.
            let conflict = (start..start + units)
                .find(|&index| self.bits[index / 64] & (1u64 << (index % 64)) != 0);
            let Some(index) = conflict else {
                return Some(start);
            };
            let occupied = (self.bits[index / 64] >> (index % 64)).trailing_ones() as usize;
            start = (index + occupied).next_multiple_of(stride);
        }
        None
    }
}

// The data starts at a page boundary. Charge the bitmap, lock, counters and
// padding to the SAME reservation as the payload. Only the map is borrowed
// mutably while clients may hold disjoint live allocations.
#[repr(C, align(4096))]
struct Arena<const BYTES: usize, const WORDS: usize> {
    data: UnsafeCell<[u8; BYTES]>,
    map: UnsafeCell<Map<WORDS>>,
    locked: AtomicBool,
}

// SAFETY: all bitmap/usage access is serialized by the lock. Allocations own
// disjoint units until dealloc, even when freed on another thread.
unsafe impl<const B: usize, const W: usize> Sync for Arena<B, W> {}

trait Storage: Sync {
    fn take(&self, layout: Layout) -> *mut u8;
    fn contains(&self, ptr: *mut u8) -> bool;
    fn release(&self, ptr: *mut u8, layout: Layout) -> bool;
    fn check(&self, used: bool, refused: usize);
}

impl<const B: usize, const W: usize> Arena<B, W> {
    fn with_map<T>(&self, f: impl FnOnce(&mut Map<W>) -> T) -> T {
        while self.locked.swap(true, Ordering::Acquire) {
            std::hint::spin_loop();
        }
        // SAFETY: only this thread holds the lock. Never call the allocator
        // or run application code from inside the critical section.
        let result = f(unsafe { &mut *self.map.get() });
        self.locked.store(false, Ordering::Release);
        result
    }
}

impl<const B: usize, const W: usize> Storage for Arena<B, W> {
    fn take(&self, layout: Layout) -> *mut u8 {
        self.with_map(|map| {
            let units = layout.size().div_ceil(UNIT);
            let stride = layout.align().div_ceil(UNIT);
            if layout.align() <= 4096 {
                if let Some(start) = map.find(B / UNIT, units, stride) {
                    map.change(start, units, true);
                    return self.data.get().cast::<u8>().wrapping_add(start * UNIT);
                }
            }
            map.usage.refused += 1;
            std::ptr::null_mut()
        })
    }

    fn contains(&self, ptr: *mut u8) -> bool {
        ptr.addr().wrapping_sub(self.data.get().addr()) < B
    }

    fn release(&self, ptr: *mut u8, layout: Layout) -> bool {
        let offset = ptr.addr().wrapping_sub(self.data.get().addr());
        if offset >= B {
            return false;
        }
        self.with_map(|map| {
            let units = layout.size().div_ceil(UNIT);
            if !offset.is_multiple_of(UNIT) || units > (B - offset) / UNIT {
                std::process::abort();
            }
            map.change(offset / UNIT, units, false);
        });
        true
    }

    fn check(&self, used: bool, refused: usize) {
        let valid = self.with_map(|map| {
            if used && refused == 1 {
                map.usage.exchange_peak = map.usage.peak;
            }
            map.bits.iter().all(|word| *word == 0)
                && map.usage.live == 0
                && map.usage.refused == refused
                && map.usage.peak <= B
                && (map.usage.peak != 0) == used
        });
        assert!(valid);
    }
}

macro_rules! arena {
    ($name:ident, $limit:ident) => {
        static $name: Arena<{ $limit - $limit / (UNIT * 8) - 64 }, { $limit / (UNIT * 64) }> =
            Arena {
                data: UnsafeCell::new([0; $limit - $limit / (UNIT * 8) - 64]),
                map: UnsafeCell::new(Map {
                    bits: [0; $limit / (UNIT * 64)],
                    usage: Usage {
                        live: 0,
                        peak: 0,
                        exchange_peak: 0,
                        refused: 0,
                    },
                }),
                locked: AtomicBool::new(false),
            };
        const _: () = assert!(size_of_val(&$name) == $limit && $limit.is_multiple_of(4096));
    };
}

arena!(ROOTS, ROOT_ALLOWANCE);
arena!(STREAM, CONNECTION_ALLOWANCE);
arena!(DNS, DNS_ALLOWANCE);

/// Read before the synthetic resize control, in rounded payload bytes.
#[no_mangle]
pub extern "C" fn lsf_provider_peak(index: u32) -> u64 {
    match index {
        0 => ROOTS.with_map(|m| m.usage.exchange_peak as u64),
        1 => STREAM.with_map(|m| m.usage.exchange_peak as u64),
        2 => DNS.with_map(|m| m.usage.exchange_peak as u64),
        _ => u64::MAX,
    }
}

type Owner = Option<&'static dyn Storage>;
thread_local! {
    static OWNER: Cell<Owner> = const { Cell::new(None) };
}

fn scoped<T>(owner: Owner, f: impl FnOnce() -> T) -> T {
    struct Restore(Owner);
    impl Drop for Restore {
        fn drop(&mut self) {
            OWNER.set(self.0);
        }
    }
    let _guard = Restore(OWNER.replace(owner));
    f()
}

pub(super) fn peer<T>(f: impl FnOnce() -> T) -> T {
    scoped(None, f)
}

pub(super) fn trust<T>(f: impl FnOnce() -> T) -> T {
    scoped(Some(&ROOTS), f)
}

pub(super) fn qualify(f: impl FnOnce() -> bool) -> bool {
    measured(
        &[(&ROOTS, ROOT_ALLOWANCE), (&STREAM, CONNECTION_ALLOWANCE)],
        &STREAM,
        f,
    )
}

pub(super) fn resolver<T>(f: impl FnOnce() -> T) -> T {
    measured(&[(&DNS, DNS_ALLOWANCE)], &DNS, f)
}

fn measured<T>(
    budgets: &[(&'static dyn Storage, usize)],
    owner: &'static dyn Storage,
    f: impl FnOnce() -> T,
) -> T {
    for &(budget, limit) in budgets {
        // Even a request for the entire nominal allowance must fail because
        // its metadata also needs space.
        let rejected = scoped(Some(budget), || {
            Vec::<u8>::new().try_reserve_exact(limit).is_err()
        });
        assert!(rejected);
        budget.check(false, 1);
    }
    let passed = scoped(Some(owner), f);
    for &(budget, limit) in budgets {
        budget.check(true, 1);
        // Force a move outside the allocating scope. Failure to grow again
        // must preserve the allocation as well as its original contents.
        let mut bytes = scoped(Some(budget), || vec![0x51u8; 31]);
        peer(|| {
            bytes.reserve_exact(4096);
            assert!(budget.contains(bytes.as_mut_ptr()));
            assert!(bytes.try_reserve_exact(limit).is_err());
            assert_eq!(bytes.as_slice(), &[0x51; 31]);
            drop(bytes);
        });
        budget.check(true, 2);
    }
    passed
}

struct Tagged;
#[global_allocator]
static ALLOCATOR: Tagged = Tagged;

// SAFETY: the three arenas are static, non-overlapping and never freed. A
// pointer's range determines its original owner independently of current scope.
// Realloc reserves new space before copying or releasing the old one.
unsafe impl GlobalAlloc for Tagged {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        match OWNER.try_with(Cell::get).unwrap_or(None) {
            Some(owner) => owner.take(layout),
            None => System.alloc(layout),
        }
    }

    unsafe fn realloc(&self, ptr: *mut u8, old: Layout, size: usize) -> *mut u8 {
        let Ok(next) = Layout::from_size_align(size, old.align()) else {
            return std::ptr::null_mut();
        };
        let arenas: [&dyn Storage; 3] = [&STREAM, &ROOTS, &DNS];
        let new = match arenas.into_iter().find(|arena| arena.contains(ptr)) {
            Some(arena) => arena.take(next),
            None => self.alloc(next),
        };
        if !new.is_null() {
            std::ptr::copy_nonoverlapping(ptr, new, size.min(old.size()));
            self.dealloc(ptr, old);
        }
        new
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        if !STREAM.release(ptr, layout) && !ROOTS.release(ptr, layout) && !DNS.release(ptr, layout)
        {
            System.dealloc(ptr, layout);
        }
    }
}
