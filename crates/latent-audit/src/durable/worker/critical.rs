use super::{
    closed, codec, error, invalid, store, ticket, unavailable, AtomicBool, AtomicU64,
    AuditAppendTicket, AuditArc, AuditBeginTicket, AuditCallMemory, AuditHandle,
    AuditOperationAttempt, AuditOperationConclusion, AuditOperationResult, AuditOwned, AuditReason,
    AuditRecordData, Finish, Heap, Operation, Ordering, Pending, Result, MAX_PENDING,
};
pub struct AuditCriticalReservation {
    pending: Option<AuditArc<Pending>>,
}
pub struct AuditAttempt {
    pending: Option<AuditArc<Pending>>,
}
impl AuditHandle {
    /// Reserve on an existing bounded control worker, outside runtime fences.
    /// This entrypoint may synchronize with the audit worker's memory state.
    pub fn reserve_control_critical(
        &self,
        attempt: &AuditOperationAttempt,
    ) -> Result<AuditCriticalReservation> {
        let memory = self.control_memory()?;
        let _scratch = memory.codec_scratch(self.shared.limits.maximum_record_bytes)?;
        codec::attempt(attempt)?;
        self.reserve_critical_locked(attempt, memory, self.shared.control_lock()?)
    }

    /// Reject-only shape and complete-envelope size validation. Does not reserve
    /// journal capacity or authorize a control mutation.
    pub fn preflight_conclusion(
        &self,
        attempt: &AuditOperationAttempt,
        conclusion: &AuditOperationConclusion,
    ) -> Result<()> {
        let memory = self.control_memory()?;
        self.preflight_conclusion_with_memory(attempt, conclusion, &memory)
    }
    pub fn preflight_conclusion_with_memory(
        &self,
        attempt: &AuditOperationAttempt,
        conclusion: &AuditOperationConclusion,
        memory: &AuditCallMemory,
    ) -> Result<()> {
        let _scratch = memory.codec_scratch(self.shared.limits.maximum_record_bytes)?;
        let part = memory.prepare_owned(AuditCallMemory::owned_heap_bound(
            self.shared.limits.maximum_record_bytes,
        )?)?;
        codec::attempt(attempt)?;
        codec::conclusion(conclusion)?;
        codec::capability_pair(attempt, conclusion)?;
        let conclusion = codec::normalize(conclusion, self.shared.limits.maximum_record_bytes)?;
        let heap = conclusion.heap_bytes()?;
        let conclusion = AuditOwned::new(conclusion, part, heap);
        conclusion.with_value(|conclusion| {
            codec::envelope(
                &attempt.scope,
                &attempt.actor,
                AuditRecordData::Outcome {
                    attempt_sequence: u64::MAX,
                    conclusion,
                },
                self.shared.limits.maximum_record_bytes,
            )
        })
    }
    pub fn try_reserve_critical(
        &self,
        attempt: &AuditOperationAttempt,
    ) -> Result<AuditCriticalReservation> {
        let memory = self.control_memory()?;
        let _scratch = memory.codec_scratch(self.shared.limits.maximum_record_bytes)?;
        codec::attempt(attempt)?;
        self.reserve_critical_locked(attempt, memory, self.shared.lock()?)
    }

