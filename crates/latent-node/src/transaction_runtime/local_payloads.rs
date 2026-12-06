//! Payload custody tracks the same staged writes as the native command view.
use latent_capabilities::broker::{RetiredCapabilitySession, SessionResourceTableReservation};
use latent_commit::atomic::{CapturedLocalPayload, PayloadAttachment, PayloadAttachmentTarget};
use latent_core::transaction_contract::Value;
use latent_executor::transaction::StateFailure;
use latent_state::{
    embedded::ReadView,
    payload_references::MAX_REFERENCE_UPDATES,
    session::{StateError, StateSession},
};
use std::collections::BTreeMap;

#[derive(Default)]
pub(super) struct PendingPayloads {
    original: Option<SessionResourceTableReservation>,
    retired: Option<RetiredCapabilitySession>,
    staged: BTreeMap<Vec<u8>, CapturedLocalPayload>,
}

pub(super) struct CompletedPayloads {
    pub original: SessionResourceTableReservation,
    pub retired: RetiredCapabilitySession,
    pub attachments: Vec<PayloadAttachment>,
}

impl PendingPayloads {
    pub fn write(
        &mut self,
        session: &mut StateSession,
        view: &ReadView,
        key: Vec<u8>,
        value: Option<Value>,
        attachment: Option<(CapturedLocalPayload, SessionResourceTableReservation)>,
    ) -> Result<(), StateError> {
        let retained_key = if let Some((payload, _)) = &attachment {
            if self.staged.len() >= MAX_REFERENCE_UPDATES && !self.staged.contains_key(&key) {
                return Err(StateError::Limit);
            }
            if self.original.as_ref().is_some_and(|binding| {
                !binding.with_session(|session| payload.uses_session(session))
            }) {
                return Err(StateError::PermissionDenied);
            }
            Some(key.clone())
        } else {
            None
        };
        let previous = self.staged.remove_entry(&key);
        let result = if let Some(value) = value {
            session.put(view, key, value, |_, _| Ok(()))
        } else {
            session.delete(view, key, |_, _| Ok(()))
        };
        if result.is_err() {
            if let Some((key, prior)) = previous {
                self.staged.insert(key, prior);
            }
            return result;
        }
        if let (Some(key), Some((payload, original))) = (retained_key, attachment) {
            if self.original.is_none() {
                self.original = Some(original);
            }
            self.staged.insert(key, payload);
        } else if self.staged.is_empty() {
            self.original = None;
        }
        Ok(())
    }

    pub fn finish_guest(
        &mut self,
        retired: RetiredCapabilitySession,
    ) -> Result<bool, StateFailure> {
        if self.staged.is_empty() {
            return Ok(false);
        }
        let original = self
            .original
            .as_ref()
            .ok_or(StateFailure::PermissionDenied)?;
        if self.retired.is_some()
            || !original.with_session(|session| retired.matches_session(session))
        {
            return Err(StateFailure::PermissionDenied);
        }
        self.retired = Some(retired);
        Ok(true)
    }

    pub fn complete(self) -> Result<Option<CompletedPayloads>, StateFailure> {
        if self.staged.is_empty() {
            return Ok(None);
        }
        let original = self.original.ok_or(StateFailure::PermissionDenied)?;
        let retired = self.retired.ok_or(StateFailure::PermissionDenied)?;
        let attachments = self
            .staged
            .into_iter()
            .map(|(key, payload)| PayloadAttachment {
                target: PayloadAttachmentTarget::State(key),
                payload,
            })
            .collect();
        Ok(Some(CompletedPayloads {
            original,
            retired,
            attachments,
        }))
    }
}
