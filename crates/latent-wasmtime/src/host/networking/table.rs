//! Fixed Store-local generations. Only the installed provider creates values;
//! a guessed/stale/foreign representation cannot insert or recover authority.
use latent_capabilities::broker::{
    io::{IoOutputChunk, IoOutputCopy},
    network::{nonblocking::ConnectAttempt, OutboundStream, StreamError, StreamErrorCode},
    CapabilitySession, SessionResourceTableReservation,
};
use latent_core::budget::HostMemoryReservation;
use std::sync::{
    atomic::{AtomicU32, Ordering},
    Arc,
};
const CAPACITY: usize = 8;
static NEXT_REP: AtomicU32 = AtomicU32::new(1);
#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Kind {
    Attempt,
    NamedAddress,
    Connection,
    Chunk,
}
pub(super) enum Value {
    Attempt(Box<dyn ConnectAttempt>),
    NamedAddress(
        super::named_ipv4::Reference,
        Box<dyn latent_capabilities::broker::network::named_ipv4::ResolvedAddress>,
    ),
    Connection(Box<dyn OutboundStream>),
    Chunk {
        value: IoOutputChunk,
        delivered: bool,
    },
}
struct Entry {
    rep: u32,
    guarded: bool,
    kind: Kind,
    value: Option<Value>,
}
#[derive(Default)]
pub(crate) struct Table {
    entries: Vec<Entry>,
    owner: Option<RowOwner>,
}
struct Rows {
    pending: [AtomicU32; CAPACITY],
    _memory: SessionResourceTableReservation,
    _native: HostMemoryReservation,
}

#[derive(Clone)]
struct RowOwner(Option<Arc<Rows>>);
impl std::ops::Deref for RowOwner {
    type Target = Rows;
    fn deref(&self) -> &Rows {
        self.0.as_deref().expect("live network table owner")
    }
}
impl Drop for RowOwner {
    fn drop(&mut self) {
        if let Some(owner) = self.0.take() {
            // Every clone follows this path. The final drop frees the actual
            // Arc backing before releasing the reservations inside its payload.
            drop(Arc::into_inner(owner));
        }
    }
}

