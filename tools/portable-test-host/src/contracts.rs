//! Exact offline contract inspection for the installed frontend. No guest execution.
use latent_artifacts::{
    decode_contract_metadata,
    package::{encode_wit_lock, PackageLimits},
    ContractMetadataLimits,
};
use latent_contracts::{compare_descriptors, ComparisonLimits, StructuralCompatibility as Level};
use latent_packaging::{derive_capsule_contracts, CapsuleContractInputs, SemanticLimits};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    selected: World,
    previous: Option<World>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct World {
    world: String,
    sources: Vec<Source>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Source {
    path: String,
    content: String,
}

impl World {
    fn derive(&self) -> Result<CapsuleContractInputs, &'static str> {
        let limits = SemanticLimits::default();
        if self.sources.len() > limits.max_wit_packages {
            return Err("wit-source-count-limit");
        }
        let mut files = BTreeMap::new();
        for row in &self.sources {
            if files
                .insert(row.path.clone(), row.content.as_bytes())
                .is_some()
            {
                return Err("duplicate-wit-path");
            }
        }
        derive_capsule_contracts(&self.world, &files, limits)
            .map_err(|_| "invalid-or-unsupported-wit-world")
    }
}

fn compare(
    prior: &CapsuleContractInputs,
    candidate: &CapsuleContractInputs,
) -> Result<Value, &'static str> {
    let parse = |value: &CapsuleContractInputs| {
        decode_contract_metadata(value.contracts(), ContractMetadataLimits::default())
            .map_err(|_| "invalid-wit-metadata")
    };
    let before = parse(prior)?;
    let after = parse(candidate)?;
    let mut issues = Vec::new();
    let mut level = if before.len() == after.len() {
        "identical"
    } else {
        "compatible"
    };
    if prior.imports() != candidate.imports() {
        issues.push(json!({"code":"import-changed"}));
        level = "breaking";
    }
    for old in &before {
        let Some(new) = after.iter().find(|row| row.id == old.id) else {
            issues.push(json!({"code":"identity-changed"}));
            level = "breaking";
            continue;
        };
        let report = compare_descriptors(old, new, ComparisonLimits::default())
            .map_err(|_| "invalid-comparison-input")?;
        for issue in &report.issues {
            if issues.len() < 64 {
                issues.push(json!({"code":issue.code.as_str(),"path":issue.path.as_ref()}));
            }
        }
        level = match (level, report.level) {
            ("breaking", _) | (_, Level::Breaking) => "breaking",
            ("unsupported", _) | (_, Level::Unsupported | Level::Unknown) => "unsupported",
            (_, Level::BackwardCompatible) => "compatible",
            _ => level,
        };
    }
    Ok(json!({"classification": level, "issues": issues}))
}

pub(crate) fn inspect(input: &[u8]) -> Result<Value, &'static str> {
    if input.len() > 4 * 1024 * 1024 {
        return Err("wit-request-byte-limit");
    }
    let request: Request = serde_json::from_slice(input).map_err(|_| "invalid-wit-request")?;
    let selected = request.selected.derive()?;
    let contracts: Value =
        serde_json::from_slice(selected.contracts()).map_err(|_| "invalid-contract")?;
    let raw = encode_wit_lock(selected.wit_lock(), PackageLimits::default())
        .map_err(|_| "invalid-lock")?;
    let lock: Value = serde_json::from_slice(&raw).map_err(|_| "invalid-lock")?;
    let change = request
        .previous
        .as_ref()
        .map(|world| compare(&world.derive()?, &selected))
        .transpose()?;
    Ok(
        json!({"schemaVersion":"latent.dev.surface.v1", "imports":selected.imports(),
        "exports":selected.exports(),"contracts":contracts,"lock":lock,"comparison":change}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn world(functions: &str) -> Value {
        let text = format!(
            "package shop:prices@1.0.0; interface api {{ {functions} }} world service {{ export api; }}"
        );
        json!({"world":"shop:prices/service@1.0.0","sources":[{"path":"wit/world.wit","content":text}]})
    }

    #[test]
    fn new_methods_and_changed_input_types_have_different_compatibility() {
        let inspect_change = |new: &str| {
            let input = json!({"previous":world("get: func(name: string) -> string;"), "selected":world(new)});
            inspect(&serde_json::to_vec(&input).unwrap()).unwrap()
        };
        let more =
            inspect_change("get: func(name: string) -> string; tax: func(amount: u32) -> u32;");
        assert_eq!(more["comparison"]["classification"], "compatible");
        let broken = inspect_change("get: func(name: u32) -> string;");
        assert_eq!(broken["comparison"]["classification"], "breaking");
    }
}
