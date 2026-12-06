//! Match the optional timer sysroot against its complete original object graph.
use super::timer_catalogue as records;
use super::{
    Original, Signature, SourceCatalogue, Target, bind_catalogue, relocation, source_role_index,
};

const NODES: usize = 1447;
const ROOTS: usize = 19;
const REFERENCES: usize = 6492;

struct TimerRegistration {
    slot: u32,
    original_offset: usize,
}

struct TimerOriginal {
    origin_head: &'static str,
    origin_recipe: &'static str,
    body_digest: &'static str,
    progress: TimerRegistration,
    release: TimerRegistration,
}

fn registration(
    module: &Original<'_>,
    bindings: &[u32; NODES],
    constructor: usize,
    role: &str,
    signature: Signature<'_>,
) -> Result<TimerRegistration, &'static str> {
    let target = source_role_index(records::NODES, role)?;
    let function = bindings[target];
    if module.signature(function)? != signature
        || module
            .exports
            .iter()
            .any(|entry| entry.kind == 0 && entry.index == function)
        || module
            .table
            .iter()
            .filter(|entry| **entry == function)
            .count()
            != 1
    {
        return Err("rust-timer-original-private-callback");
    }

    // Only the original constructor materializes this callback address. Bind the
    // relocated slot to the actual linked function after proving the whole graph.
    let mut uses = records::NODES.iter().enumerate().flat_map(|(owner, node)| {
        node.references.iter().filter_map(move |reference| {
            matches!(&reference.target, Target::Definition(id) if *id as usize == target)
                .then_some((owner, reference))
        })
    });
    let (owner, reference) = uses
        .next()
        .ok_or("rust-timer-original-registration-missing")?;
    if owner != constructor || reference.kind != 1 || uses.next().is_some() {
        return Err("rust-timer-original-registration-origin");
    }
    let body = module.body(bindings[constructor])?;
    let end = reference
        .offset
        .checked_add(reference.extent)
        .ok_or("rust-timer-original-registration-range")?;
    let bytes = body
        .get(reference.offset..end)
        .ok_or("rust-timer-original-registration-range")?;
    let slot = relocation(bytes, reference)?;
    if module.table.get(slot as usize) != Some(&function) {
        return Err("rust-timer-original-registration-slot");
    }
    Ok(TimerRegistration {
        slot,
        original_offset: reference.offset,
    })
}

/// Verify only original source and callback registration. Component routing and
/// runtime dispatch require their own independent proofs.
fn verify_timer_original(input: &[u8]) -> Result<TimerOriginal, &'static str> {
    let module = Original::parse(input)?;
    let source = SourceCatalogue {
        nodes: records::NODES,
        bodies: records::BODIES,
        roots: records::ROOTS,
    };
    let bindings = bind_catalogue::<NODES, { REFERENCES + ROOTS }>(input, &module, &source, ROOTS)?;
    let constructor = source_role_index(source.nodes, "lsf7runtime12timer_driver6create")?;
    let progress = registration(
        &module,
        &bindings,
        constructor,
        "lsf7runtime12timer_driver8progress",
        Signature {
            params: &[0x7f],
            results: &[0x7f],
        },
    )?;
    let release = registration(
        &module,
        &bindings,
        constructor,
        "lsf7runtime12timer_driver7release",
        Signature {
            params: &[0x7f],
            results: &[],
        },
    )?;
    if progress.slot == release.slot || progress.original_offset == release.original_offset {
        return Err("rust-timer-original-registration-alias");
    }
    Ok(TimerOriginal {
        origin_head: records::ORIGIN_HEAD,
        origin_recipe: records::ORIGIN_RECIPE,
        body_digest: records::BODY_DIGEST,
        progress,
        release,
    })
}

fn source_digest(core: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    Sha256::digest(core)
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

/// Inspect a linked timer core without enabling an execution route.
pub fn inspect_timer_original(core: &[u8]) -> Result<String, &'static str> {
    let proof = verify_timer_original(core)?;
    let receipt = format!(
        concat!(
            "{{\n  \"schemaVersion\":\"latent.rust.timer-original-source.v1\",\n",
            "  \"originalCore\":\"sha256:{}\",\n  \"catalogueOriginHead\":\"{}\",\n",
            "  \"catalogueOriginRecipe\":\"{}\",\n  \"catalogueBodyDigest\":\"{}\",\n",
            "  \"progress\":{{\"tableSlot\":{},\"originalOffset\":{}}},\n",
            "  \"release\":{{\"tableSlot\":{},\"originalOffset\":{}}},\n",
            "  \"runtimeQualified\":false\n}}\n"
        ),
        source_digest(core),
        proof.origin_head,
        proof.origin_recipe,
        proof.body_digest,
        proof.progress.slot,
        proof.progress.original_offset,
        proof.release.slot,
        proof.release.original_offset,
    );
    Ok(receipt)
}

#[cfg(test)]
mod tests {
    use super::*;
    const DELAY: &[u8] = include_bytes!("../rust_catalogue/timer-v1/ordinary-delay-original.wasm");
    const POOL: &[u8] = include_bytes!("../rust_catalogue/worker-u64-v1/original-core.wasm");

    #[test]
    fn concurrent_delays_share_the_original_runtime_and_keep_separate_application_code() {
        let delta = include_bytes!("../rust_catalogue/timer-v1/concurrent-delays.delta");
        let concurrent = crate::rust_original_delta::reconstruct(DELAY, delta).unwrap();
        assert_eq!(
            source_digest(&concurrent),
            "16295ada4c67e273275cc96521df1a3fc5e0887c3f7bd578f7cc8c8232d40705"
        );
        let proof = verify_timer_original(&concurrent).unwrap();
        assert_eq!(
            (
                proof.progress.original_offset,
                proof.release.original_offset
            ),
            (1213, 1219)
        );
        assert_ne!(proof.progress.slot, proof.release.slot);
    }

    #[test]
    fn released_delay_registers_two_private_typed_callbacks() {
        let proof = verify_timer_original(DELAY).unwrap();
        assert_eq!(
            (
                proof.progress.original_offset,
                proof.release.original_offset
            ),
            (1213, 1219)
        );
        assert_ne!(proof.progress.slot, proof.release.slot);
        assert!(super::super::verify(POOL).is_ok());
        assert!(verify_timer_original(POOL).is_err());
    }
}
