//! Match the optional timer sysroot against its complete original object graph.
use super::{
    Node, Original, Signature, SourceCatalogue, Target, bind_catalogue, relocation,
    source_role_index,
};
use super::{OriginalBindings, idle_timer_catalogue, progress_timer_catalogue, timer_catalogue};

const ROOTS: usize = 19;
const CREATE: &str = "__lsf_rust_timer_create";

struct TimerCatalogue {
    source: SourceCatalogue,
    origin_head: &'static str,
    origin_recipe: &'static str,
    body_digest: &'static str,
    registration_owner: &'static str,
}

const ORIGINAL: TimerCatalogue = TimerCatalogue {
    source: SourceCatalogue {
        nodes: timer_catalogue::NODES,
        bodies: timer_catalogue::BODIES,
        roots: timer_catalogue::ROOTS,
    },
    origin_head: timer_catalogue::ORIGIN_HEAD,
    origin_recipe: timer_catalogue::ORIGIN_RECIPE,
    body_digest: timer_catalogue::BODY_DIGEST,
    registration_owner: "lsf7runtime12timer_driver6create",
};

const IDLE_WORKER: TimerCatalogue = TimerCatalogue {
    source: SourceCatalogue {
        nodes: idle_timer_catalogue::NODES,
        bodies: idle_timer_catalogue::BODIES,
        roots: idle_timer_catalogue::ROOTS,
    },
    origin_head: idle_timer_catalogue::ORIGIN_HEAD,
    origin_recipe: idle_timer_catalogue::ORIGIN_RECIPE,
    body_digest: idle_timer_catalogue::BODY_DIGEST,
    registration_owner: CREATE,
};

const PROGRESS_WORKER: TimerCatalogue = TimerCatalogue {
    source: SourceCatalogue {
        nodes: progress_timer_catalogue::NODES,
        bodies: progress_timer_catalogue::BODIES,
        roots: progress_timer_catalogue::ROOTS,
    },
    origin_head: progress_timer_catalogue::ORIGIN_HEAD,
    origin_recipe: progress_timer_catalogue::ORIGIN_RECIPE,
    body_digest: progress_timer_catalogue::BODY_DIGEST,
    registration_owner: CREATE,
};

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
    nodes: &[Node],
    bindings: &[u32],
    constructor: usize,
    role: &str,
    signature: Signature<'_>,
) -> Result<TimerRegistration, &'static str> {
    let target = source_role_index(nodes, role)?;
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
    let mut uses = nodes.iter().enumerate().flat_map(|(owner, node)| {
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
    let create = module.export(CREATE, 0)?;
    let size = module.body(create)?.len();
    // Inlining changes the exported constructor from a short forwarding wrapper
    // into the registration site. Size selects one finite graph to check. Every
    // original body, node, relocation and private incoming use still has to bind.
    let idle_create = source_role_index(IDLE_WORKER.source.nodes, CREATE)?;
    if size == IDLE_WORKER.source.nodes[idle_create].size {
        verify_worker(input, &module).map(|(receipt, _)| receipt)
    } else {
        verify_registration::<1447, { 6492 + ROOTS }>(input, &module, &ORIGINAL)
            .map(|(receipt, _)| receipt)
    }
}

fn verify_registration<const NODES: usize, const QUEUE: usize>(
    input: &[u8],
    module: &Original<'_>,
    catalogue: &TimerCatalogue,
) -> Result<(TimerOriginal, [u32; NODES]), &'static str> {
    let source = &catalogue.source;
    let bindings = bind_catalogue::<NODES, QUEUE>(input, module, source, ROOTS)?;
    let constructor = source_role_index(source.nodes, catalogue.registration_owner)?;
    let progress = registration(
        module,
        source.nodes,
        &bindings,
        constructor,
        "lsf7runtime12timer_driver8progress",
        Signature {
            params: &[0x7f],
            results: &[0x7f],
        },
    )?;
    let release = registration(
        module,
        source.nodes,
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
    if catalogue.registration_owner == CREATE {
        let register = source_role_index(source.nodes, "lsf7runtime13executor_root8register")?;
        let feeds_register = source.nodes[constructor].references.windows(3).any(|site| {
            site[0].offset == progress.original_offset
                && site[1].offset == release.original_offset
                && site[2].kind == 0
                && matches!(site[2].target, Target::Definition(id) if id as usize == register)
        });
        if feeds_register {
            only_constructor_registers(module, bindings[constructor], bindings[register])?;
        } else {
            return Err("rust-timer-original-root-registration");
        }
    }
    Ok((
        TimerOriginal {
            origin_head: catalogue.origin_head,
            origin_recipe: catalogue.origin_recipe,
            body_digest: catalogue.body_digest,
            progress,
            release,
        },
        bindings,
    ))
}

fn verify_worker(
    input: &[u8],
    module: &Original<'_>,
) -> Result<(TimerOriginal, OriginalBindings), &'static str> {
    // Both workers have identical export sizes and commit callee lengths.
    // Match one complete graph. Never combine bindings across generations.
    if let Ok((receipt, bindings)) =
        verify_registration::<1462, { 6626 + ROOTS }>(input, module, &PROGRESS_WORKER)
    {
        return Ok((receipt, OriginalBindings::ProgressTimer(bindings)));
    }
    verify_registration::<1459, { 6579 + ROOTS }>(input, module, &IDLE_WORKER)
        .map(|(receipt, bindings)| (receipt, OriginalBindings::IdleTimer(bindings)))
}

pub(super) fn worker_bindings(
    input: &[u8],
    module: &Original<'_>,
) -> Result<OriginalBindings, &'static str> {
    verify_worker(input, module).map(|(_, bindings)| bindings)
}

