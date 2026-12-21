use super::{
    consumer::{self, Ack},
    execution::{execute, DeliveryOutcome},
    monitor::Counters,
    Acknowledgement, InboxHoldReason, NatsTriggers, TriggerStep, TriggerTerminal,
};
use crate::{network, provider::tick, EventError, Result};
use latent_node::{transaction_runtime::TransactionCompletionResult, LocalActivationManager};
use std::{
    future::Future,
    sync::{atomic::Ordering, Arc},
    time::{Duration, Instant},
};
use tokio::sync::watch;

struct Active(Arc<Counters>);
impl Drop for Active {
    fn drop(&mut self) {
        self.0.active.fetch_sub(1, Ordering::AcqRel);
    }
}
pub(super) async fn stopped(stop: &mut watch::Receiver<bool>) {
    loop {
        if *stop.borrow() || stop.changed().await.is_err() {
            return;
        }
    }
}
pub(super) async fn interruptible<T>(
    stop: &mut watch::Receiver<bool>,
    future: impl Future<Output = Result<T>>,
) -> Result<T> {
    tokio::select! { biased; ()=stopped(stop)=>Err(EventError::Cancelled), result=future=>result }
}
impl NatsTriggers {
    /// One bounded batch, with tenants rotated before each tenant's bindings.
    /// A retained report is fixed-size; it owns no socket, payload or retry task.
    pub async fn step(
        &mut self,
        manager: &LocalActivationManager,
        stop: &mut watch::Receiver<bool>,
    ) -> Result<Option<TriggerStep>> {
        if *stop.borrow() {
            return Err(EventError::Cancelled);
        }
        let Some((tenant, index)) = self.next_binding() else {
            return Ok(None);
        };
        self.retry_after[index] =
            Some(Instant::now() + Duration::from_millis(self.config.poll_interval_millis));
        // The fixed poller frame is covered by installation metadata, independent
        // of how many dormant bindings are configured.
        let result = Box::pin(self.delivery(manager, stop, tenant, index)).await;
        if let Err(error) = result {
            self.backoff_rejection(index);
            if error == EventError::Cancelled {
                return Err(error);
            }
            let report = TriggerStep {
                configuration_epoch: self.monitor.0.epoch,
                trigger_index: index,
                stream_sequence: 0,
                delivery_count: 0,
                delivery_allowance_remaining: None,
                route_generation: 0,
                terminal: TriggerTerminal::Rejected,
                recovered_terminal: false,
                acknowledgement: Acknowledgement::NotSent,
                inbox_hold_reason: None,
                error: Some(error),
            };
            self.monitor.record(report);
            return Ok(Some(report));
        }
        if let Ok(Some(report)) = result {
            self.monitor.record(report);
        }
        result
    }
    fn backoff_rejection(&mut self, index: usize) {
        tick(&self.monitor.0.rejected);
        self.retry_after[index] =
            Some(Instant::now() + Duration::from_millis(self.config.redelivery_delay_millis));
    }
    fn next_binding(&mut self) -> Option<(usize, usize)> {
        let now = Instant::now();
        for _ in 0..self.tenants.len() {
            let tenant = self.next_tenant;
            self.next_tenant = (self.next_tenant + 1) % self.tenants.len();
            let row = &mut self.tenants[tenant];
            for _ in 0..row.bindings.len() {
                let index = row.bindings[row.cursor];
                row.cursor = (row.cursor + 1) % row.bindings.len();
                if self.retry_after[index].is_none_or(|time| time <= now) {
                    return Some((tenant, index));
                }
            }
        }
        None
    }
    #[expect(
        clippy::too_many_lines,
        reason = "One physical delivery and acknowledgement retain their original owners"
    )]
    async fn delivery(
        &mut self,
        manager: &LocalActivationManager,
        stop: &mut watch::Receiver<bool>,
        tenant: usize,
        index: usize,
    ) -> Result<Option<TriggerStep>> {
        let (mut reservation, deadline, inbox) = self.reserve(manager, index)?;
        self.monitor.0.active.fetch_add(1, Ordering::AcqRel);
        let _active = Active(self.monitor.0.clone());
        let super::connection::Open {
            mut connection,
            request,
            auth,
        } = self.open(tenant, index, deadline.monotonic(), stop).await?;
        let binding = &self.config.bindings[index];
        let credential = &self.credentials[self.tenants[tenant].credential];
        let consumer_created = interruptible(
            stop,
            consumer::check(
                connection.resource(),
                &request,
                binding,
                &self.config,
                &inbox,
            ),
        )
        .await?;
        if binding.transaction.is_some() {
            interruptible(
                stop,
                super::inbox::qualify(connection.resource(), &request, binding, &inbox),
            )
            .await?;
        }
        reservation.publication_eligibility()?;
        network::check_current(credential, &auth.stamp)?;
        tick(&self.monitor.0.pulls);
        let delivery = interruptible(
            stop,
            consumer::pull(
                connection.resource(),
                &request,
                binding,
                &self.config,
                &inbox,
            ),
        )
        .await?;
        let Some((message, identity)) = delivery else {
            let _ = connection.park();
            return Ok(None);
        };
        let route_generation = reservation.revision().route_generation.0;
        let delivery_allowance_remaining = binding.transaction.as_ref().map(|_| {
            self.config
                .maximum_deliveries
                .saturating_sub(identity.delivery)
        });
        let captured = async {
            if binding.transaction.is_none() {
                return Ok(None);
            }
            let original_consumer = consumer_created
                .as_deref()
                .ok_or(EventError::PermissionDenied)?;
            // A pre-pull observation cannot detect replacement of the stream
            // or consumer during delivery.
            let qualified = interruptible(
                stop,
                super::inbox::requalify_delivery(
                    connection.resource(),
                    &request,
                    binding,
                    &self.config,
                    &inbox,
                    original_consumer,
                    identity.sequence,
                ),
            )
            .await?;
            network::check_current(credential, &auth.stamp)?;
            reservation.publication_eligibility()?;
            if message.payload().len() > self.config.maximum_payload_bytes {
                return Err(EventError::InvalidEvent);
            }
            super::InboxDelivery::capture(
                &self.installed,
                binding,
                qualified,
                identity.sequence,
                message.payload(),
            )
            .map(Some)
        }
        .await;
        let delivery = match captured {
            Ok(delivery) => delivery,
            Err(error) => {
                let reason = if error == EventError::InvalidEvent
                    && message.payload().len() > self.config.maximum_payload_bytes
                {
                    InboxHoldReason::PayloadTooLarge
                } else {
                    InboxHoldReason::DeliveryUnqualified
                };
                return Ok(Some(self.held_after_pull(
                    index,
                    &identity,
                    route_generation,
                    reason,
                    error,
                )));
            }
        };
        let DeliveryOutcome {
            mut terminal,
            acknowledgement: mut ack,
            mut hold_reason,
            stopping,
            completion,
        } = if identity.delivery > self.config.maximum_deliveries {
            drop(reservation);
            if delivery.is_some() {
                DeliveryOutcome::hold(InboxHoldReason::DeliveryLimit)
            } else {
                DeliveryOutcome::new(TriggerTerminal::Exhausted, Ack::Terminate)
            }
        } else {
            let transaction = (|| -> Result<_> {
                let Some(delivery) = &delivery else {
                    return Ok(None);
                };
                let factory = self
                    .transaction_admission
                    .as_ref()
                    .ok_or(EventError::PermissionDenied)?;
                let admission = factory.admission(&reservation, delivery)?;
                reservation.bind_transaction(admission.clone())?;
                Ok(Some((delivery, admission)))
            })();
            let transaction = match transaction {
                Ok(transaction) => transaction,
                Err(error) => {
                    return Ok(Some(self.held_after_pull(
                        index,
                        &identity,
                        route_generation,
                        InboxHoldReason::AdmissionRefused,
                        error,
                    )));
                }
            };
            tick(&self.monitor.0.executions);
            execute(
                reservation,
                message.payload(),
                stop,
                transaction,
                &self.monitor.0.backend_starts,
            )
            .await
        };
        if stopping {
            return Ok(Some(TriggerStep {
                configuration_epoch: self.monitor.0.epoch,
                trigger_index: index,
                stream_sequence: identity.sequence,
                delivery_count: identity.delivery,
                delivery_allowance_remaining,
                route_generation,
                terminal,
                recovered_terminal: false,
                acknowledgement: Acknowledgement::NotSent,
                inbox_hold_reason: hold_reason,
                error: Some(EventError::Cancelled),
            }));
        }
        if ack == Ack::Retry && identity.delivery >= self.config.maximum_deliveries {
            if delivery.is_some() {
                terminal = TriggerTerminal::RecoveryRequired;
                ack = Ack::Hold;
                hold_reason = Some(InboxHoldReason::DeliveryLimit);
            } else {
                terminal = TriggerTerminal::Exhausted;
                ack = Ack::Terminate;
            }
        }
        if terminal == TriggerTerminal::Exhausted {
            tick(&self.monitor.0.exhausted);
        }
        let recovered_terminal = completion.as_ref().is_some_and(|owned| {
            matches!(owned.result, TransactionCompletionResult::Existing { .. })
        });
        if recovered_terminal {
            tick(&self.monitor.0.recovered_terminal);
        }
        let mut hold_error = None;
        if let Some(original_consumer) = consumer_created
            .as_deref()
            .filter(|_| matches!(ack, Ack::Success | Ack::Terminate))
        {
            // Settle only a delivery whose original broker owners remain current.
            if let Err(error) = interruptible(
                stop,
                super::inbox::requalify_delivery(
                    connection.resource(),
                    &request,
                    binding,
                    &self.config,
                    &inbox,
                    original_consumer,
                    identity.sequence,
                ),
            )
            .await
            {
                // Broker authority can fail after a durable result is known.
                // Report that result independently of the withheld acknowledgement.
                ack = Ack::Hold;
                hold_reason = Some(InboxHoldReason::SettlementRefused);
                hold_error = Some(error);
            }
        }
        let (acknowledgement, error) = super::acknowledgement::finish(
            super::acknowledgement::Pending {
                connection,
                request: &request,
                credential,
                stamp: &auth.stamp,
                response: &message,
                inbox: &inbox,
                delay_millis: self.config.redelivery_delay_millis,
                authority: completion.as_ref().map(|owned| owned.authority.as_ref()),
            },
            &self.monitor.0,
            ack,
            stop,
        )
        .await;
        if delivery.is_some() && matches!(ack, Ack::Success | Ack::Terminate) {
            hold_reason = match acknowledgement {
                Acknowledgement::NotSent => Some(InboxHoldReason::SettlementRefused),
                Acknowledgement::Uncertain => Some(InboxHoldReason::AcknowledgementUnconfirmed),
                _ => hold_reason,
            };
        }
        Ok(Some(TriggerStep {
            configuration_epoch: self.monitor.0.epoch,
            trigger_index: index,
            stream_sequence: identity.sequence,
            delivery_count: identity.delivery,
            delivery_allowance_remaining,
            route_generation,
            terminal,
            recovered_terminal,
            acknowledgement,
            inbox_hold_reason: hold_reason,
            error: error.or(hold_error),
        }))
    }

    fn held_after_pull(
        &mut self,
        index: usize,
        identity: &super::wire::DeliveryIdentity,
        route_generation: u64,
        reason: InboxHoldReason,
        error: EventError,
    ) -> TriggerStep {
        // The authenticated connection yielded a physical broker delivery. Its
        // observed position is useful even when processing authority fails.
        if error != EventError::Cancelled {
            self.backoff_rejection(index);
        }
        TriggerStep {
            configuration_epoch: self.monitor.0.epoch,
            trigger_index: index,
            stream_sequence: identity.sequence,
            delivery_count: identity.delivery,
            delivery_allowance_remaining: Some(
                self.config
                    .maximum_deliveries
                    .saturating_sub(identity.delivery),
            ),
            route_generation,
            terminal: TriggerTerminal::RecoveryRequired,
            recovered_terminal: false,
            acknowledgement: Acknowledgement::NotSent,
            inbox_hold_reason: Some(reason),
            error: Some(error),
        }
    }

    /// One caller-owned task and timer, independent of the trigger count.
    pub async fn run(
        &mut self,
        manager: &LocalActivationManager,
        mut stop: watch::Receiver<bool>,
    ) -> Result<()> {
        loop {
            if *stop.borrow() || stop.has_changed().is_err() {
                break;
            }
            let started = Instant::now();
            let step = Box::pin(self.step(manager, &mut stop)).await;
            if matches!(step, Err(EventError::Cancelled)) {
                break;
            }
            tokio::select! { biased; ()=stopped(&mut stop)=>break,
            ()=self.wait_for_turn(started, &step)=>{} }
        }
        self.close_idle()
    }
}
