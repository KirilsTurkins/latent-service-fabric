use std::path::Path;
use std::sync::atomic::Ordering;
use std::sync::Arc;
use std::time::Duration;

use latent_core::PlatformErrorCode;
use tokio::signal::unix::{signal, Signal, SignalKind};

use crate::config::{NodeConfig, NodeSettings};
use crate::standalone::{RuntimeThreads, ShutdownReport, StandaloneNode};

use super::{status, Failure};

pub(super) fn run(path: &Path) -> Result<(), Failure> {
    // No runtime, directory ownership or listener exists before derivation.
    let (config, reload) = NodeConfig::load_with_stream_reload(path)
        .map_err(|error| Failure::new("configuration", error.code))?;
    let settings = config
        .derive()
        .map_err(|error| Failure::new("configuration", error.code))?;
    let runtime_timeout = settings.shutdown_grace;
    let threads = RuntimeThreads::default();
    let control_threads = Arc::clone(&threads.control);
    let invocation_threads = Arc::clone(&threads.invocation);
    let control = settings
        .worker_stacks
        .control
        .build("latent-control", &threads.control)
        .map_err(|_| Failure::new("runtime", PlatformErrorCode::Unavailable))?;
    let invocation = match settings
        .worker_stacks
        .invocation
        .build("latent-invocation", &threads.invocation)
        .map_err(|_| Failure::new("runtime", PlatformErrorCode::Unavailable))
    {
        Ok(runtime) => runtime,
        Err(error) => {
            control.shutdown_timeout(runtime_timeout);
            return Err(error);
        }
    };
    let result = invocation.block_on(serve(settings, control.handle().clone(), threads, reload));
    // Runtime owners stay outside async. A timeout bounds waiting; it does not
    // prove that an uncooperative OS or blocking operation was forcibly stopped.
    control.shutdown_timeout(runtime_timeout);
    invocation.shutdown_timeout(runtime_timeout);
    if control_threads.load(Ordering::SeqCst) != 0 || invocation_threads.load(Ordering::SeqCst) != 0
    {
        return Err(Failure::new(
            "runtime-shutdown",
            PlatformErrorCode::DeadlineExceeded,
        ));
    }
    let report = result?;
    if !report.clean {
        return Err(Failure::new("shutdown", PlatformErrorCode::Unavailable));
    }
    status::stopped(&report)
}

async fn serve(
    settings: NodeSettings,
    control: tokio::runtime::Handle,
    threads: RuntimeThreads,
    reload: Option<crate::config::StreamReloadGuard>,
) -> Result<ShutdownReport, Failure> {
    let mut signals =
        StopSignals::new(reload.is_some(), settings.transactional_triggers.is_some())?;
    let node_id = settings.node.id.0.clone();
    let shutdown_timeout = settings
        .shutdown_grace
        .checked_mul(2)
        .and_then(|duration| duration.checked_add(settings.transport.shutdown_timeout))
        .and_then(|duration| {
            settings
                .manager
                .cleanup_grace
                .checked_mul(2)
                .and_then(|cleanup| duration.checked_add(cleanup))
        })
        .and_then(|duration| duration.checked_add(settings.telemetry.shutdown_timeout))
        .and_then(|duration| duration.checked_add(Duration::from_secs(1)))
        .ok_or_else(|| Failure::new("configuration", PlatformErrorCode::InvalidArgument))?;
    let (started, observation) = Box::pin(crate::standalone::observe_startup(Box::pin(
        StandaloneNode::start(settings, control, threads),
    )))
    .await;
    if let Some(observation) = observation {
        if let Ok(encoded) = serde_json::to_string(&observation) {
            eprintln!("{encoded}");
        }
    }
    let mut node = started.map_err(|error| Failure::new("startup", error.code))?;
    let ready = node
        .inventory()
        .is_ok_and(|inventory| inventory.health.ready);
    let monitoring = match status::started(&node_id, &node, ready) {
        Ok(()) => signals.wait(&node_id, &mut node, reload.as_ref()).await,
        Err(error) => Err(error),
    };
    let report = tokio::time::timeout(shutdown_timeout, node.shutdown())
        .await
        .map_err(|_| Failure::new("shutdown", PlatformErrorCode::DeadlineExceeded))?
        .map_err(|error| Failure::new("shutdown", error.code))?;
    // A server failure remains an unsuccessful exit even if cleanup succeeded.
    monitoring?;
    Ok(report)
}

