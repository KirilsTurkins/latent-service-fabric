//! Optional guest operations on the original Store and provider generations.
use super::{
    checkpoint, complete_connect, convert_error, prepare_connect, publish, resources, synchronize,
    table, trap, wit, ConnectInput, HostState, Kind, Value,
};
use latent_capabilities::broker::network::{
    nonblocking as native, OutboundStreamInvoker, StreamError, StreamErrorCode, StreamOperation,
    StreamReadResult, StreamWriteResult,
};
use latent_component_bindings::host::network_nonblocking::latent::network_nonblocking::streams as abi;
use std::{sync::Arc, time::Instant};
use wasmtime::{
    component::{Linker, LinkerInstance, Resource, ResourceType, WasmList},
    AsContextMut, StoreContextMut,
};

mod watch;

pub(crate) fn install(
    linker: &mut Linker<HostState>,
    invoker: Arc<dyn OutboundStreamInvoker>,
) -> wasmtime::Result<()> {
    let mut host = linker.instance(native::INTERFACE)?;
    resources(&mut host)?;
    attempt_resource(&mut host)?;
    begin(&mut host, Arc::clone(&invoker))?;
    attempts(&mut host)?;
    immediate(&mut host)?;
    watch::install(&mut host, invoker)
}

pub(super) fn attempt_resource(host: &mut LinkerInstance<'_, HostState>) -> wasmtime::Result<()> {
    host.resource(
        "connect-attempt",
        ResourceType::host::<abi::ConnectAttempt>(),
        |mut store, rep| {
            store
                .data_mut()
                .capabilities
                .network
                .remove(rep, Kind::Attempt)
                .map_err(trap)
        },
    )?;
    Ok(())
}

