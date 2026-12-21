use std::path::PathBuf;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::{record, Result};

pub(super) const MAXIMUM_ROW_BYTES: u64 = 16 * 1024;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Plan {
    pub schema: String,
    pub run_id: String,
    pub arm: String,
    pub server_process_id: u32,
    pub endpoint: String,
    pub token_file: PathBuf,
    pub tenant: String,
    pub services: Vec<String>,
    pub contract: String,
    pub route: Option<String>,
    pub function: String,
    pub payload: Value,
    pub warmup_attempts: u32,
    pub measured_attempts: u32,
    pub batch_size: u32,
    pub concurrency: u32,
    pub runtime_workers: u32,
    pub schedule: Schedule,
    pub budget_millis: u64,
    pub cpu_fuel: u64,
    pub memory_bytes: u64,
    pub log_bytes: u64,
    pub connect_timeout_millis: u64,
    pub response_timeout_millis: u64,
    pub maximum_output_bytes: u64,
}

#[derive(Deserialize, Serialize, Clone, Copy)]
#[serde(tag = "mode", deny_unknown_fields)]
pub(super) enum Schedule {
    #[serde(rename = "closed-loop")]
    ClosedLoop,
    #[serde(rename = "scheduled")]
    Scheduled { interval_nanos: u64 },
    /// v2 keeps the release driver independent of Tokio's millisecond timer wheel.
    #[serde(rename = "paced")]
    Paced { interval_nanos: u64, burst: u32 },
}

pub(super) struct Prepared {
    pub payload: Vec<u8>,
    pub expected: Vec<u8>,
    pub public_plan: Value,
}

impl Plan {
    pub fn prepare(&self) -> Result<Prepared> {
        self.validate()?;
        let payload = serde_json::to_vec(&self.payload).map_err(|_| "invalid-payload")?;
        if payload.len() > 900 * 1024 {
            return Err("payload-byte-limit");
        }
        let expected = if self.function == "greet" {
            if self.arm != "lsf"
                || self.contract != "examples:greeting/api@1.0.0"
                || payload != br#"["World"]"#
            {
                return Err("invalid-greeting");
            }
            br#"[{"ok":"Hello, World!"}]"#.to_vec()
        } else if self.function == "echo" && self.contract == "examples:echo/api@0.1.0" {
            if self.arm != "lsf" || payload != br#"["route-control"]"# {
                return Err("invalid-catalog-echo");
            }
            br#"[{"ok":"route-control"}]"#.to_vec()
        } else if self.function == "run" {
            self.local_result()?
        } else {
            latent_optimization_workloads::invoke(&self.function, &payload)
                .map_err(|_| "invalid-workload-input")?
        };
        if expected.len() > 1024 * 1024 {
            return Err("expected-output-byte-limit");
        }
        let mut public_plan = serde_json::to_value(self).map_err(|_| "plan-encoding-failed")?;
        let object = public_plan.as_object_mut().ok_or("plan-encoding-failed")?;
        for field in ["token_file", "endpoint", "payload"] {
            object.remove(field);
        }
        object.insert("payload_sha256".into(), record::digest(&payload).into());
        object.insert("payload_bytes".into(), payload.len().to_string().into());
        Ok(Prepared {
            payload,
            expected,
            public_plan,
        })
    }

    pub fn validate(&self) -> Result<()> {
        let schema = match self.schedule {
            Schedule::Paced { .. } => "latent.optimization.client-plan.v2",
            _ => "latent.optimization.client-plan.v1",
        };
        if self.schema != schema
            || !matches!(self.arm.as_str(), "lsf" | "native")
            || self.server_process_id == 0
            || self.run_id.is_empty()
            || self.run_id.len() > 48
            || !self
                .run_id
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'-')
        {
            return Err("invalid-plan-identity");
        }
        if !identifier(&self.tenant)
            || !identifier(&self.contract)
            || self
                .route
                .as_deref()
                .is_some_and(|route| !identifier(route))
            || self.services.is_empty()
            || self.services.len() > 64
            || !self.services.iter().all(|service| identifier(service))
            || !matches!(
                self.function.as_str(),
                "echo" | "compute" | "transform" | "greet" | "run"
            )
        {
            return Err("invalid-plan-target");
        }
        if self.endpoint.len() > 2048
            || !(self.endpoint.starts_with("http://") || self.endpoint.starts_with("https://"))
            || self.endpoint.chars().any(char::is_control)
            || self.token_file.as_os_str().is_empty()
        {
            return Err("invalid-plan-endpoint");
        }
        self.validate_work()
    }

    fn local_result(&self) -> Result<Vec<u8>> {
        let Some([mode]) = self.payload.as_array().map(Vec::as_slice) else {
            return Err("invalid-local-payload");
        };
        let mode = mode.as_u64().ok_or("invalid-local-mode")?;
        if self.arm != "lsf"
            || self.tenant != "examples"
            || self.services != ["examples/local-caller"]
            || self.contract != "examples:greeting/api@1.0.0"
            || !matches!(mode, 0..=7 | 10..=13)
        {
            return Err("invalid-local-fixture");
        }
        let length = if mode < 10 { 16 } else { 49_152 };
        let sum = (0..length).fold(0_u32, |s, _| s.wrapping_mul(31).wrapping_add(97));
        let answer = match mode {
            4 => 10,
            5 => 15,
            7 => 11,
            3 | 13 => sum.wrapping_mul(2),
            _ => sum,
        };
        Ok(format!("[{answer}]").into_bytes())
    }

    fn validate_work(&self) -> Result<()> {
        let total = u64::from(self.warmup_attempts) + u64::from(self.measured_attempts);
        if self.measured_attempts == 0
            || total > 1_000_000
            || !(1..=64).contains(&self.concurrency)
            || !(1..=16).contains(&self.runtime_workers)
            || self.batch_size == 0
            || total.div_ceil(u64::from(self.batch_size)) > 10_000
            || !(1..=5000).contains(&self.budget_millis)
            || self.cpu_fuel == 0
            || self.memory_bytes == 0
            || !(1..=5000).contains(&self.connect_timeout_millis)
            || !(1..=5000).contains(&self.response_timeout_millis)
            || self.response_timeout_millis < self.budget_millis
            || self.maximum_output_bytes > 512 * 1024 * 1024
            || total
                .checked_mul(MAXIMUM_ROW_BYTES)
                .and_then(|n| n.checked_add(8 * 1024 * 1024))
                .is_none_or(|n| n > self.maximum_output_bytes)
        {
            return Err("invalid-plan-work-bounds");
        }
        let (interval_nanos, burst) = match self.schedule {
            Schedule::ClosedLoop => return Ok(()),
            Schedule::Scheduled { interval_nanos } => (interval_nanos, 1),
            Schedule::Paced {
                interval_nanos,
                burst,
            } => (interval_nanos, burst),
        };
        if burst == 0
            || burst > self.concurrency
            || interval_nanos == 0
            || interval_nanos > 1_000_000_000 && matches!(self.schedule, Schedule::Paced { .. })
            || interval_nanos
                .checked_mul(u64::from(self.measured_attempts))
                .is_none_or(|n| n > 60 * 60 * 1_000_000_000)
        {
            return Err("invalid-arrival-schedule");
        }
        Ok(())
    }
}

fn identifier(value: &str) -> bool {
    !value.is_empty() && value.len() <= 512 && !value.chars().any(char::is_control)
}

#[cfg(test)]
pub(super) mod tests;
