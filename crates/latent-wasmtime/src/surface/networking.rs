use super::incompatible;
use latent_core::PlatformError;
use wasmtime::{
    component::{
        types::{ComponentFunc, ComponentInstance, ComponentItem},
        Type,
    },
    Engine,
};

/// This finite linear-memory profile uses borrowed WasmStr/WasmList cursors.
/// Reject transcoding and GC canonical options before any Store exists so host
/// parameter lifting cannot allocate an unbounded string before prepayment.
pub(crate) fn validate_encoding(bytes: &[u8]) -> Result<(), PlatformError> {
    use wasmparser::{CanonicalFunction, CanonicalOption, Parser, Payload};
    let invalid = || incompatible("outbound streams require UTF-8 linear canonical memory");
    for payload in Parser::new(0).parse_all(bytes) {
        if let Payload::ComponentCanonicalSection(section) = payload.map_err(|_| invalid())? {
            for function in section {
                let options = match function.map_err(|_| invalid())? {
                    CanonicalFunction::Lift { options, .. }
                    | CanonicalFunction::Lower { options, .. } => options,
                    _ => continue,
                };
                if options.iter().any(|option| {
                    matches!(
                        option,
                        CanonicalOption::UTF16
                            | CanonicalOption::CompactUTF16
                            | CanonicalOption::Gc
                    )
                }) {
                    return Err(invalid());
                }
            }
        }
    }
    Ok(())
}

pub(crate) fn validate(
    name: &str,
    function: &ComponentFunc,
    interface: &ComponentInstance,
    engine: &Engine,
) -> Result<(), PlatformError> {
    let mismatch = || {
        incompatible("outbound stream ownership or async signature does not match the host profile")
    };
    if function.async_() != (name != "inspect") {
        return Err(mismatch());
    }
    let handle = |ty: Option<Type>, resource: &str, owned: bool| {
        let Some((_, item)) = interface
            .exports(engine)
            .find(|(name, _)| *name == resource)
        else {
            return false;
        };
        let ComponentItem::Resource(expected) = item.ty else {
            return false;
        };
        match ty {
            Some(Type::Own(actual)) if owned => actual == expected,
            Some(Type::Borrow(actual)) if !owned => actual == expected,
            _ => false,
        }
    };
    let first = function.params().next().map(|(_, ty)| ty);
    if name == "inspect" {
        return if handle(first, "connection", false) {
            Ok(())
        } else {
            Err(mismatch())
        };
    }
    let Some(Type::Result(result)) = function.results().next() else {
        return Err(mismatch());
    };
    let valid = match name {
        "begin-connect" => handle(result.ok(), "connect-attempt", true),
        "get-connect-status" => handle(first, "connect-attempt", false),
        "finish-connect" => {
            handle(first, "connect-attempt", true) && handle(result.ok(), "connection", true)
        }
        "cancel-connect" => handle(first, "connect-attempt", true),
        "try-read" => {
            let bytes = match result.ok() {
                Some(Type::Variant(outcome)) => outcome
                    .cases()
                    .find(|case| case.name == "bytes")
                    .and_then(|case| case.ty),
                _ => None,
            };
            handle(first, "connection", false) && handle(bytes, "chunk", true)
        }
        "try-write" => handle(first, "connection", false),
        "observe" => {
            let target = match first {
                Some(Type::List(list)) => match list.ty() {
                    Type::Record(watch) => watch
                        .fields()
                        .find(|field| field.name == "target")
                        .map(|field| field.ty),
                    _ => None,
                },
                _ => None,
            };
            let Some(Type::Variant(target)) = target else {
                return Err(mismatch());
            };
            let actual = |name| {
                target
                    .cases()
                    .find(|case| case.name == name)
                    .and_then(|case| case.ty)
            };
            handle(actual("established"), "connection", false)
                && handle(actual("connecting"), "connect-attempt", false)
        }
        "resolve" => {
            matches!(first, Some(Type::String)) && matches!(result.ok(), Some(Type::Record(_)))
        }
        "connect" => handle(result.ok(), "connection", true),
        "read" => {
            let chunk = match result.ok() {
                Some(Type::Option(value)) => Some(value.ty()),
                _ => None,
            };
            handle(first, "connection", false) && handle(chunk, "chunk", true)
        }
        "write" | "ready" | "shutdown" => handle(first, "connection", false),
        "chunk-bytes" => handle(first, "chunk", false),
        "close" => handle(first, "connection", true),
        _ => false,
    };
    if valid {
        Ok(())
    } else {
        Err(mismatch())
    }
}

/// Every retained v1 handle in the companion must alias the original nominal
/// resource. Compilers may remove an unused type from the component import.
pub(crate) fn validate_companion_aliases(
    component: &wasmtime::component::types::Component,
    engine: &Engine,
) -> Result<(), PlatformError> {
    use latent_capabilities::broker::network::{
        named_ipv4, nonblocking::INTERFACE, STREAM_CAPABILITY,
    };
    let instance = |selected| {
        component
            .imports(engine)
            .find_map(|(name, item)| match item.ty {
                ComponentItem::ComponentInstance(instance) if name == selected => Some(instance),
                _ => None,
            })
    };
    let companion = instance(INTERFACE);
    let original = instance(STREAM_CAPABILITY);
    let named = instance(named_ipv4::INTERFACE);
    for (consumer, owner, alias) in [
        (&companion, &original, "connection"),
        (&companion, &original, "chunk"),
        (&named, &original, "connection"),
        (&named, &companion, "connect-attempt"),
    ] {
        let resource = |interface: &ComponentInstance| {
            interface
                .exports(engine)
                .find_map(|(name, item)| match item.ty {
                    ComponentItem::Resource(value) if name == alias => Some(value),
                    _ => None,
                })
        };
        if let Some(value) = consumer.as_ref().and_then(resource) {
            if owner.as_ref().and_then(resource) != Some(value) {
                return Err(incompatible(
                    "nonblocking stream handle differs from its original resource",
                ));
            }
        }
    }
    Ok(())
}