fn only_constructor_registers(
    module: &Original<'_>,
    constructor: u32,
    registrar: u32,
) -> Result<(), &'static str> {
    use wasmparser::{BinaryReader, FunctionBody, Operator};

    if module.table.contains(&registrar)
        || module
            .exports
            .iter()
            .any(|entry| entry.kind == 0 && entry.index == registrar)
    {
        return Err("rust-timer-original-private-registrar");
    }
    let mut calls = 0;
    for (index, body) in module.bodies.iter().enumerate() {
        let caller = u32::try_from(module.imports.len() + index)
            .map_err(|_| "rust-timer-original-function-count")?;
        let function = FunctionBody::new(BinaryReader::new(body, 0));
        let mut reader = function
            .get_operators_reader()
            .map_err(|_| "rust-timer-registrar-operators")?;
        while !reader.eof() {
            match reader.read().map_err(|_| "rust-timer-registrar-operator")? {
                Operator::Call { function_index }
                    if function_index == registrar && caller == constructor =>
                {
                    calls += 1;
                }
                Operator::Call { function_index }
                | Operator::ReturnCall { function_index }
                | Operator::RefFunc { function_index }
                    if function_index == registrar =>
                {
                    return Err("rust-timer-original-registrar-caller");
                }
                _ => {}
            }
        }
    }
    if calls != 1 {
        return Err("rust-timer-original-registrar-count");
    }
    Ok(())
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
    fn timer_workers_with_guard_progress_bind_both_application_graphs() {
        let cases: &[(&[u8], &[u8], &str)] = &[
            (
                include_bytes!("../rust_catalogue/timer-progress-v1/reused-worker.delta"),
                include_bytes!("../rust_catalogue/timer-progress-v1/reuse-normal.delta"),
                "3ab1e25571ae2703f93869798d5a1d4723e360d1f376d29428e6c1f9f7c66887",
            ),
            (
                include_bytes!("../rust_catalogue/timer-progress-v1/concurrent-deadlines.delta"),
                include_bytes!("../rust_catalogue/timer-progress-v1/overlap-normal.delta"),
                "9b9bcc2fe83d6b838fde8cbbbb7e09ddd2382e4cb09c4dc7131c830ae9b694b9",
            ),
        ];
        for (delta, encoded, digest) in cases {
            let original = crate::rust_original_delta::reconstruct(DELAY, delta).unwrap();
            assert_eq!(source_digest(&original), *digest);
            let proof = verify_timer_original(&original).unwrap();
            assert_eq!(proof.body_digest, progress_timer_catalogue::BODY_DIGEST);
            assert_eq!(
                (
                    proof.progress.original_offset,
                    proof.release.original_offset
                ),
                (1228, 1234)
            );
            let (derived, receipt) =
                crate::rust_component::derive_rust_public_core(&original).unwrap();
            assert_eq!(
                receipt.catalogue_body_digest,
                progress_timer_catalogue::BODY_DIGEST
            );
            assert!(receipt.private_callbacks_isolated);
            let normal = crate::rust_original_delta::reconstruct(&derived, encoded).unwrap();
            let component =
                crate::rust_component::verify_rust_component_routing(&original, &normal).unwrap();
            assert!(component.actual_component_graph_authenticated);
            assert_eq!(
                component.catalogue_body_digest,
                progress_timer_catalogue::BODY_DIGEST
            );
            let previous = crate::rust_original_delta::reconstruct(
                DELAY,
                include_bytes!("../rust_catalogue/timer-idle-v1/reused-worker.delta"),
            )
            .unwrap();
            assert_eq!(
                crate::rust_component::verify_rust_component_routing(&previous, &normal).err(),
                Some("rust-component-timer-envelope-source-mismatch")
            );
        }
    }

    #[test]
    fn idle_worker_uses_the_same_original_registration_in_independent_applications() {
        let cases: &[(&[u8], &[u8], &str)] = &[
            (
                include_bytes!("../rust_catalogue/timer-idle-v1/reused-worker.delta"),
                include_bytes!("../rust_catalogue/timer-idle-v1/reuse-normal.delta"),
                "5c7b394e067905aac29e1da087ee054ddadb3cd2b9196a9e65b5f1c47d267393",
            ),
            (
                include_bytes!("../rust_catalogue/timer-idle-v1/concurrent-deadlines.delta"),
                include_bytes!("../rust_catalogue/timer-idle-v1/overlap-normal.delta"),
                "818ddb090ead6c5e695dc43571aed2258dd8756220bc9e9738fb1da9098b0b98",
            ),
        ];
        for (delta, normal_delta, digest) in cases {
            let original = crate::rust_original_delta::reconstruct(DELAY, delta).unwrap();
            assert_eq!(source_digest(&original), *digest);
            let proof = verify_timer_original(&original).unwrap();
            assert_eq!(proof.body_digest, idle_timer_catalogue::BODY_DIGEST);
            assert_eq!(
                (
                    proof.progress.original_offset,
                    proof.release.original_offset
                ),
                (1228, 1234)
            );
            assert_ne!(proof.progress.slot, proof.release.slot);
            let (derived, receipt) =
                crate::rust_component::derive_rust_public_core(&original).unwrap();
            assert!(derived.starts_with(b"\0asm"));
            assert_eq!(
                receipt.catalogue_body_digest,
                idle_timer_catalogue::BODY_DIGEST
            );
            assert!(receipt.private_callbacks_isolated);
            let normal = crate::rust_original_delta::reconstruct(&derived, normal_delta).unwrap();
            let component =
                crate::rust_component::verify_rust_component_routing(&original, &normal).unwrap();
            assert!(component.actual_component_graph_authenticated);
            assert_eq!(
                component.catalogue_body_digest,
                receipt.catalogue_body_digest
            );
        }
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
