//! Persistent, application-role-only client for the signed counter workload.
mod check;
mod contention;
mod drive;
mod recovery;
mod request;

use serde::{Deserialize, Serialize};
use std::io::Read;
use std::time::{Duration, Instant};
use tonic::{
    metadata::{Ascii, MetadataValue},
    transport::{Channel, Endpoint},
};

type Result<T> = std::result::Result<T, &'static str>;
const ENTITIES: u32 = 16;
const MEDIA: &str = "application/vnd.latent.wit-values.v1+json";
const LIMIT: usize = 16;
const DEADLINE: Duration = Duration::from_secs(20);

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    address: std::net::SocketAddrV4,
    token: String,
    publication: String,
    component: String,
    mode: Mode,
    offers: u32,
    rate: u32,
    verify: bool,
}

#[derive(Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
enum Mode {
    Commands,
    Mixed,
    ReadOnly,
    Hot,
    Recovery,
    Contention,
}

impl Plan {
    fn check(&self) -> Result<()> {
        if self.address.ip() != &std::net::Ipv4Addr::LOCALHOST
            || self.address.port() < 1024
            || !(1..=2048).contains(&self.offers)
            || (self.mode == Mode::Contention && (self.verify || self.offers as usize >= LIMIT))
            || !(1..=100_000).contains(&self.rate)
            || !(16..=1024).contains(&self.token.len())
            || !self.publication.starts_with("publication:sha256:")
            || !self.component.starts_with("sha256:")
        {
            return Err("invalid plan");
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
enum Kind {
    Update,
    Query,
    Lookup,
    Stale,
}

#[derive(Clone, Copy, Debug)]
struct Call {
    kind: Kind,
    index: u32,
    entity: u32,
    warmup: bool,
}

impl Call {
    fn key(self) -> String {
        format!(
            "perf-{}-{:05}",
            if self.warmup { "seed" } else { "command" },
            self.index
        )
    }

    fn trace(mode: Mode, index: u32) -> Self {
        let read = mode == Mode::ReadOnly || (mode == Mode::Mixed && !index.is_multiple_of(4));
        let ordinal = if mode == Mode::Mixed {
            index / 4 + 5 * (index % 4)
        } else {
            index
        };
        let entity = if mode == Mode::Hot {
            0
        } else {
            (1771 + 7 * ordinal) % ENTITIES
        };
        Self {
            index,
            kind: if read { Kind::Query } else { Kind::Update },
            entity,
            warmup: false,
        }
    }
}

#[derive(Clone)]
struct Client {
    channel: Channel,
    token: MetadataValue<Ascii>,
    publication: String,
    component: String,
}

#[derive(Clone)]
struct View {
    generation: u64,
    token: Vec<u8>,
}

#[derive(Serialize)]
struct Reply {
    value: u64,
    version: u64,
    identity: Option<String>,
    replayed: bool,
    #[serde(skip)]
    token: Vec<u8>,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Report {
    Series(Vec<Row>),
    Contention(contention::Observations),
}

#[derive(Serialize)]
struct Row {
    warmup: bool,
    index: u32,
    kind: Kind,
    entity: u32,
    intended_ns: u64,
    dispatch_ns: Option<u64>,
    finished_ns: u64,
    minimum: u64,
    result: Result<Reply>,
}

fn elapsed(started: Instant) -> u64 {
    u64::try_from(started.elapsed().as_nanos()).unwrap_or(u64::MAX)
}

pub(super) fn run() -> Result<()> {
    let mut input = Vec::new();
    std::io::stdin()
        .take(8193)
        .read_to_end(&mut input)
        .map_err(|_| "input")?;
    if input.len() > 8192 {
        return Err("plan limit");
    }
    let plan: Plan = serde_json::from_slice(&input).map_err(|_| "plan")?;
    plan.check()?;
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()
        .map_err(|_| "runtime")?;
    let rows = runtime.block_on(async {
        tokio::time::timeout(Duration::from_mins(3), drive::run(plan))
            .await
            .map_err(|_| "run timeout")?
    })?;
    let output = serde_json::to_string(&rows).map_err(|_| "output")?;
    if output.len() > 2 * 1024 * 1024 {
        return Err("result limit");
    }
    println!("{output}");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn trace_spreads_writes_evenly_and_keeps_each_query_off_the_current_writer() {
        for mode in [Mode::Mixed, Mode::Commands] {
            let mut keys = [0; 16];
            for index in 0..2048 {
                let call = Call::trace(mode, index);
                if call.kind == Kind::Update {
                    keys[call.entity as usize] += 1;
                } else {
                    assert_ne!(call.entity, Call::trace(mode, index / 4 * 4).entity);
                }
            }
            assert!(keys
                .iter()
                .all(|n| *n == if mode == Mode::Mixed { 32 } else { 128 }));
        }
    }
}
