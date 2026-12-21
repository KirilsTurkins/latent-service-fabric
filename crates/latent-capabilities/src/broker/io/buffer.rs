use super::Shared;
use super::{
    capacity, invalid, stream::StreamLifetime, Charge, Kind, OperationOwner, PlatformError,
};
use zeroize::Zeroizing;

/// Fixed-capacity storage. Adapters can borrow initialized spare bytes, never
/// extract or grow an uncharged Vec. A partial consumer keeps the full capacity.
pub struct IoBuffer {
    bytes: Zeroizing<Vec<u8>>,
    position: usize,
    length: usize,
    charge: Charge,
    host: Option<latent_core::budget::HostMemoryReservation>,
    _metadata: Charge,
    _slot: Charge,
    pub(super) stream: Option<Shared<StreamLifetime>>,
    pub(super) operation: OperationOwner,
}
impl IoBuffer {
    pub(super) fn allocate(
        op: &OperationOwner,
        capacity: usize,
        metadata: usize,
    ) -> Result<Self, PlatformError> {
        Self::allocate_inner(op, capacity, metadata, false)
    }
    pub(super) fn allocate_host(
        op: &OperationOwner,
        capacity: usize,
        metadata: usize,
    ) -> Result<Self, PlatformError> {
        Self::allocate_inner(op, capacity, metadata, true)
    }
    fn allocate_inner(
        op: &OperationOwner,
        capacity: usize,
        metadata: usize,
        host: bool,
    ) -> Result<Self, PlatformError> {
        op.check()?;
        if capacity == 0 || capacity > op.runtime.limits.maximum_chunk_bytes {
            return Err(super::capacity());
        }
        let slot = op.runtime.counters.acquire(Kind::Buffer, 1)?;
        let meta = op.runtime.counters.acquire(
            Kind::Metadata,
            metadata.checked_add(512).ok_or_else(super::capacity)?,
        )?;
        let charge = op.runtime.counters.acquire(Kind::Staged, capacity)?;
        let layout = std::alloc::Layout::array::<u8>(capacity).map_err(|_| super::capacity())?;
        let mut native = op.with_session(|session| {
            super::reserve_allocation(&session.core.budget, layout, host)
        })?;
        // Vec repetition requests exactly its length as capacity. No reserve,
        // push, extension, shrink or realloc is exposed after construction.
        let bytes = Zeroizing::new(vec![0; capacity]);
        if bytes.capacity() != capacity {
            return Err(super::capacity());
        }
        if let Some(guard) = &mut native {
            guard.confirm();
        }
        Ok(Self {
            bytes,
            position: 0,
            length: 0,
            charge,
            host: native,
            _metadata: meta,
            _slot: slot,
            stream: None,
            operation: op.clone(),
        })
    }
    #[cfg(test)]
    pub(super) fn charged_to(&self, budget: &latent_core::ActivationBudget) -> bool {
        self.host
            .as_ref()
            .is_some_and(|guard| guard.is_from_budget(budget))
    }
    #[must_use]
    pub fn capacity(&self) -> usize {
        self.bytes.capacity()
    }
    #[must_use]
    pub fn bytes(&self) -> &[u8] {
        &self.bytes[self.position..self.length]
    }
    /// Read at most this slice from the transport. Charge precedes the read.
    pub fn spare_mut(&mut self) -> Result<&mut [u8], PlatformError> {
        self.operation.check()?;
        if self.charge.kind != Kind::Staged {
            return Err(invalid());
        }
        Ok(&mut self.bytes[self.length..])
    }
    pub fn advance_written(&mut self, count: usize) -> Result<(), PlatformError> {
        self.operation.check()?;
        if self.charge.kind != Kind::Staged {
            return Err(invalid());
        }
        self.length = self
            .length
            .checked_add(count)
            .filter(|n| *n <= self.bytes.len())
            .ok_or_else(capacity)?;
        Ok(())
    }
    pub fn consume(&mut self, count: usize) -> Result<(), PlatformError> {
        self.position = self
            .position
            .checked_add(count)
            .filter(|n| *n <= self.length)
            .ok_or_else(invalid)?;
        Ok(())
    }
    /// One-use canonical lowering can take the original allocation. Leave the
    /// logical result, operation, stream and buffer slots with the resource.
    /// The two owners prepaid equal capacity. Only the guard accompanying the
    /// allocation records physical bytes, regardless of which owner drops first.
    pub(super) fn lower_bytes(
        &mut self,
        allowance: &mut super::IoMemory,
        consume: bool,
    ) -> Result<Zeroizing<Vec<u8>>, PlatformError> {
        if self.charge.kind != Kind::Result || !allowance.belongs_to(&self.operation) {
            return Err(invalid());
        }
        if consume && self.position == 0 && allowance.exchange_backing(&mut self.host) {
            let mut storage = std::mem::take(&mut self.bytes);
            storage.truncate(std::mem::take(&mut self.length));
            return Ok(storage);
        }
        let bytes = Zeroizing::new(self.bytes().to_vec());
        if bytes.capacity() > self.capacity() {
            return Err(capacity());
        }
        allowance.confirm_host_capacity(bytes.capacity())?;
        Ok(bytes)
    }
    /// Used only by the sealed transfer owner after spending its independently
    /// authorized cumulative output. It never exposes a movable `IoBuffer` to callers.
    pub(super) fn retain_for_transfer(mut self) -> Result<Self, PlatformError> {
        self.operation.check()?;
        if self.charge.kind != Kind::Staged || self.stream.is_some() {
            return Err(invalid());
        }
        self.charge = self
            .operation
            .runtime
            .counters
            .acquire(Kind::Result, self.capacity())?;
        Ok(self)
    }
    /// Transfer, without copying, into retained-output accounting. Reserving the
    /// result side first prevents a refund gap on saturation or cancellation.
    pub fn retain(mut self) -> Result<Self, PlatformError> {
        self.operation.check()?;
        if self.charge.kind == Kind::Staged {
            let result = self
                .operation
                .runtime
                .counters
                .acquire(Kind::Result, self.capacity())?;
            self.operation.accept_output(self.bytes().len())?;
            self.charge = result;
        }
        Ok(self)
    }
}
