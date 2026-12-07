// SPDX-License-Identifier: MIT OR Apache-2.0
//! Allocation-free lifecycle and indexed deadline heap for the selected timer PAL.
//!
//! This module contains no callbacks, owners, clocks or engine calls. The driver
//! makes a bounded Copy-only transition here, releases its borrow, and only then
//! performs admission, suspension or a Waker operation. A slot is not reusable
//! until BOTH its public handle and every in-flight callback have retired.

/// The selected profile's fixed bound, not a second activation resource budget.
pub(crate) const MAX_TIMERS: usize = 64;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Key {
    slot: usize,
    serial: u64,
}
impl Key {
    pub(crate) fn slot(self) -> usize {
        self.slot
    }
    pub(crate) fn serial(self) -> u64 {
        self.serial
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Error {
    Full,
    Stale,
    Busy,
    Overflow,
    ClockRegressed,
    InvalidTransition,
    DriverFailed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Readiness {
    Pending,
    Ready,
    Failed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Progress {
    Pending,
    Quiescent,
    Empty,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Reserved,
    Armed { deadline: u64 },
    Ready,
    Failed,
    Cancelled,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Driver {
    Idle,
    Starting(u64),
    Running(u64),
    Parking { generation: u64, turn: u64 },
    Failing(u64),
}

/// One idle-wait publication, not just a reusable worker generation. A copied
/// ticket from a previous idle turn cannot finish a later wait on that worker.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct IdleWait {
    generation: u64,
    turn: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Entry {
    serial: u64,
    revision: u64,
    phase: Phase,
    /// A callback can coexist with a rearmed revision or a cancelled handle.
    dispatch: Option<u64>,
    cancelling: bool,
    live: bool,
    heap_position: usize,
}

/// An affine operation identity. Copying it does not permit completing it twice.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Dispatch {
    key: Key,
    revision: u64,
}
impl Dispatch {
    pub(crate) fn key(self) -> Key {
        self.key
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Cancellation {
    key: Key,
}
impl Cancellation {
    pub(crate) fn key(self) -> Key {
        self.key
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Rearm {
    key: Key,
    revision: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Snapshot {
    pub(crate) retained: usize,
    pub(crate) reserved: usize,
    pub(crate) armed: usize,
    pub(crate) ready: usize,
    pub(crate) failed: usize,
    pub(crate) callbacks: usize,
    pub(crate) cancellations: usize,
    pub(crate) driver_live: bool,
    pub(crate) idle_wait: bool,
    pub(crate) stop_requested: bool,
}

/// A fixed indexed binary heap. Reset/cancel physically remove the old heap
/// entry instead of accumulating tombstones proportional to reset history.
pub(crate) struct Registry<const N: usize = MAX_TIMERS> {
    entries: [Option<Entry>; N],
    heap: [usize; N],
    heap_len: usize,
    serial: u64,
    driver_serial: u64,
    driver: Driver,
    stop_requested: Option<u64>,
    last_now: Option<u64>,
    epoch: u64,
}

impl<const N: usize> Registry<N> {
    pub(crate) const fn new() -> Self {
        Self {
            entries: [None; N],
            heap: [0; N],
            heap_len: 0,
            serial: 0,
            driver_serial: 0,
            driver: Driver::Idle,
            stop_requested: None,
            last_now: None,
            epoch: 0,
        }
    }

    fn entry(&self, key: Key) -> Result<&Entry, Error> {
        self.entries
            .get(key.slot)
            .and_then(Option::as_ref)
            .filter(|entry| entry.serial == key.serial)
            .ok_or(Error::Stale)
    }

    fn live(&self, key: Key) -> Result<&Entry, Error> {
        let entry = self.entry(key)?;
        if !entry.live {
            return Err(Error::Stale);
        }
        Ok(entry)
    }

    fn entry_mut(&mut self, key: Key) -> Result<&mut Entry, Error> {
        self.entry(key)?;
        Ok(self.entries[key.slot].as_mut().unwrap())
    }

    fn next_epoch(&self) -> Result<u64, Error> {
        self.epoch.checked_add(1).ok_or(Error::Overflow)
    }

    pub(crate) fn epoch(&self) -> u64 {
        self.epoch
    }

    /// Check time BEFORE changing any entry. Saturating a regressed clock into
    /// apparent elapsed success would conceal a broken monotonic host contract.
    pub(crate) fn observe(&mut self, now: u64) -> Result<(), Error> {
        if self.last_now.is_some_and(|last| now < last) {
            return Err(Error::ClockRegressed);
        }
        self.last_now = Some(now);
        Ok(())
    }

    pub(crate) fn deadline(&mut self, now: u64, delay: u64) -> Result<u64, Error> {
        self.observe(now)?;
        now.checked_add(delay).ok_or(Error::Overflow)
    }

    /// Capacity is claimed before any broker call or Waker allocation. Reserved
    /// entries remain visible to drain while admission is in flight.
    pub(crate) fn reserve(&mut self) -> Result<Key, Error> {
        if matches!(self.driver, Driver::Failing(_)) {
            return Err(Error::DriverFailed);
        }
        let slot = self
            .entries
            .iter()
            .position(Option::is_none)
            .ok_or(Error::Full)?;
        let serial = self.serial.checked_add(1).ok_or(Error::Overflow)?;
        let epoch = self.next_epoch()?;
        self.entries[slot] = Some(Entry {
            serial,
            revision: 1,
            phase: Phase::Reserved,
            dispatch: None,
            cancelling: false,
            live: true,
            heap_position: N,
        });
        self.serial = serial;
        // A newly accepted reservation invalidates an earlier empty-work drain
        // decision. Admission may suspend before it can publish its deadline.
        self.stop_requested = None;
        self.epoch = epoch;
        Ok(Key { slot, serial })
    }

    pub(crate) fn abort(&mut self, key: Key) -> Result<(), Error> {
        let entry = self.entry(key)?;
        if entry.phase != Phase::Reserved || !entry.live {
            return Err(Error::InvalidTransition);
        }
        let epoch = self.next_epoch()?;
        self.entries[key.slot] = None;
        self.epoch = epoch;
        Ok(())
    }

    pub(crate) fn commit(&mut self, key: Key, deadline: u64) -> Result<(), Error> {
        if matches!(self.driver, Driver::Failing(_)) {
            return Err(Error::DriverFailed);
        }
        if self.live(key)?.phase != Phase::Reserved {
            return Err(Error::InvalidTransition);
        }
        let epoch = self.next_epoch()?;
        self.entry_mut(key)?.phase = Phase::Armed { deadline };
        self.insert(key.slot);
        self.epoch = epoch;
        Ok(())
    }

    /// Public bridge keys resolve only live handles, never a cancelled slot
    /// which remains pinned solely by an old callback's stack frame.
    pub(crate) fn resolve(&self, serial: u64) -> Result<Key, Error> {
        self.entries
            .iter()
            .enumerate()
            .find_map(|(slot, entry)| {
                entry
                    .filter(|entry| entry.serial == serial && entry.live)
                    .map(|_| Key { slot, serial })
            })
            .ok_or(Error::Stale)
    }

    pub(crate) fn readiness(&self, key: Key) -> Result<Readiness, Error> {
        match self.live(key)?.phase {
            Phase::Armed { .. } => Ok(Readiness::Pending),
            Phase::Ready => Ok(Readiness::Ready),
            Phase::Failed => Ok(Readiness::Failed),
            Phase::Reserved => Err(Error::Busy),
            Phase::Cancelled => Err(Error::Stale),
        }
    }

    pub(crate) fn prepare_rearm(&self, key: Key) -> Result<Rearm, Error> {
        if matches!(self.driver, Driver::Failing(_)) {
            return Err(Error::DriverFailed);
        }
        let entry = self.live(key)?;
        match entry.phase {
            Phase::Armed { .. } | Phase::Ready => {}
            Phase::Failed => return Err(Error::DriverFailed),
            _ => return Err(Error::InvalidTransition),
        }
        entry.revision.checked_add(1).ok_or(Error::Overflow)?;
        self.next_epoch()?;
        Ok(Rearm {
            key,
            revision: entry.revision,
        })
    }

    /// A host admission can allow the OLD revision to fire. Its firing does not
    /// invalidate rearm. Another rearm does, and cannot overwrite a newer timer.
    pub(crate) fn rearm(&mut self, request: Rearm, deadline: u64) -> Result<(), Error> {
        let expected = self.prepare_rearm(request.key)?;
        if expected != request {
            return Err(Error::Stale);
        }
        let epoch = self.next_epoch()?;
        if matches!(self.entry(request.key)?.phase, Phase::Armed { .. }) {
            self.remove(request.key.slot);
        }
        let entry = self.entry_mut(request.key)?;
        entry.revision += 1; // checked by prepare_rearm above
        entry.phase = Phase::Armed { deadline };
        self.stop_requested = None;
        self.insert(request.key.slot);
        self.epoch = epoch;
        Ok(())
    }

    pub(crate) fn next_deadline(&self) -> Option<u64> {
        (self.heap_len != 0).then(|| self.order(self.heap[0]).0)
    }

    pub(crate) fn begin_fire(&mut self, now: u64) -> Result<Option<Dispatch>, Error> {
        if matches!(self.driver, Driver::Failing(_)) {
            return Err(Error::DriverFailed);
        }
        self.observe(now)?;
        let Some(deadline) = self.next_deadline() else {
            return Ok(None);
        };
        if now < deadline {
            return Ok(None);
        }
        self.dispatch_first(false).map(Some)
    }

    fn dispatch_first(&mut self, failed: bool) -> Result<Dispatch, Error> {
        let slot = self.heap[0];
        let entry = self.entries[slot].unwrap();
        if entry.dispatch.is_some() || entry.cancelling || !entry.live {
            return Err(Error::Busy);
        }
        let epoch = self.next_epoch()?;
        self.remove(slot);
        let entry = self.entries[slot].as_mut().unwrap();
        entry.phase = if failed { Phase::Failed } else { Phase::Ready };
        entry.dispatch = Some(entry.revision);
        self.epoch = epoch;
        Ok(Dispatch {
            key: Key {
                slot,
                serial: entry.serial,
            },
            revision: entry.revision,
        })
    }

    /// Publication precedes Waker invocation. Finishing an older callback never
    /// overwrites a reset performed by that callback or by a resumed sibling.
    pub(crate) fn finish_fire(&mut self, dispatch: Dispatch) -> Result<bool, Error> {
        let entry = self.entry(dispatch.key)?;
        if entry.dispatch != Some(dispatch.revision) {
            return Err(Error::Stale);
        }
        let epoch = self.next_epoch()?;
        self.entry_mut(dispatch.key)?.dispatch = None;
        let retired = self.retire_if_unused(dispatch.key);
        self.epoch = epoch;
        Ok(retired)
    }

    pub(crate) fn begin_cancel(&mut self, key: Key) -> Result<Cancellation, Error> {
        let entry = self.live(key)?;
        if entry.phase == Phase::Reserved || entry.cancelling {
            return Err(Error::InvalidTransition);
        }
        let armed = matches!(entry.phase, Phase::Armed { .. });
        let epoch = self.next_epoch()?;
        if armed {
            self.remove(key.slot);
        }
        let entry = self.entry_mut(key)?;
        entry.live = false;
        entry.phase = Phase::Cancelled;
        entry.cancelling = true;
        // Cancellation can suspend in a destructor/settlement after root has
        // already requested an idle stop. Revoke that empty-work observation:
        // the worker may park again, and a fresh root scan after cleanup must
        // publish a NEW notification rather than deduplicating the old one.
        self.stop_requested = None;
        self.epoch = epoch;
        Ok(Cancellation { key })
    }

    pub(crate) fn finish_cancel(&mut self, cancellation: Cancellation) -> Result<bool, Error> {
        let entry = self.entry(cancellation.key)?;
        if entry.live || !entry.cancelling || entry.phase != Phase::Cancelled {
            return Err(Error::Stale);
        }
        let epoch = self.next_epoch()?;
        self.entry_mut(cancellation.key)?.cancelling = false;
        let retired = self.retire_if_unused(cancellation.key);
        self.epoch = epoch;
        Ok(retired)
    }

    fn retire_if_unused(&mut self, key: Key) -> bool {
        let entry = self.entry(key).unwrap();
        if !entry.live && !entry.cancelling && entry.dispatch.is_none() {
            assert_eq!(entry.heap_position, N);
            self.entries[key.slot] = None;
            true
        } else {
            false
        }
    }

    /// At most one canonical driver runs. A Starting record is published before
    /// actual thread admission; another caller must not start a second worker.
    pub(crate) fn reserve_driver(&mut self) -> Result<Option<u64>, Error> {
        if self.heap_len == 0 || !matches!(self.driver, Driver::Idle) {
            return Ok(None);
        }
        let generation = self.driver_serial.checked_add(1).ok_or(Error::Overflow)?;
        let epoch = self.next_epoch()?;
        self.driver_serial = generation;
        self.driver = Driver::Starting(generation);
        self.stop_requested = None;
        self.epoch = epoch;
        Ok(Some(generation))
    }

    pub(crate) fn driver_started(&mut self, generation: u64) -> Result<(), Error> {
        if self.driver != Driver::Starting(generation) {
            return Err(Error::Stale);
        }
        let epoch = self.next_epoch()?;
        self.driver = Driver::Running(generation);
        self.epoch = epoch;
        Ok(())
    }

    pub(crate) fn driver_stopped(&mut self, generation: u64) -> Result<(), Error> {
        if self.driver != Driver::Running(generation) {
            return Err(Error::Stale);
        }
        if self.heap_len != 0 {
            return Err(Error::Busy);
        }
        let epoch = self.next_epoch()?;
        self.driver = Driver::Idle;
        self.stop_requested = None;
        self.epoch = epoch;
        Ok(())
    }

    /// Publish idle intent BEFORE the untimed Wait owner is admitted. No timer
    /// is created for standby; this exact worker remains real live infrastructure.
    pub(crate) fn begin_idle(&mut self, generation: u64) -> Result<IdleWait, Error> {
        if self.driver != Driver::Running(generation) {
            return Err(Error::Stale);
        }
        if self.heap_len != 0 {
            return Err(Error::Busy);
        }
        let turn = self.next_epoch()?;
        self.driver = Driver::Parking { generation, turn };
        self.epoch = turn;
        Ok(IdleWait { generation, turn })
    }

    fn idle_matches(&self, wait: IdleWait) -> bool {
        self.driver
            == Driver::Parking {
                generation: wait.generation,
                turn: wait.turn,
            }
    }

    /// Recheck AFTER queue publication. Admission may have yielded while the
    /// queue was empty, so notification alone cannot close this race. Even an
    /// insert-then-cancel invalidates the ticket's original empty observation.
    pub(crate) fn idle_unchanged(&self, wait: IdleWait) -> Result<bool, Error> {
        if !self.idle_matches(wait) {
            return Err(Error::Stale);
        }
        Ok(self.epoch == wait.turn && self.heap_len == 0 && self.stop_requested.is_none())
    }

    /// The caller must retire the real WaitLease before acknowledging its
    /// idle turn. This state transition cannot settle a Task, frame, or TLS.
    pub(crate) fn end_idle(&mut self, wait: IdleWait) -> Result<(), Error> {
        if !self.idle_matches(wait) {
            return Err(Error::Stale);
        }
        let epoch = self.next_epoch()?;
        self.driver = Driver::Running(wait.generation);
        self.epoch = epoch;
        Ok(())
    }

    fn work_pending(&self) -> bool {
        self.entries.iter().flatten().any(|entry| {
            matches!(entry.phase, Phase::Reserved | Phase::Armed { .. })
                || entry.dispatch.is_some()
                || entry.cancelling
        })
    }

    /// Root drain may close idle infrastructure, never unfinished accepted
    /// work. Return true only for the first publication: the caller then wakes
    /// the private queue outside this Copy boundary and reports Pending.
    pub(crate) fn request_idle_stop(&mut self) -> Result<bool, Error> {
        if self.work_pending() {
            return Ok(false);
        }
        let generation = match self.driver {
            Driver::Starting(generation)
            | Driver::Running(generation)
            | Driver::Parking { generation, .. } => generation,
            Driver::Idle | Driver::Failing(_) => return Ok(false),
        };
        if self.stop_requested == Some(generation) {
            return Ok(false);
        }
        let epoch = self.next_epoch()?;
        self.stop_requested = Some(generation);
        self.epoch = epoch;
        Ok(true)
    }

    /// Only the actual running worker can consume its close request, after
    /// its idle Wait has returned and been unlinked. New reservations/rearms
    /// revoke that request and are processed by this worker instead of being
    /// dropped or requiring a second worker during the first one's return.
    pub(crate) fn stop_if_requested(&mut self, generation: u64) -> Result<bool, Error> {
        if self.driver != Driver::Running(generation) {
            return Err(Error::Stale);
        }
        if self.stop_requested != Some(generation) || self.work_pending() {
            return Ok(false);
        }
        self.driver_stopped(generation)?;
        Ok(true)
    }

    pub(crate) fn driver_spawn_failed(&mut self, generation: u64) -> Result<(), Error> {
        if self.driver != Driver::Starting(generation) {
            return Err(Error::Stale);
        }
        let epoch = self.next_epoch()?;
        self.driver = Driver::Failing(generation);
        self.stop_requested = None;
        self.epoch = epoch;
        Ok(())
    }

    pub(crate) fn begin_failure(&mut self, generation: u64) -> Result<Option<Dispatch>, Error> {
        if self.driver != Driver::Failing(generation) {
            return Err(Error::Stale);
        }
        if self.heap_len == 0 {
            return Ok(None);
        }
        self.dispatch_first(true).map(Some)
    }

    pub(crate) fn failure_drained(&mut self, generation: u64) -> Result<(), Error> {
        if self.driver != Driver::Failing(generation) {
            return Err(Error::Stale);
        }
        if self.heap_len != 0
            || self
                .entries
                .iter()
                .flatten()
                .any(|entry| entry.dispatch.is_some())
        {
            return Err(Error::Busy);
        }
        let epoch = self.next_epoch()?;
        self.driver = Driver::Idle;
        self.stop_requested = None;
        self.epoch = epoch;
        Ok(())
    }

    pub(crate) fn progress(&self) -> Progress {
        if self.driver != Driver::Idle || self.work_pending() {
            Progress::Pending
        } else if self.entries.iter().any(Option::is_some) {
            Progress::Quiescent
        } else {
            Progress::Empty
        }
    }

    pub(crate) fn snapshot(&self) -> Snapshot {
        let mut result = Snapshot {
            retained: 0,
            reserved: 0,
            armed: 0,
            ready: 0,
            failed: 0,
            callbacks: 0,
            cancellations: 0,
            driver_live: self.driver != Driver::Idle,
            idle_wait: matches!(self.driver, Driver::Parking { .. }),
            stop_requested: self.stop_requested.is_some(),
        };
        for entry in self.entries.iter().flatten() {
            result.retained += 1;
            result.reserved += usize::from(entry.phase == Phase::Reserved);
            result.armed += usize::from(matches!(entry.phase, Phase::Armed { .. }));
            result.ready += usize::from(entry.phase == Phase::Ready);
            result.failed += usize::from(entry.phase == Phase::Failed);
            result.callbacks += usize::from(entry.dispatch.is_some());
            result.cancellations += usize::from(entry.cancelling);
        }
        result
    }

    fn order(&self, slot: usize) -> (u64, u64) {
        let entry = self.entries[slot].as_ref().unwrap();
        let Phase::Armed { deadline } = entry.phase else {
            panic!("non-armed timer in deadline heap")
        };
        (deadline, entry.serial)
    }

    fn swap(&mut self, a: usize, b: usize) {
        self.heap.swap(a, b);
        self.entries[self.heap[a]].as_mut().unwrap().heap_position = a;
        self.entries[self.heap[b]].as_mut().unwrap().heap_position = b;
    }

    fn up(&mut self, mut position: usize) {
        while position != 0 {
            let parent = (position - 1) / 2;
            if self.order(self.heap[parent]) <= self.order(self.heap[position]) {
                break;
            }
            self.swap(position, parent);
            position = parent;
        }
    }

    fn down(&mut self, mut position: usize) {
        loop {
            let left = position * 2 + 1;
            if left >= self.heap_len {
                break;
            }
            let right = left + 1;
            let child = if right < self.heap_len
                && self.order(self.heap[right]) < self.order(self.heap[left])
            {
                right
            } else {
                left
            };
            if self.order(self.heap[position]) <= self.order(self.heap[child]) {
                break;
            }
            self.swap(position, child);
            position = child;
        }
    }

    fn insert(&mut self, slot: usize) {
        assert!(self.heap_len < N);
        assert_eq!(self.entries[slot].unwrap().heap_position, N);
        let position = self.heap_len;
        self.heap[position] = slot;
        self.entries[slot].as_mut().unwrap().heap_position = position;
        self.heap_len += 1;
        self.up(position);
    }

    fn remove(&mut self, slot: usize) {
        let position = self.entries[slot].unwrap().heap_position;
        assert!(position < self.heap_len && self.heap[position] == slot);
        self.heap_len -= 1;
        self.entries[slot].as_mut().unwrap().heap_position = N;
        if position == self.heap_len {
            return;
        }
        self.heap[position] = self.heap[self.heap_len];
        self.entries[self.heap[position]]
            .as_mut()
            .unwrap()
            .heap_position = position;
        if position != 0
            && self.order(self.heap[position]) < self.order(self.heap[(position - 1) / 2])
        {
            self.up(position);
        } else {
            self.down(position);
        }
    }

    /// A bounded independent invariant audit used by native/model controls. It
    /// is not a replacement for the host's authoritative owner observations.
    pub(crate) fn consistent(&self) -> bool {
        if self.heap_len > N {
            return false;
        }
        if let Some(requested) = self.stop_requested {
            let current = match self.driver {
                Driver::Starting(g)
                | Driver::Running(g)
                | Driver::Parking { generation: g, .. } => g,
                _ => return false,
            };
            if requested != current {
                return false;
            }
        }
        let mut seen = [false; N];
        for position in 0..self.heap_len {
            let slot = self.heap[position];
            if slot >= N || seen[slot] {
                return false;
            }
            seen[slot] = true;
            let Some(entry) = self.entries[slot] else {
                return false;
            };
            if !entry.live
                || entry.cancelling
                || entry.heap_position != position
                || !matches!(entry.phase, Phase::Armed { .. })
            {
                return false;
            }
            if position != 0 && self.order(self.heap[(position - 1) / 2]) > self.order(slot) {
                return false;
            }
        }
        self.entries
            .iter()
            .enumerate()
            .all(|(slot, entry)| match entry {
                None => !seen[slot],
                Some(entry) => {
                    entry.serial != 0
                        && entry.revision != 0
                        && (matches!(entry.phase, Phase::Armed { .. }) == seen[slot])
                        && (seen[slot] || entry.heap_position == N)
                        && (entry.live || entry.cancelling || entry.dispatch.is_some())
                        && (entry.live || entry.phase == Phase::Cancelled)
                        && (!entry.cancelling || !entry.live)
                }
            })
    }
}
