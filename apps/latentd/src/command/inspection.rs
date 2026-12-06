use super::Failure;
use crate::{config::NodeConfig, standalone::StandaloneNode};
use latent_core::PlatformErrorCode;
use std::io::Write;

pub(super) fn run(path: &std::path::Path) -> Result<(), Failure> {
    run_mode(path, Mode::Hosts)
}
pub(super) fn http_effects(path: &std::path::Path) -> Result<(), Failure> {
    run_mode(path, Mode::Http)
}
pub(super) fn event_effects(path: &std::path::Path) -> Result<(), Failure> {
    run_mode(path, Mode::Event)
}
#[derive(Clone, Copy)]
enum Mode {
    Hosts,
    Http,
    Event,
}
fn run_mode(path: &std::path::Path, mode: Mode) -> Result<(), Failure> {
    let settings = NodeConfig::load(path)
        .and_then(|config| config.derive())
        .map_err(|error| Failure::new("configuration", error.code))?;
    let grace = settings.shutdown_grace();
    let threads = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
    let runtime = settings
        .worker_stacks
        .control
        .build("latent-inspection", &threads)
        .map_err(|_| Failure::new("runtime", PlatformErrorCode::Unavailable))?;
    let encoded = match mode {
        Mode::Http => runtime
            .block_on(StandaloneNode::inspect_configured_http_effects(
                settings,
                runtime.handle().clone(),
            ))
            .and_then(crate::standalone::ConfiguredHttpEffectInspection::encode),
        Mode::Event => runtime
            .block_on(StandaloneNode::inspect_configured_event_effects(
                settings,
                runtime.handle().clone(),
            ))
            .and_then(crate::standalone::ConfiguredEventEffectInspection::encode),
        Mode::Hosts => runtime
            .block_on(StandaloneNode::inspect_transaction_hosts(
                settings,
                runtime.handle().clone(),
            ))
            .and_then(crate::standalone::NativeTransactionHostInspection::encode),
    };
    runtime.shutdown_timeout(grace);
    if threads.load(std::sync::atomic::Ordering::SeqCst) != 0 {
        return Err(Failure::new(
            "runtime-shutdown",
            PlatformErrorCode::DeadlineExceeded,
        ));
    }
    let encoded = encoded.map_err(|error| {
        if let Some(reason) = crate::standalone::deferred_event_binding_reason(&error) {
            eprintln!("latentd: deferred-event-binding: {reason}");
        }
        if let Some(reason) = crate::standalone::transaction_host_failure_reason(&error)
            .or_else(|| crate::standalone::admission_restart_floor_reason(&error))
        {
            eprintln!("latentd: transaction-host-inspection: {reason}");
        }
        Failure::new("transaction-host-inspection", error.code)
    })?;
    let mut output = std::io::stdout().lock();
    output
        .write_all(encoded.get())
        .and_then(|()| output.write_all(b"\n"))
        .map_err(|_| {
            Failure::new(
                "transaction-host-inspection",
                PlatformErrorCode::Unavailable,
            )
        })
}
