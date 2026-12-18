use super::{
    convert, key_value as wit, port,
    state::{capture_payload_reference, payload_error, with_state, StoreAccess},
    HostState,
};
use latent_capabilities::broker::blob::BlobReference;
use latent_component_bindings::host::result_payload::latent::payloads::retention;
use latent_core::transaction_contract::{MEDIA_TYPE_BYTES, VALUE_BYTES};
use std::time::Instant;
use wasmtime::component::{HasSelf, Linker, Resource};

pub(super) fn install(linker: &mut Linker<HostState>) -> wasmtime::Result<()> {
    retention::add_to_linker::<HostState, HasSelf<HostState>>(linker, |state| state)
}

impl retention::Host for HostState {}
impl retention::HostWithStore<HostState> for HasSelf<HostState> {
    async fn retain_result(
        access: &StoreAccess,
        command: Resource<wit::Transaction>,
        reference: retention::LocalResult,
    ) -> wasmtime::Result<Result<(), wit::StateError>> {
        let started = Instant::now();
        let prepared = with_state(access, |state| {
            let host = state
                .transaction
                .selected(port::Mode::Command, command.rep())?;
            if reference.size > VALUE_BYTES as u64
                || reference.digest.len() != 71
                || reference.media_type.len() > MEDIA_TYPE_BYTES
            {
                return Err(wit::StateError::InvalidValue);
            }
            let retained = host
                .retain_transfer(reference.digest.len() + reference.media_type.len() + 128)
                .map_err(convert::state_error)?;
            let capture = capture_payload_reference(
                state,
                BlobReference {
                    digest: reference.digest,
                    size: reference.size,
                    media_type: reference.media_type,
                },
            )?;
            Ok((host, retained, capture))
        })?;
        let result = match prepared {
            Ok((host, _retained, capture)) => match capture.await {
                Ok(owner) => host
                    .retain_result(port::RetainedTransfer::new(owner))
                    .map_err(convert::state_error),
                Err(error) => Err(payload_error(error)),
            },
            Err(error) => Err(error),
        };
        with_state(access, |state| {
            let result = result.and_then(|()| {
                state.transaction.retained_payloads = true;
                state
                    .transaction
                    .selected(port::Mode::Command, command.rep())
                    .map(|_| ())
            });
            state.record_host_call(started);
            result
        })
    }
}
