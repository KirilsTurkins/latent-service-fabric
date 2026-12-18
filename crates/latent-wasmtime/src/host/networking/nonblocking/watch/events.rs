//! Keep the original reservation alive while Wasmtime lowers the event flags.
use super::{abi, native, StreamError, StreamErrorCode};
use latent_core::HostMemoryReservation;
use std::mem::MaybeUninit;
use wasmtime::component::__internal::{
    CanonicalAbiInfo, InstanceType, InterfaceType, LowerContext,
};
use wasmtime::component::{ComponentType, Lower};

pub(super) struct EventList {
    values: [abi::Events; native::MAX_WATCHES],
    count: usize,
    _memory: HostMemoryReservation,
}

impl EventList {
    pub(super) fn new(
        values: [abi::Events; native::MAX_WATCHES],
        count: usize,
        memory: HostMemoryReservation,
    ) -> Result<Self, StreamError> {
        if !(1..=values.len()).contains(&count) {
            return Err(StreamError::new(StreamErrorCode::InvalidState));
        }
        Ok(Self {
            values,
            count,
            _memory: memory,
        })
    }

    fn as_slice(&self) -> &[abi::Events] {
        &self.values[..self.count]
    }
}

#[allow(
    unsafe_code,
    reason = "the paid fixed array delegates the canonical list of event flags to the existing slice ABI"
)]
// SAFETY: every ABI constant and type check is the generated event slice ABI.
// The reservation and host array never enter the canonical representation.
unsafe impl ComponentType for EventList {
    type Lower = <[abi::Events] as ComponentType>::Lower;
    const ABI: CanonicalAbiInfo = <[abi::Events] as ComponentType>::ABI;
    const IS_RUST_UNIT_TYPE: bool = <[abi::Events] as ComponentType>::IS_RUST_UNIT_TYPE;
    const MAY_REQUIRE_REALLOC: bool = <[abi::Events] as ComponentType>::MAY_REQUIRE_REALLOC;

    fn typecheck(ty: &InterfaceType, types: &InstanceType<'_>) -> wasmtime::Result<()> {
        <[abi::Events] as ComponentType>::typecheck(ty, types)
    }
}

#[allow(
    unsafe_code,
    reason = "both lowering paths use the bounded slice of the original paid flags"
)]
// SAFETY: both paths borrow only the checked prefix and use Wasmtime’s slice
// lowering. The result owns the reservation until lowering returns or unwinds.
unsafe impl Lower for EventList {
    fn linear_lower_to_flat<T>(
        &self,
        cx: &mut LowerContext<'_, T>,
        ty: InterfaceType,
        dst: &mut MaybeUninit<Self::Lower>,
    ) -> wasmtime::Result<()> {
        self.as_slice().linear_lower_to_flat(cx, ty, dst)
    }

    fn linear_lower_to_memory<T>(
        &self,
        cx: &mut LowerContext<'_, T>,
        ty: InterfaceType,
        offset: usize,
    ) -> wasmtime::Result<()> {
        self.as_slice().linear_lower_to_memory(cx, ty, offset)
    }
}
