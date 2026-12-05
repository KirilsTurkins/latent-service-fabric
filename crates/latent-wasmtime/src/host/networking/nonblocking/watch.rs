use super::*;
mod events;
use events::EventList;
use wasmtime::component::{ComponentType, Lower};

#[derive(Clone, Copy)]
enum Input {
    Established(u32),
    Connecting(u32),
}

#[derive(ComponentType, Lower)]
#[component(variant)]
enum Observation {
    #[component(name = "ready")]
    Ready(EventList),
    #[component(name = "elapsed")]
    Elapsed,
}

pub(super) fn install(
    host: &mut LinkerInstance<'_, HostState>,
    invoker: Arc<dyn OutboundStreamInvoker>,
) -> wasmtime::Result<()> {
    host.func_wrap_concurrent(
        "observe",
        move |access, (watches, timeout): (WasmList<abi::Watch>, Option<u32>)| {
            let invoker = Arc::clone(&invoker);
            Box::pin(async move {
                let started = Instant::now();
                let count = watches.len();
                let pending = access.with(|mut cx| {
                    checked(cx.as_context_mut(), |store| {
                        if !(1..=native::MAX_WATCHES).contains(&count) {
                            return Err(StreamError::new(StreamErrorCode::InvalidInput));
                        }
                        let session = store
                            .data()
                            .capabilities
                            .session
                            .as_ref()
                            .ok_or_else(|| StreamError::new(StreamErrorCode::Denied))?;
                        let mut memory = session.reserve_host_memory(1024)?;
                        // A fixed guest cursor is lifted only after checking its count. No Store
                        // reference is retained by the provider future or the canonical result.
                        let mut inputs = [(Input::Established(0), native::Interest::default());
                            native::MAX_WATCHES];
                        for (index, dst) in inputs[..count].iter_mut().enumerate() {
                            let watch = watches
                                .get(&mut *store, index)
                                .and_then(Result::ok)
                                .ok_or_else(|| StreamError::new(StreamErrorCode::InvalidInput))?;
                            let target = match watch.target {
                                abi::WatchTarget::Established(handle) => {
                                    Input::Established(handle.rep())
                                }
                                abi::WatchTarget::Connecting(handle) => {
                                    Input::Connecting(handle.rep())
                                }
                            };
                            *dst = (
                                target,
                                native::Interest {
                                    readable: watch.interest.contains(abi::Interest::READABLE),
                                    writable: watch.interest.contains(abi::Interest::WRITABLE),
                                    priority: watch.interest.contains(abi::Interest::PRIORITY),
                                },
                            );
                        }
                        let caps = &store.data().capabilities;
                        let session = caps
                            .session
                            .as_ref()
                            .ok_or_else(|| StreamError::new(StreamErrorCode::Denied))?;
                        let translate = |(target, interest)| -> Result<_, StreamError> {
                            Ok(native::Watch {
                                interest,
                                target: match target {
                                    Input::Established(rep) => {
                                        native::Target::Established(caps.network.connection(rep)?)
                                    }
                                    Input::Connecting(rep) => {
                                        native::Target::Connecting(caps.network.attempt(rep)?)
                                    }
                                },
                            })
                        };
                        let mut selected = [translate(inputs[0])?; native::MAX_WATCHES];
                        for i in 1..count {
                            selected[i] = translate(inputs[i])?;
                        }
                        memory.confirm();
                        let future =
                            invoker.observe(session, &selected[..count], started, timeout)?;
                        Ok((future, memory))
                    })
                })?;
                let result = match pending {
                    Ok((future, memory)) => future.await.and_then(|outcome| match outcome {
                        native::Observation::Elapsed => Ok(Observation::Elapsed),
                        native::Observation::Ready {
                            events,
                            count: actual,
                        } if actual == count => {
                            EventList::new(events.map(flags), count, memory).map(Observation::Ready)
                        }
                        native::Observation::Ready { .. } => {
                            Err(StreamError::new(StreamErrorCode::InvalidState))
                        }
                    }),
                    Err(error) => Err(error),
                };
                access.with(|mut cx| {
                    Ok((checked(cx.as_context_mut(), |_| result)?.map_err(convert_error),))
                })
            })
        },
    )?;
    Ok(())
}

fn flags(events: native::Events) -> abi::Events {
    let mut flags = abi::Events::empty();
    for (enabled, bit) in [
        (events.readable, abi::Events::READABLE),
        (events.writable, abi::Events::WRITABLE),
        (events.priority, abi::Events::PRIORITY),
        (events.hangup, abi::Events::HANGUP),
        (events.error, abi::Events::ERROR),
        (events.connect_complete, abi::Events::CONNECT_COMPLETE),
    ] {
        if enabled {
            flags |= bit;
        }
    }
    flags
}
