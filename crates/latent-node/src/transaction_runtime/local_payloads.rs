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
    effects: Vec<(u32, CapturedLocalPayload)>,
    result: Option<CapturedLocalPayload>,
}

pub(super) struct PendingAttachment {
    pub payload: CapturedLocalPayload,
    pub original: SessionResourceTableReservation,
}

pub(super) struct CompletedPayloads {
    pub original: SessionResourceTableReservation,
    pub retired: RetiredCapabilitySession,
    pub attachments: Vec<PayloadAttachment>,
}

impl PendingPayloads {
    fn is_empty(&self) -> bool {
        self.staged.is_empty() && self.effects.is_empty() && self.result.is_none()
    }

    pub fn check_attachment(
        &self,
        attachment: &PendingAttachment,
        replacing: bool,
    ) -> Result<(), StateError> {
        if !replacing
            && self.staged.len() + self.effects.len() + usize::from(self.result.is_some())
                >= MAX_REFERENCE_UPDATES
        {
            return Err(StateError::Limit);
        }
        if self.original.as_ref().is_some_and(|binding| {
            !binding.with_session(|session| attachment.payload.uses_session(session))
        }) {
            return Err(StateError::PermissionDenied);
        }
        Ok(())
    }

    fn keep_original(&mut self, attachment: PendingAttachment) -> CapturedLocalPayload {
        if self.original.is_none() {
            self.original = Some(attachment.original);
        }
        attachment.payload
    }

    pub fn insert_effect(&mut self, sequence: u32, attachment: PendingAttachment) {
        let payload = self.keep_original(attachment);
        self.effects.push((sequence, payload));
    }

    pub fn insert_result(&mut self, attachment: PendingAttachment) -> Result<(), StateFailure> {
        if self.result.is_some() {
            return Err(StateFailure::Conflict);
        }
        self.check_attachment(&attachment, false)
            .map_err(|error| super::io::state_error(error, true))?;
        self.result = Some(self.keep_original(attachment));
        Ok(())
    }

    pub fn take_rejected_result(&mut self) -> Result<Option<CompletedPayloads>, StateFailure> {
        let Some(payload) = self.result.take() else {
            return Ok(None);
        };
        Ok(Some(CompletedPayloads {
            original: self.original.take().ok_or(StateFailure::PermissionDenied)?,
            retired: self.retired.take().ok_or(StateFailure::PermissionDenied)?,
            attachments: vec![PayloadAttachment {
                target: PayloadAttachmentTarget::Result,
                payload,
            }],
        }))
    }

    pub fn write(
        &mut self,
        session: &mut StateSession,
        view: &ReadView,
        key: Vec<u8>,
        value: Option<Value>,
        attachment: Option<PendingAttachment>,
    ) -> Result<(), StateError> {
        let retained_key = if let Some(attachment) = &attachment {
            self.check_attachment(attachment, self.staged.contains_key(&key))?;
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
        if let (Some(key), Some(attachment)) = (retained_key, attachment) {
            let payload = self.keep_original(attachment);
            self.staged.insert(key, payload);
        } else if self.is_empty() {
            self.original = None;
        }
        Ok(())
    }

    pub fn finish_guest(
        &mut self,
        retired: RetiredCapabilitySession,
    ) -> Result<bool, StateFailure> {
        if self.is_empty() {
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
        if self.is_empty() {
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
            .chain(
                self.effects
                    .into_iter()
                    .map(|(sequence, payload)| PayloadAttachment {
                        target: PayloadAttachmentTarget::Effect(sequence),
                        payload,
                    }),
            )
            .chain(self.result.map(|payload| PayloadAttachment {
                target: PayloadAttachmentTarget::Result,
                payload,
            }))
            .collect();
        Ok(Some(CompletedPayloads {
            original,
            retired,
            attachments,
        }))
    }
}
