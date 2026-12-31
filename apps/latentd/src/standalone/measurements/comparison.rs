//! Shared setup and collectors for controlled runtime comparisons.
mod budget;
mod cache;
mod call;
mod catalog;
mod catalog_mutations;
mod cold;
mod engine;
mod evidence;
mod node;
mod ownership;
mod ownership_supervision;
mod plan;
mod recovery;
mod revision;
mod writer;

use serde_json::{json, Value};

use super::{Profile, Result};
use node::Node;
use plan::Plan;
use writer::Writer;

const INPUT: &str = "phase0 targeted warm echo";

fn cache(value: &latent_wasmtime::PreparedCacheSnapshot) -> Value {
    json!({"entries":value.entries.to_string(),"hits":value.hits.to_string(),"misses":value.misses.to_string(),
        "evictions":value.evictions.to_string(),"invalidations":value.invalidations.to_string(),
        "source_bytes":value.source_bytes.to_string(),"metadata_bytes":value.metadata_bytes.to_string(),
        "compiled_image_bytes":value.compiled_image_bytes.to_string(),"preparing":value.preparing.to_string()})
}