/// Cancellation may race Store destruction. The original reservations and
/// cell remain live until the physical future ahead of this guard is dropped.
pub(super) struct Reservation {
    owner: RowOwner,
    index: usize,
    pub(super) rep: u32,
}
impl Drop for Reservation {
    fn drop(&mut self) {
        let _ = self.owner.pending[self.index].compare_exchange(
            self.rep,
            0,
            Ordering::AcqRel,
            Ordering::Acquire,
        );
    }
}
pub(super) struct Reserved<T> {
    pub(super) value: T,
    pub(super) row: Reservation,
}
fn invalid() -> StreamError {
    StreamError::new(StreamErrorCode::InvalidState)
}
impl Table {
    pub(super) fn initialize(&mut self, session: &CapabilitySession) -> Result<(), StreamError> {
        if !self.entries.is_empty() {
            return Ok(());
        }
        let bytes = CAPACITY * std::mem::size_of::<Entry>() + 4096;
        let memory = session.reserve_resource_table(bytes)?;
        let mut native = session.reserve_host_memory(bytes as u64)?;
        let mut entries = Vec::with_capacity(CAPACITY);
        if entries.capacity() != CAPACITY {
            return Err(StreamError::new(StreamErrorCode::Exhausted));
        }
        entries.resize_with(CAPACITY, || Entry {
            rep: 0,
            guarded: false,
            kind: Kind::Connection,
            value: None,
        });
        native.confirm();
        self.entries = entries;
        self.owner = Some(RowOwner(Some(Arc::new(Rows {
            pending: std::array::from_fn(|_| AtomicU32::new(0)),
            _memory: memory,
            _native: native,
        }))));
        Ok(())
    }
    pub(super) fn reserve(&mut self, kind: Kind) -> Result<u32, StreamError> {
        let owner = self.owner.as_ref().ok_or_else(invalid)?;
        let (_, entry) = self
            .entries
            .iter_mut()
            .enumerate()
            .find(|(i, e)| {
                e.rep == 0
                    || (e.guarded
                        && e.value.is_none()
                        && owner.pending[*i].load(Ordering::Acquire) == 0)
            })
            .ok_or_else(|| StreamError::new(StreamErrorCode::Exhausted))?;
        let rep = NEXT_REP
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |value| {
                value.checked_add(1)
            })
            .map_err(|_| StreamError::new(StreamErrorCode::Exhausted))?;
        entry.rep = rep;
        entry.guarded = false;
        entry.kind = kind;
        Ok(rep)
    }
    pub(super) fn reserve_guarded(&mut self, kind: Kind) -> Result<Reservation, StreamError> {
        let rep = self.reserve(kind)?;
        let (index, entry) = self
            .entries
            .iter_mut()
            .enumerate()
            .find(|(_, e)| e.rep == rep)
            .ok_or_else(invalid)?;
        let owner = self.owner.as_ref().ok_or_else(invalid)?;
        owner.pending[index].store(rep, Ordering::Release);
        entry.guarded = true;
        Ok(Reservation {
            owner: owner.clone(),
            index,
            rep,
        })
    }
    fn entry(&mut self, rep: u32, kind: Kind) -> Result<&mut Entry, StreamError> {
        self.entries
            .iter_mut()
            .find(|e| rep != 0 && e.rep == rep && e.kind == kind)
            .ok_or_else(invalid)
    }
    pub(super) fn put(&mut self, rep: u32, kind: Kind, value: Value) -> Result<(), StreamError> {
        if !matches!(
            (&value, kind),
            (Value::Attempt(_), Kind::Attempt)
                | (Value::Connection(_), Kind::Connection)
                | (Value::Chunk { .. }, Kind::Chunk)
                | (Value::NamedAddress(..), Kind::NamedAddress)
        ) {
            return Err(invalid());
        }
        let entry = self.entry(rep, kind)?;
        if entry.value.is_some() {
            return Err(invalid());
        }
        entry.value = Some(value);
        Ok(())
    }
    pub(super) fn connection(&self, rep: u32) -> Result<&dyn OutboundStream, StreamError> {
        let entry = self
            .entries
            .iter()
            .find(|entry| rep != 0 && entry.rep == rep && entry.kind == Kind::Connection)
            .ok_or_else(invalid)?;
        match &entry.value {
            Some(Value::Connection(connection)) => Ok(connection.as_ref()),
            _ => Err(invalid()),
        }
    }
    pub(super) fn attempt(&self, rep: u32) -> Result<&dyn ConnectAttempt, StreamError> {
        self.entries
            .iter()
            .find_map(|entry| match &entry.value {
                Some(Value::Attempt(attempt)) if rep != 0 && entry.rep == rep => {
                    Some(attempt.as_ref())
                }
                _ => None,
            })
            .ok_or_else(invalid)
    }
    /// Keep room for v1 resources. Pending lookups count until the original
    /// future's guard is dropped, including when a guest cancels its waiter.
    pub(super) fn reserve_address(&mut self) -> Result<Reservation, StreamError> {
        let now = std::time::Instant::now();
        let owner = self.owner.as_ref().ok_or_else(invalid)?;
        let mut occupied = 0;
        for (index, row) in self.entries.iter_mut().enumerate() {
            if row.kind != Kind::NamedAddress || row.rep == 0 {
                continue;
            }
            if matches!(&row.value, Some(Value::NamedAddress(_, record)) if now >= record.valid_until())
            {
                row.value = None;
                row.rep = 0;
            } else if row.value.is_some() || owner.pending[index].load(Ordering::Acquire) != 0 {
                occupied += 1;
            }
        }
        if occupied >= CAPACITY / 2 {
            return Err(StreamError::new(StreamErrorCode::Exhausted));
        }
        self.reserve_guarded(Kind::NamedAddress)
    }

    pub(super) fn address(
        &self,
        reference: super::named_ipv4::Reference,
    ) -> Result<&dyn latent_capabilities::broker::network::named_ipv4::ResolvedAddress, StreamError>
    {
        self.entries
            .iter()
            .find_map(|row| match &row.value {
                Some(Value::NamedAddress(key, record)) if *key == reference => {
                    Some(record.as_ref())
                }
                _ => None,
            })
            .ok_or_else(|| StreamError::new(StreamErrorCode::Denied))
    }

    pub(super) fn take_attempt(
        &mut self,
        rep: u32,
    ) -> Result<Box<dyn ConnectAttempt>, StreamError> {
        let entry = self.entry(rep, Kind::Attempt)?;
        let Some(Value::Attempt(attempt)) = entry.value.take() else {
            return Err(invalid());
        };
        entry.rep = 0;
        Ok(attempt)
    }
    pub(super) fn take_connection(
        &mut self,
        rep: u32,
    ) -> Result<Box<dyn OutboundStream>, StreamError> {
        let entry = self.entry(rep, Kind::Connection)?;
        let Some(Value::Connection(value)) = entry.value.take() else {
            return Err(invalid());
        };
        entry.rep = 0;
        Ok(value)
    }
    pub(super) fn remove(&mut self, rep: u32, kind: Kind) -> Result<(), StreamError> {
        let entry = self.entry(rep, kind)?;
        entry.value = None;
        entry.rep = 0;
        Ok(())
    }
    pub(super) fn chunk_bytes(&mut self, rep: u32) -> Result<IoOutputCopy, StreamError> {
        let Some(Value::Chunk { value, delivered }) = &mut self.entry(rep, Kind::Chunk)?.value
        else {
            return Err(invalid());
        };
        if *delivered {
            return Err(invalid());
        }
        let bytes = value.take_for_lowering()?;
        *delivered = true;
        Ok(bytes)
    }
}
