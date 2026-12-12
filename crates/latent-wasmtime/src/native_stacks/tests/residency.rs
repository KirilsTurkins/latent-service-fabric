//! Current-thread Wasmtime tests only. Never aggregate unrelated activation owners.
use std::cell::Cell;

#[derive(Clone, Copy, Default)]
struct Totals {
    retired: usize,
    usable: usize,
    resident: usize,
    incomplete: bool,
}

thread_local! {
    static SAMPLE: Cell<Option<Totals>> = const { Cell::new(None) };
}

pub(in crate::native_stacks) fn enabled() -> bool {
    SAMPLE.with(|cell| cell.get().is_some())
}

pub(in crate::native_stacks) fn record(usable: usize, resident: usize, complete: bool) {
    SAMPLE.with(|cell| {
        if let Some(mut sample) = cell.get() {
            sample.retired += 1;
            sample.usable += usable;
            sample.resident += resident;
            sample.incomplete |= !complete || resident > usable || resident == 0;
            cell.set(Some(sample));
        }
    });
}

pub(super) struct Capture;

impl Capture {
    pub(super) fn start() -> Self {
        assert!(!enabled());
        SAMPLE.with(|cell| cell.set(Some(Totals::default())));
        Self
    }

    pub(super) fn finish(self, case: &str, mappings: usize) {
        let totals = SAMPLE.with(Cell::take).unwrap();
        assert!(!totals.incomplete);
        assert_eq!(totals.retired, mappings);
        assert_eq!(totals.usable, mappings * 64 * 1024);
        // Sum of per-mapping observations before unmap, not a simultaneous peak.
        println!(
            "native-stack case={case} retired={} usable_bytes={} resident_bytes_at_release={}",
            totals.retired, totals.usable, totals.resident
        );
    }
}

impl Drop for Capture {
    fn drop(&mut self) {
        SAMPLE.with(|cell| cell.set(None));
    }
}
