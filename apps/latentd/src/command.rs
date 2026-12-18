//! Product command dispatch.
mod event_profile;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
mod inspection;
mod recovery;
#[cfg(target_os = "linux")]
mod serve;
#[cfg(any(target_os = "linux", test))]
mod status;
#[cfg(test)]
mod tests;

use std::path::PathBuf;
use std::process::ExitCode;

use clap::{error::ErrorKind, Parser, Subcommand};
use latent_core::PlatformErrorCode;
pub use recovery::transaction_recovery_example_entry;

#[derive(Parser)]
#[command(
    name = "latentd",
    version,
    about = "Latent Service Fabric standalone node"
)]
struct CommandLine {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Check protected configuration and actual compiler/profile prerequisites.
    CheckConfig {
        #[arg(long, value_name = "PATH")]
        config: PathBuf,
        /// Check that the configured transaction roots are separate private ext4 directories.
        #[arg(long)]
        check_state_roots: bool,
        /// Check the stopped transaction store using the candidate's retained decoders.
        #[arg(long, requires = "check_state_roots")]
        check_retained_state: bool,
    },
    /// Serve the standalone node using a versioned local configuration file.
    Serve {
        #[arg(long, value_name = "PATH")]
        config: PathBuf,
    },
    /// Read checked current host proposals without opening the state engine.
    InspectTransactionHosts {
        #[arg(long, value_name = "PATH")]
        config: PathBuf,
    },
    /// Derive an event profile from bounded public configuration and qualification on stdin.
    ComputeEventProfile,
    /// Preview actual configured event effect fingerprints without publications.
    InspectConfiguredEventEffects {
        #[arg(long, value_name = "PATH")]
        config: PathBuf,
    },
    /// Preview actual configured HTTP effect fingerprints without publications.
    InspectConfiguredHttpEffects {
        #[arg(long, value_name = "PATH")]
        config: PathBuf,
    },
    /// Inspect and recover protected transaction state while the node is offline.
    TransactionRecovery(recovery::Arguments),
}

/// Handles the supported standalone node commands.
#[must_use]
pub fn main_entry() -> ExitCode {
    let command = match CommandLine::try_parse() {
        Ok(command) => command.command,
        Err(error)
            if matches!(
                error.kind(),
                ErrorKind::DisplayHelp | ErrorKind::DisplayVersion
            ) =>
        {
            return if error.print().is_ok() {
                ExitCode::SUCCESS
            } else {
                ExitCode::FAILURE
            };
        }
        Err(_) => {
            return report_failure(Failure::new("command", PlatformErrorCode::InvalidArgument))
        }
    };
    let result = match command {
        Command::CheckConfig {
            config,
            check_state_roots,
            check_retained_state,
        } => run_check_config(&config, check_state_roots, check_retained_state),
        Command::Serve { config } => run_serve(&config),
        Command::ComputeEventProfile => event_profile::run(),
        Command::InspectTransactionHosts { config } => run_inspection(&config),
        Command::InspectConfiguredHttpEffects { config } => run_http_effect_inspection(&config),
        Command::InspectConfiguredEventEffects { config } => run_event_effect_inspection(&config),
        Command::TransactionRecovery(args) => recovery::installed(args),
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(failure) => report_failure(failure),
    }
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn run_inspection(path: &std::path::Path) -> Result<(), Failure> {
    inspection::run(path)
}
#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
fn run_inspection(_path: &std::path::Path) -> Result<(), Failure> {
    Err(Failure::new("platform", PlatformErrorCode::Unavailable))
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn run_http_effect_inspection(path: &std::path::Path) -> Result<(), Failure> {
    inspection::http_effects(path)
}
#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
fn run_http_effect_inspection(_path: &std::path::Path) -> Result<(), Failure> {
    Err(Failure::new("platform", PlatformErrorCode::Unavailable))
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn run_event_effect_inspection(path: &std::path::Path) -> Result<(), Failure> {
    inspection::event_effects(path)
}
#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
fn run_event_effect_inspection(_path: &std::path::Path) -> Result<(), Failure> {
    Err(Failure::new("platform", PlatformErrorCode::Unavailable))
}

#[cfg(target_os = "linux")]
fn run_check_config(
    path: &std::path::Path,
    check_state_roots: bool,
    check_retained_state: bool,
) -> Result<(), Failure> {
    let settings = crate::config::NodeConfig::load(path)
        .and_then(|config| config.derive())
        .map_err(|error| Failure::new("configuration", error.code))?;
    if check_state_roots {
        settings
            .check_state_roots()
            .map_err(|error| Failure::new("transaction-storage-roots", error.code))?;
    }
    if check_retained_state {
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        crate::standalone::check_retained(&settings)
            .map_err(|error| Failure::new("retained-transaction-state", error.code))?;
        #[cfg(not(target_arch = "x86_64"))]
        return Err(Failure::new(
            "retained-transaction-state",
            PlatformErrorCode::Unavailable,
        ));
    }
    let report = settings
        .check_config()
        .map_err(|error| Failure::new("execution-profile", error.code))?;
    status::configuration(&report)
}

#[cfg(not(target_os = "linux"))]
fn run_check_config(
    _path: &std::path::Path,
    _check_state_roots: bool,
    _check_retained_state: bool,
) -> Result<(), Failure> {
    Err(Failure::new("platform", PlatformErrorCode::Unavailable))
}

#[cfg(target_os = "linux")]
fn run_serve(path: &std::path::Path) -> Result<(), Failure> {
    serve::run(path)
}

#[cfg(not(target_os = "linux"))]
fn run_serve(_path: &std::path::Path) -> Result<(), Failure> {
    Err(Failure::new("platform", PlatformErrorCode::Unavailable))
}

#[derive(Clone, Copy)]
struct Failure {
    stage: &'static str,
    code: PlatformErrorCode,
}

impl Failure {
    const fn new(stage: &'static str, code: PlatformErrorCode) -> Self {
        Self { stage, code }
    }
}

fn report_failure(failure: Failure) -> ExitCode {
    // Do not print raw CLI/parser/platform errors, paths, credentials or payloads.
    eprintln!("latentd: {}: {}", failure.stage, failure.code.wire_code());
    ExitCode::from(if failure.code == PlatformErrorCode::InvalidArgument {
        2
    } else {
        1
    })
}
