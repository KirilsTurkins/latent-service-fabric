//! Optional companion to the original stream interface and resource identities.
use super::{OutboundStream, StreamError, StreamOperation};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ConnectStatus {
    Pending,
    Connected,
    Failed(StreamError),
}

pub trait ConnectAttempt: std::any::Any + Send + Sync {
    fn status(&self) -> StreamOperation<ConnectStatus>;
    fn finish(self: Box<Self>) -> StreamOperation<Box<dyn OutboundStream>>;
    fn cancel(self: Box<Self>) -> StreamOperation<()>;
}

pub const INTERFACE: &str = "latent:network-nonblocking/streams@0.2.0";
pub const MAX_WATCHES: usize = 8;
pub const MAX_TARGETS: usize = 2;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Interest {
    pub readable: bool,
    pub writable: bool,
    pub priority: bool,
}

impl Interest {
    #[must_use]
    pub const fn union(self, other: Self) -> Self {
        Self {
            readable: self.readable || other.readable,
            writable: self.writable || other.writable,
            priority: self.priority || other.priority,
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Events {
    pub readable: bool,
    pub writable: bool,
    pub priority: bool,
    pub hangup: bool,
    pub error: bool,
    pub connect_complete: bool,
}

impl Events {
    #[must_use]
    pub const fn requested(self, interest: Interest) -> Self {
        Self {
            readable: self.readable && interest.readable,
            writable: self.writable && interest.writable,
            priority: self.priority && interest.priority,
            ..self
        }
    }
}

#[derive(Clone, Copy)]
pub enum Target<'a> {
    Established(&'a dyn OutboundStream),
    Connecting(&'a dyn ConnectAttempt),
}

#[derive(Clone, Copy)]
pub struct Watch<'a> {
    pub target: Target<'a>,
    pub interest: Interest,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Observation {
    Ready {
        events: [Events; MAX_WATCHES],
        count: usize,
    },
    Elapsed,
}