struct StopSignals {
    interrupt: Signal,
    terminate: Signal,
    reload: Option<Signal>,
    user_defined1: Option<Signal>,
    user_defined2: Option<Signal>,
    inbox_control: bool,
}

impl StopSignals {
    fn new(streams_enabled: bool, inbox_configured: bool) -> Result<Self, Failure> {
        // The development stream profile already owns both operator signals.
        let inbox_control = inbox_configured && !streams_enabled;
        let user_signals = streams_enabled || inbox_control;
        Ok(Self {
            interrupt: signal(SignalKind::interrupt())
                .map_err(|_| Failure::new("signal", PlatformErrorCode::Unavailable))?,
            terminate: signal(SignalKind::terminate())
                .map_err(|_| Failure::new("signal", PlatformErrorCode::Unavailable))?,
            reload: streams_enabled
                .then(|| signal(SignalKind::hangup()))
                .transpose()
                .map_err(|_| Failure::new("signal", PlatformErrorCode::Unavailable))?,
            user_defined1: user_signals
                .then(|| signal(SignalKind::user_defined1()))
                .transpose()
                .map_err(|_| Failure::new("signal", PlatformErrorCode::Unavailable))?,
            user_defined2: user_signals
                .then(|| signal(SignalKind::user_defined2()))
                .transpose()
                .map_err(|_| Failure::new("signal", PlatformErrorCode::Unavailable))?,
            inbox_control,
        })
    }

    async fn wait(
        &mut self,
        node_id: &str,
        node: &mut StandaloneNode,
        reload: Option<&crate::config::StreamReloadGuard>,
    ) -> Result<(), Failure> {
        let _ = (node_id, reload);
        let mut tick = tokio::time::interval(Duration::from_millis(250));
        tick.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
        loop {
            tokio::select! {
                biased;
                signal = self.interrupt.recv() => return signal_received(signal),
                signal = self.terminate.recv() => return signal_received(signal),
                received = optional_signal(&mut self.reload) => {
                    signal_received(received)?;
                    #[cfg(all(target_arch = "x86_64", feature = "development-outbound-streams"))]
                    if let Some(guard) = reload {
                        let result = tokio::select! {
                            biased;
                            signal = self.interrupt.recv() => return signal_received(signal),
                            signal = self.terminate.recv() => return signal_received(signal),
                            result = node.reload_outbound_streams(guard) => result,
                        };
                        status::stream_control(node_id, result.as_ref(), node.outbound_stream_control_status().ok().as_ref())?;
                    }
                }
                received = optional_signal(&mut self.user_defined1) => {
                    signal_received(received)?;
                    if self.inbox_control {
                        status::inbox_control(node_id, node.resume_transactional_triggers().as_ref())?;
                        continue;
                    }
                    #[cfg(all(target_arch = "x86_64", feature = "development-outbound-streams"))]
                    if let Some(guard) = reload {
                        let result = tokio::select! {
                            biased;
                            signal = self.interrupt.recv() => return signal_received(signal),
                            signal = self.terminate.recv() => return signal_received(signal),
                            result = node.publish_outbound_stream_bindings(guard) => result,
                        };
                        status::stream_control(node_id, result.as_ref(), node.outbound_stream_control_status().ok().as_ref())?;
                    }
                }
                received = optional_signal(&mut self.user_defined2) => {
                    signal_received(received)?;
                    if self.inbox_control {
                        status::inbox_control(node_id, node.pause_transactional_triggers().as_ref())?;
                        continue;
                    }
                    #[cfg(all(target_arch = "x86_64", feature = "development-outbound-streams"))]
                    if let Some(guard) = reload {
                        let result = tokio::select! {
                            biased;
                            signal = self.interrupt.recv() => return signal_received(signal),
                            signal = self.terminate.recv() => return signal_received(signal),
                            result = node.drain_outbound_streams(guard) => result,
                        };
                        status::stream_control(node_id, result.as_ref(), node.outbound_stream_control_status().ok().as_ref())?;
                    }
                }
                _ = tick.tick() => {
                    if !node.is_running() {
                        return Err(Failure::new("server", PlatformErrorCode::Unavailable));
                    }
                }
            }
        }
    }
}

async fn optional_signal(signal: &mut Option<Signal>) -> Option<()> {
    match signal {
        Some(signal) => signal.recv().await,
        None => std::future::pending().await,
    }
}

fn signal_received(signal: Option<()>) -> Result<(), Failure> {
    signal.ok_or_else(|| Failure::new("signal", PlatformErrorCode::Unavailable))
}