pub(super) fn checked<T>(
    mut store: StoreContextMut<'_, HostState>,
    operation: impl FnOnce(&mut StoreContextMut<'_, HostState>) -> Result<T, StreamError>,
) -> wasmtime::Result<Result<T, StreamError>> {
    checkpoint(&mut store)?;
    let result = operation(&mut store);
    synchronize(&mut store)?;
    Ok(result)
}

async fn settle<T>(operation: StreamOperation<T>) -> Result<T, StreamError> {
    operation?.await
}

fn begin(
    host: &mut LinkerInstance<'_, HostState>,
    invoker: Arc<dyn OutboundStreamInvoker>,
) -> wasmtime::Result<()> {
    host.func_wrap_concurrent(
        "begin-connect",
        move |access, (request,): (ConnectInput,)| {
            let invoker = Arc::clone(&invoker);
            Box::pin(async move {
                let started = Instant::now();
                let opening = access.with(|mut cx| {
                    checked(cx.as_context_mut(), |store| {
                        prepare_connect(store, request, Kind::Attempt, |session, request| {
                            invoker.begin_connect(session, request)
                        })
                    })
                })?;
                let result = complete_connect(opening).await;
                access.with(|mut cx| {
                    let mut store = cx.as_context_mut();
                    let result = checked(store.as_context_mut(), |store| {
                        publish::<_, abi::ConnectAttempt>(
                            &mut store.data_mut().capabilities.network,
                            result?,
                            Kind::Attempt,
                            Value::Attempt,
                        )
                    })?;
                    store.data_mut().record_host_call(started);
                    Ok((result.map_err(convert_error),))
                })
            })
        },
    )?;
    Ok(())
}

fn attempts(host: &mut LinkerInstance<'_, HostState>) -> wasmtime::Result<()> {
    host.func_wrap_concurrent(
        "get-connect-status",
        |access, (attempt,): (Resource<abi::ConnectAttempt>,)| {
            Box::pin(async move {
                let opening = access.with(|mut cx| {
                    checked(cx.as_context_mut(), |store| {
                        store
                            .data()
                            .capabilities
                            .network
                            .attempt(attempt.rep())?
                            .status()
                    })
                })?;
                let result = settle(opening).await;
                access.with(|mut cx| {
                    let status = checked(cx.as_context_mut(), |_| {
                        result.map(|status| match status {
                            native::ConnectStatus::Pending => abi::ConnectStatus::Pending,
                            native::ConnectStatus::Connected => abi::ConnectStatus::Connected,
                            native::ConnectStatus::Failed(error) => {
                                abi::ConnectStatus::Failed(convert_error(error))
                            }
                        })
                    })?;
                    Ok((status.map_err(convert_error),))
                })
            })
        },
    )?;
    host.func_wrap_concurrent(
        "finish-connect",
        |access, (handle,): (Resource<abi::ConnectAttempt>,)| {
            Box::pin(async move {
                let opening = access.with(|mut cx| {
                    let mut store = cx.as_context_mut();
                    // The input is consumed even if the activation or output admission fails.
                    let attempt = store
                        .data_mut()
                        .capabilities
                        .network
                        .take_attempt(handle.rep());
                    checked(store, |store| {
                        let attempt = attempt?;
                        let row = store
                            .data_mut()
                            .capabilities
                            .network
                            .reserve_guarded(Kind::Connection)?;
                        Ok(table::Reserved {
                            value: attempt.finish()?,
                            row,
                        })
                    })
                })?;
                let completed = match opening {
                    Ok(pending) => Ok(table::Reserved {
                        value: pending.value.await,
                        row: pending.row,
                    }),
                    Err(error) => Err(error),
                };
                access.with(|mut cx| {
                    let result = checked(cx.as_context_mut(), |store| {
                        publish::<_, wit::Connection>(
                            &mut store.data_mut().capabilities.network,
                            completed?,
                            Kind::Connection,
                            Value::Connection,
                        )
                    })?;
                    Ok((result.map_err(convert_error),))
                })
            })
        },
    )?;
    host.func_wrap_concurrent(
        "cancel-connect",
        |access, (handle,): (Resource<abi::ConnectAttempt>,)| {
            Box::pin(async move {
                let operation = access.with(|mut cx| {
                    let mut store = cx.as_context_mut();
                    let attempt = store
                        .data_mut()
                        .capabilities
                        .network
                        .take_attempt(handle.rep());
                    checked(store, |_| attempt?.cancel())
                })?;
                let result = settle(operation).await;
                access.with(|mut cx| {
                    Ok((checked(cx.as_context_mut(), |_| result)?.map_err(convert_error),))
                })
            })
        },
    )?;
    Ok(())
}

fn immediate(host: &mut LinkerInstance<'_, HostState>) -> wasmtime::Result<()> {
    host.func_wrap_concurrent(
        "try-read",
        |access, (source, maximum): (Resource<wit::Connection>, u32)| {
            Box::pin(async move {
                let opening = access.with(|mut cx| {
                    checked(cx.as_context_mut(), |store| {
                        let table = &mut store.data_mut().capabilities.network;
                        let row = table.reserve_guarded(Kind::Chunk)?;
                        let value = table.connection(source.rep())?.try_read(maximum as usize)?;
                        Ok(table::Reserved { value, row })
                    })
                })?;
                let completed = match opening {
                    Ok(pending) => Ok(table::Reserved {
                        value: pending.value.await,
                        row: pending.row,
                    }),
                    Err(error) => Err(error),
                };
                access.with(|mut cx| {
                    let result = checked(cx.as_context_mut(), |store| {
                        let pending = completed?;
                        Ok(match pending.value? {
                            StreamReadResult::Bytes(value) => {
                                let rep = pending.row.rep;
                                store.data_mut().capabilities.network.put(
                                    rep,
                                    Kind::Chunk,
                                    Value::Chunk {
                                        value,
                                        delivered: false,
                                    },
                                )?;
                                abi::ReadResult::Bytes(Resource::<wit::Chunk>::new_own(rep))
                            }
                            StreamReadResult::Eof => abi::ReadResult::Eof,
                            StreamReadResult::WouldBlock => abi::ReadResult::WouldBlock,
                        })
                    })?;
                    Ok((result.map_err(convert_error),))
                })
            })
        },
    )?;
    host.func_wrap_concurrent(
        "try-write",
        |access, (target, bytes): (Resource<wit::Connection>, WasmList<u8>)| {
            Box::pin(async move {
                let opening = access.with(|mut cx| {
                    checked(cx.as_context_mut(), |store| {
                        store
                            .data()
                            .capabilities
                            .network
                            .connection(target.rep())?
                            .try_write_from(bytes.len(), &mut || {
                                Ok(bytes.as_le_slice(&*store).to_vec())
                            })
                    })
                })?;
                let result = settle(opening).await;
                access.with(|mut cx| {
                    let result = checked(cx.as_context_mut(), |_| {
                        result.map(|value| match value {
                            StreamWriteResult::Written(count) => abi::WriteResult::Written(count),
                            StreamWriteResult::WouldBlock => abi::WriteResult::WouldBlock,
                        })
                    })?;
                    Ok((result.map_err(convert_error),))
                })
            })
        },
    )?;
    Ok(())
}
