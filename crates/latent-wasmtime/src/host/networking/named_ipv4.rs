//! Named addresses are POD in C but have no guest-visible authority. The host
//! looks up a reference only in its original Store and rechecks the endpoint.
use super::{
    complete_connect, convert_error,
    nonblocking::{attempt_resource, checked},
    publish, resources, table, wit, HostState, Kind, Opening, Value,
};
use latent_capabilities::broker::{
    network::{
        named_ipv4::{ResolvedAddress, INTERFACE},
        OutboundStreamInvoker, StreamError, StreamErrorCode, StreamOperation,
    },
    CapabilitySession,
};
use latent_component_bindings::host::network_nonblocking::latent::network_nonblocking::streams::ConnectAttempt;
use latent_policy::capability::{StreamEndpoint, StreamTransport};
use std::{net::Ipv4Addr, sync::Arc, time::Instant};
use wasmtime::{
    component::{ComponentType, Lift, Linker, Lower, WasmStr},
    AsContextMut, StoreContextMut,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq, ComponentType, Lift, Lower)]
#[component(record)]
pub(super) struct Reference {
    high: u64,
    low: u64,
}

impl Reference {
    fn issue() -> Result<Self, StreamError> {
        let mut bytes = [0; 16];
        getrandom::fill(&mut bytes).map_err(|_| StreamError::new(StreamErrorCode::Exhausted))?;
        let (high, low) = bytes.split_at(8);
        let reference = Self {
            high: u64::from_ne_bytes(high.try_into().expect("fixed word")),
            low: u64::from_ne_bytes(low.try_into().expect("fixed word")),
        };
        if reference.high == 0 || reference.low == 0 {
            return Err(StreamError::new(StreamErrorCode::Exhausted));
        }
        Ok(reference)
    }
}

#[derive(Clone, Copy, ComponentType, Lift, Lower)]
#[component(record)]
struct Target {
    address: u32,
    reference: Reference,
}

fn prepare_lookup(
    store: &mut StoreContextMut<'_, HostState>,
    host: WasmStr,
    port: u16,
    invoker: &dyn OutboundStreamInvoker,
) -> Result<Opening<Box<dyn ResolvedAddress>>, StreamError> {
    let denied = || StreamError::new(StreamErrorCode::Denied);
    if store.data().transaction.is_attached() {
        return Err(denied());
    }
    let session = store
        .data()
        .capabilities
        .session
        .as_ref()
        .ok_or_else(denied)?;
    let mut memory = session.reserve_host_memory(512)?;
    let name = host
        .to_str(&*store)
        .map_err(|_| StreamError::new(StreamErrorCode::InvalidInput))?;
    if port == 0
        || name.is_empty()
        || name.len() > 253
        || !name.is_ascii()
        || !matches!(name, std::borrow::Cow::Borrowed(_))
    {
        return Err(StreamError::new(StreamErrorCode::InvalidInput));
    }
    let endpoint = StreamEndpoint {
        host: name.into_owned(),
        port,
        transport: StreamTransport::Tcp,
    };
    memory.confirm();
    let caps = &mut store.data_mut().capabilities;
    let session = caps.session.as_ref().ok_or_else(denied)?;
    caps.network.initialize(session)?;
    let row = caps.network.reserve_address()?;
    let future = invoker.resolve_ipv4(session, &endpoint)?;
    Ok(table::Reserved {
        value: (future, memory),
        row,
    })
}

fn prepare_resolved<T>(
    store: &mut StoreContextMut<'_, HostState>,
    target: Target,
    port: u16,
    kind: Kind,
    start: impl FnOnce(&dyn ResolvedAddress, &CapabilitySession, Ipv4Addr, u16) -> StreamOperation<T>,
) -> Result<Opening<T>, StreamError> {
    let denied = || StreamError::new(StreamErrorCode::Denied);
    if store.data().transaction.is_attached() {
        return Err(denied());
    }
    let caps = &mut store.data_mut().capabilities;
    let session = caps.session.as_ref().ok_or_else(denied)?;
    let mut memory = session.reserve_host_memory(512)?;
    caps.network.initialize(session)?;
    let row = caps.network.reserve_guarded(kind)?;
    let original = caps.network.address(target.reference)?;
    let future = start(original, session, Ipv4Addr::from_bits(target.address), port)?;
    memory.confirm();
    Ok(table::Reserved {
        value: (future, memory),
        row,
    })
}