    pub fn try_reserve_critical_with_memory(
        &self,
        attempt: &AuditOperationAttempt,
        memory: &AuditCallMemory,
    ) -> Result<AuditCriticalReservation> {
        let _scratch = memory.codec_scratch(self.shared.limits.maximum_record_bytes)?;
        codec::attempt(attempt)?;
        self.reserve_critical_locked(attempt, memory.clone(), self.shared.lock()?)
    }
    fn reserve_critical_locked(
        &self,
        attempt: &AuditOperationAttempt,
        memory: AuditCallMemory,
        mut s: std::sync::MutexGuard<'_, super::State>,
    ) -> Result<AuditCriticalReservation> {
        self.shared.queue_room(&s, 1, super::RECORD_QUEUE_BYTES)?;
        let operation = Operation::of(attempt);
        let limit = if self.shared.stream_observations {
            self.shared
                .limits
                .maximum_queued_operations
                .min(MAX_PENDING)
        } else {
            1
        };
        let allowed = s
            .pending()
            .all(|p| !p.recovered && operation.can_overlap(Operation::of(&p.attempt)));
        let slot = s.slots[..limit]
            .iter()
            .position(|row| row.pending.is_none())
            .filter(|_| allowed)
            .ok_or_else(|| {
                error(
                    latent_core::PlatformErrorCode::ResourceExhausted,
                    "audit-critical-pending",
                )
            })?;
        self.shared.record_room(&s, 2)?;
        let prepared = memory.prepare_arc::<Pending>(AuditCallMemory::owned_heap_bound(
            self.shared.limits.maximum_record_bytes,
        )?)?;
        let attempt = codec::normalize(attempt, self.shared.limits.maximum_record_bytes)?;
        codec::envelope(
            &attempt.scope,
            &attempt.actor,
            AuditRecordData::Attempt(attempt.clone()),
            self.shared.limits.maximum_record_bytes,
        )?;
        let heap = attempt.heap_bytes()?;
        let pending = prepared.allocate(
            Pending {
                slot,
                shared: self.shared.downgrade(),
                attempt,
                sequence: AtomicU64::new(0),
                started: AtomicBool::new(false),
                abandoned: AtomicBool::new(false),
                finishing: AtomicBool::new(false),
                memory,
                recovered: false,
                begun: AtomicBool::new(false),
            },
            heap,
        );
        s.reserved_records += 2;
        s.reserved_bytes += 2 * self.shared.limits.maximum_record_bytes;
        s.queued_bytes += super::RECORD_QUEUE_BYTES;
        s.slots[slot].pending = Some(pending.clone());
        Ok(AuditCriticalReservation {
            pending: Some(pending),
        })
    }
    pub fn reconcile(
        &self,
        sequence: u64,
        conclusion: AuditOperationConclusion,
    ) -> Result<AuditAppendTicket> {
        let memory = self.control_memory()?;
        let _scratch = memory.codec_scratch(self.shared.limits.maximum_record_bytes)?;
        codec::conclusion(&conclusion)?;
        let p = {
            let s = self.shared.control_lock()?;
            if s.closed || s.summary.recovery_pending {
                return Err(unavailable());
            }
            let recovered = s
                .pending()
                .find(|p| p.recovered && p.sequence.load(Ordering::Acquire) == sequence)
                .cloned()
                .ok_or_else(invalid)?;
            recovered
        };
        Ok(finish(p, conclusion))
    }
}
impl AuditCriticalReservation {
    pub fn begin(mut self) -> AuditBeginTicket {
        let pending = self.pending.take().expect("affine reservation");
        let (reply, ticket) = match ticket::channel(&pending.memory) {
            Ok(channel) => channel,
            Err(error) => {
                abandon(&pending);
                return AuditBeginTicket(ticket::failed(error));
            }
        };
        if let Some(shared) = pending.shared.upgrade() {
            let mut s = shared
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            if s.closed || s.summary.recovery_pending {
                drop(s);
                abandon(&pending);
                reply.send(Err(closed()));
            } else {
                let slot = pending.slot;
                s.slots[slot].begin = Some((pending, reply));
                drop(s);
                shared.wake.notify_one();
            }
        } else {
            reply.send(Err(closed()));
        }
        AuditBeginTicket(ticket)
    }
}
impl Drop for AuditCriticalReservation {
    fn drop(&mut self) {
        if let Some(p) = self.pending.take() {
            abandon(&p);
        }
    }
}
impl AuditAttempt {
    pub(super) fn new(pending: AuditArc<Pending>) -> Self {
        Self {
            pending: Some(pending),
        }
    }
    #[must_use]
    pub fn sequence(&self) -> u64 {
        self.pending
            .as_ref()
            .expect("live attempt")
            .sequence
            .load(Ordering::Acquire)
    }
    pub fn mutation_started(&mut self) -> Result<()> {
        let p = self.pending.as_ref().ok_or_else(invalid)?;
        let shared = p.shared.upgrade().ok_or_else(closed)?;
        let s = shared.state.lock().map_err(|_| unavailable())?;
        if s.closed
            || s.summary.recovery_pending
            || p.finishing.load(Ordering::Acquire)
            || p.sequence.load(Ordering::Acquire) == 0
            || !s.slots[p.slot]
                .pending
                .as_ref()
                .is_some_and(|o| AuditArc::ptr_eq(o, p))
        {
            return Err(unavailable());
        }
        p.started.store(true, Ordering::Release);
        Ok(())
    }
    pub fn finish_owned(
        mut self,
        conclusion: AuditOwned<AuditOperationConclusion>,
    ) -> AuditAppendTicket {
        let pending = self.pending.take().expect("affine attempt");
        conclusion.with_value(|conclusion| finish(pending, conclusion))
    }
    #[must_use]
    pub fn finish(mut self, conclusion: AuditOperationConclusion) -> AuditAppendTicket {
        finish(self.pending.take().expect("affine attempt"), conclusion)
    }
}
impl Drop for AuditAttempt {
    fn drop(&mut self) {
        if let Some(p) = self.pending.take() {
            abandon(&p);
        }
    }
}
fn abandon(p: &AuditArc<Pending>) {
    if let Some(s) = p.shared.upgrade() {
        // The worker checks abandonment under this mutex before waiting.
        // Publish under the same fence so notification cannot precede wait.
        let state = s
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        p.abandoned.store(true, Ordering::Release);
        drop(state);
        s.wake.notify_one();
    } else {
        p.abandoned.store(true, Ordering::Release);
    }
}
#[expect(
    clippy::needless_pass_by_value,
    reason = "Consume the terminal owner and caller conclusion while normalizing the queued record and handling abandonment"
)]
fn finish(p: AuditArc<Pending>, conclusion: AuditOperationConclusion) -> AuditAppendTicket {
    let (reply, ticket) = match ticket::channel(&p.memory) {
        Ok(channel) => channel,
        Err(error) => {
            abandon(&p);
            return AuditAppendTicket(ticket::failed(error));
        }
    };
    let result = (|| {
        let shared = p.shared.upgrade().ok_or_else(closed)?;
        let _scratch = p.memory.codec_scratch(shared.limits.maximum_record_bytes)?;
        codec::conclusion(&conclusion)?;
        codec::capability_pair(&p.attempt, &conclusion)?;
        let mut s = shared.state.lock().map_err(|_| unavailable())?;
        if s.summary.recovery_pending
            || s.slots[p.slot].finish.is_some()
            || !s.slots[p.slot]
                .pending
                .as_ref()
                .is_some_and(|o| AuditArc::ptr_eq(o, &p))
            || p.finishing.load(Ordering::Acquire)
        {
            return Err(unavailable());
        }
        let part = p.memory.prepare_owned(AuditCallMemory::owned_heap_bound(
            shared.limits.maximum_record_bytes,
        )?)?;
        let conclusion = codec::normalize(&conclusion, shared.limits.maximum_record_bytes)?;
        codec::envelope(
            &p.attempt.scope,
            &p.attempt.actor,
            AuditRecordData::Outcome {
                attempt_sequence: p.sequence.load(Ordering::Acquire),
                conclusion: conclusion.clone(),
            },
            shared.limits.maximum_record_bytes,
        )?;
        p.finishing.store(true, Ordering::Release);
        let heap = conclusion.heap_bytes()?;
        s.slots[p.slot].finish = Some(Finish {
            pending: p.clone(),
            conclusion: AuditOwned::new(conclusion, part, heap),
            reply,
        });
        drop(s);
        shared.wake.notify_one();
        Ok(())
    })();
    // `reply` moves only after every fallible step. For errors create a completed
    // ticket while the abandoned pending row retains its terminal allowance.
    if let Err(error) = result {
        abandon(&p);
        return AuditAppendTicket(ticket::failed(error));
    }
    AuditAppendTicket(ticket)
}
pub(super) fn abandoned(p: &Pending) -> Result<AuditOwned<AuditOperationConclusion>> {
    let part = p
        .memory
        .prepare_owned(AuditCallMemory::owned_heap_bound(16384)?)?;
    let started = p.started.load(Ordering::Acquire);
    let mut identities = p.attempt.identities.clone();
    if let Some(context) = &mut identities.capability {
        context.provider_outcome = Some(if started {
            super::super::AuditProviderOutcome::Unknown
        } else {
            super::super::AuditProviderOutcome::NotStarted
        });
    }
    let conclusion = AuditOperationConclusion {
        canary_decision: None,
        result: if started {
            AuditOperationResult::Unknown
        } else {
            AuditOperationResult::NotStarted
        },
        reason: if started {
            AuditReason::MutationUncertain
        } else {
            AuditReason::NotStarted
        },
        receipt_digest: None,
        identities,
        replay: p.attempt.replay,
        occurred_at_unix_millis: store::now(),
    };
    let heap = conclusion.heap_bytes()?;
    Ok(AuditOwned::new(conclusion, part, heap))
}
