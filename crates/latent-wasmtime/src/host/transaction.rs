//! Scoped Phase 4 resources. Guest resource numbers only address this Store's
//! finite table; its already admitted host owns scope, authority and native IO.

mod convert;
mod result_payload;
mod state;
mod table;
pub(crate) use table::Access;

use super::HostState;
use latent_component_bindings::host::transaction::latent::{intents::staging, state::key_value};
use latent_executor::transaction as port;
use wasmtime::component::{HasSelf, Linker};

impl HostState {
    /// Called only after destruction of the original guest Store.
    pub(crate) fn finish_retained_payloads(&mut self) -> bool {
        if !self.transaction.retained_payloads {
            return false;
        }
        let Some((host, session)) = self
            .transaction
            .host
            .as_ref()
            .zip(self.capabilities.session.take())
        else {
            return false;
        };
        let Ok(retired) = session.retire_for_completion() else {
            return false;
        };
        // The native completion path refuses attachments unless it received
        // this same session's affirmative retirement witness.
        host.finish_retained_payloads(port::RetainedTransfer::new(Box::new(retired)))
            .unwrap_or(false)
    }
}

pub(crate) fn install(linker: &mut Linker<HostState>) -> wasmtime::Result<()> {
    key_value::add_to_linker::<HostState, HasSelf<HostState>>(linker, |state| state)?;
    staging::add_to_linker::<HostState, HasSelf<HostState>>(linker, |state| state)?;
    result_payload::install(linker)
}