pub(crate) fn install(
    linker: &mut Linker<HostState>,
    invoker: Arc<dyn OutboundStreamInvoker>,
) -> wasmtime::Result<()> {
    let mut host = linker.instance(INTERFACE)?;
    resources(&mut host)?;
    attempt_resource(&mut host)?;
    host.func_wrap_concurrent("resolve", move |access, (name, port): (WasmStr, u16)| {
        let invoker = Arc::clone(&invoker);
        Box::pin(async move {
            let time = Instant::now();
            let opening = access.with(|mut cx| {
                checked(cx.as_context_mut(), |store| {
                    prepare_lookup(store, name, port, invoker.as_ref())
                })
            })?;
            let result = complete_connect(opening).await;
            access.with(|mut cx| {
                let mut store = cx.as_context_mut();
                let result = checked(store.as_context_mut(), |store| {
                    let reserved = result?;
                    let record = reserved.value?;
                    let address = record.address().to_bits();
                    let reference = Reference::issue()?;
                    let table = &mut store.data_mut().capabilities.network;
                    if record.valid_until() <= Instant::now() {
                        return Err(StreamError::new(StreamErrorCode::Timeout));
                    }
                    if table.address(reference).is_ok() {
                        return Err(StreamError::new(StreamErrorCode::Exhausted));
                    }
                    table.put(
                        reserved.row.rep,
                        Kind::NamedAddress,
                        Value::NamedAddress(reference, record),
                    )?;
                    Ok(Target { address, reference })
                })?;
                store.data_mut().record_host_call(time);
                Ok((result.map_err(convert_error),))
            })
        })
    })?;
    host.func_wrap_concurrent("connect", |access, (target, port): (Target, u16)| {
        Box::pin(async move {
            let time = Instant::now();
            let opening = access.with(|mut cx| {
                checked(cx.as_context_mut(), |store| {
                    prepare_resolved(
                        store,
                        target,
                        port,
                        Kind::Connection,
                        |record, session, ip, port| record.connect(session, ip, port),
                    )
                })
            })?;
            let result = complete_connect(opening).await;
            access.with(|mut cx| {
                let mut store = cx.as_context_mut();
                let result = checked(store.as_context_mut(), |store| {
                    publish::<_, wit::Connection>(
                        &mut store.data_mut().capabilities.network,
                        result?,
                        Kind::Connection,
                        Value::Connection,
                    )
                })?;
                store.data_mut().record_host_call(time);
                Ok((result.map_err(convert_error),))
            })
        })
    })?;
    host.func_wrap_concurrent("begin-connect", |access, (target, port): (Target, u16)| {
        Box::pin(async move {
            let time = Instant::now();
            let opening = access.with(|mut cx| {
                checked(cx.as_context_mut(), |store| {
                    prepare_resolved(
                        store,
                        target,
                        port,
                        Kind::Attempt,
                        |record, session, ip, port| record.begin_connect(session, ip, port),
                    )
                })
            })?;
            let result = complete_connect(opening).await;
            access.with(|mut cx| {
                let mut store = cx.as_context_mut();
                let result = checked(store.as_context_mut(), |store| {
                    publish::<_, ConnectAttempt>(
                        &mut store.data_mut().capabilities.network,
                        result?,
                        Kind::Attempt,
                        Value::Attempt,
                    )
                })?;
                store.data_mut().record_host_call(time);
                Ok((result.map_err(convert_error),))
            })
        })
    })?;
    Ok(())
}
