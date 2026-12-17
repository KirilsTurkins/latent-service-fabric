use crate::exports::wasi::sockets::{instance_network, network, tcp, tcp_create_socket};
use crate::latent::{network::streams as v1, network_nonblocking::streams as v2};
use crate::{
    io,
    poll::Pollable,
    quota::Slot,
    streams::{Input, Output, Session},
    ClosedRuntime,
};
use std::{cell::RefCell, rc::Rc};

pub use network::ErrorCode as Error;
use network::{IpAddressFamily, IpSocketAddress, NetworkBorrow};

pub struct Network {
    _slot: Slot,
}
impl network::Guest for ClosedRuntime {
    type Network = Network;
}
impl network::GuestNetwork for Network {}
impl instance_network::Guest for ClosedRuntime {
    fn instance_network() -> network::Network {
        network::Network::new(Network { _slot: Slot::new() })
    }
}

pub fn error(failure: &v1::StreamError) -> Error {
    use v1::ErrorCode as Host;
    match failure.code {
        Host::Denied | Host::Revoked => Error::AccessDenied,
        Host::InvalidInput => Error::InvalidArgument,
        Host::InvalidState => Error::InvalidState,
        Host::Unsupported => Error::NotSupported,
        Host::Exhausted => Error::OutOfMemory,
        Host::Timeout => Error::Timeout,
        Host::ConnectFailed => Error::ConnectionRefused,
        Host::DnsFailed => Error::NameUnresolvable,
        Host::Cancelled => Error::ConnectionAborted,
        Host::TlsFailed | Host::IoFailed | Host::Uncertain => Error::Unknown,
    }
}

pub enum State {
    Idle,
    Changing,
    Connecting(Rc<v2::ConnectAttempt>, IpSocketAddress),
    Open(Rc<Session>, IpSocketAddress),
    Failed(Error),
}

pub struct Socket {
    state: Rc<RefCell<State>>,
    _slot: Slot,
}
impl tcp::Guest for ClosedRuntime {
    type TcpSocket = Socket;
}
impl tcp_create_socket::Guest for ClosedRuntime {
    fn create_tcp_socket(family: IpAddressFamily) -> Result<tcp::TcpSocket, Error> {
        if !matches!(family, IpAddressFamily::Ipv4) {
            return Err(Error::NotSupported);
        }
        let slot = Slot::new();
        Ok(tcp::TcpSocket::new(Socket {
            state: Rc::new(RefCell::new(State::Idle)),
            _slot: slot,
        }))
    }
}

impl tcp::GuestTcpSocket for Socket {
    fn start_connect(&self, _: NetworkBorrow<'_>, address: IpSocketAddress) -> Result<(), Error> {
        let IpSocketAddress::Ipv4(ip) = &address else {
            return Err(Error::NotSupported);
        };
        if !matches!(*self.state.borrow(), State::Idle) {
            return Err(Error::InvalidState);
        }
        *self.state.borrow_mut() = State::Changing;
        let (a, b, c, d) = ip.address;
        let request = v1::ConnectRequest {
            host: format!("{a}.{b}.{c}.{d}"),
            port: ip.port,
            transport: v1::Transport::Tcp,
            timeout_millis: None,
        };
        match v2::begin_connect(&request) {
            Ok(attempt) => {
                *self.state.borrow_mut() = State::Connecting(Rc::new(attempt), address);
                Ok(())
            }
            Err(failure) => {
                let e = error(&failure);
                *self.state.borrow_mut() = State::Failed(e);
                Err(e)
            }
        }
    }

    fn finish_connect(
        &self,
    ) -> Result<(io::streams::InputStream, io::streams::OutputStream), Error> {
        let prior = self.state.replace(State::Changing);
        let State::Connecting(attempt, remote) = prior else {
            let code = match prior {
                State::Failed(e) => e,
                State::Changing => Error::ConcurrencyConflict,
                _ => Error::NotInProgress,
            };
            self.state.replace(prior);
            return Err(code);
        };
        match v2::get_connect_status(&attempt) {
            Ok(v2::ConnectStatus::Pending) => {
                self.state.replace(State::Connecting(attempt, remote));
                return Err(Error::WouldBlock);
            }
            Err(e) => {
                let code = error(&e);
                self.state.replace(State::Failed(code));
                return Err(code);
            }
            Ok(v2::ConnectStatus::Connected | v2::ConnectStatus::Failed(_)) => {}
        }
        let attempt = match Rc::try_unwrap(attempt) {
            Ok(attempt) => attempt,
            Err(attempt) => {
                self.state.replace(State::Connecting(attempt, remote));
                return Err(Error::ConcurrencyConflict);
            }
        };
        let conn = match v2::finish_connect(attempt) {
            Ok(c) => c,
            Err(e) => {
                let code = error(&e);
                self.state.replace(State::Failed(code));
                return Err(code);
            }
        };
        let shared = Rc::new(Session::new(conn));
        self.state.replace(State::Open(shared.clone(), remote));
        Ok((Input::socket(shared.clone()), Output::socket(shared)))
    }
    fn remote_address(&self) -> Result<IpSocketAddress, Error> {
        match &*self.state.borrow() {
            State::Open(_, remote) => Ok(*remote),
            _ => Err(Error::InvalidState),
        }
    }
    fn subscribe(&self) -> io::poll::Pollable {
        Pollable::socket(self.state.clone())
    }
    fn shutdown(&self, direction: tcp::ShutdownType) -> Result<(), Error> {
        let shared = match &*self.state.borrow() {
            State::Open(shared, _) => shared.clone(),
            _ => return Err(Error::InvalidState),
        };
        let mode = match direction {
            tcp::ShutdownType::Send => v1::ShutdownMode::Send,
            tcp::ShutdownType::Receive => v1::ShutdownMode::Receive,
            tcp::ShutdownType::Both => v1::ShutdownMode::Both,
        };
        shared.shutdown(mode)
    }

    fn start_bind(&self, _: NetworkBorrow<'_>, _: IpSocketAddress) -> Result<(), Error> {
        Err(Error::AccessDenied)
    }
    fn finish_bind(&self) -> Result<(), Error> {
        Err(Error::NotInProgress)
    }
    fn start_listen(&self) -> Result<(), Error> {
        Err(Error::AccessDenied)
    }
    fn finish_listen(&self) -> Result<(), Error> {
        Err(Error::NotInProgress)
    }
    fn accept(
        &self,
    ) -> Result<
        (
            tcp::TcpSocket,
            io::streams::InputStream,
            io::streams::OutputStream,
        ),
        Error,
    > {
        Err(Error::AccessDenied)
    }
    fn is_listening(&self) -> bool {
        false
    }
    fn local_address(&self) -> Result<IpSocketAddress, Error> {
        Err(Error::NotSupported)
    }
    fn set_listen_backlog_size(&self, _: u64) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn keep_alive_enabled(&self) -> Result<bool, Error> {
        Err(Error::NotSupported)
    }
    fn set_keep_alive_enabled(&self, _: bool) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn keep_alive_idle_time(&self) -> Result<u64, Error> {
        Err(Error::NotSupported)
    }
    fn set_keep_alive_idle_time(&self, _: u64) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn keep_alive_interval(&self) -> Result<u64, Error> {
        Err(Error::NotSupported)
    }
    fn set_keep_alive_interval(&self, _: u64) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn keep_alive_count(&self) -> Result<u32, Error> {
        Err(Error::NotSupported)
    }
    fn set_keep_alive_count(&self, _: u32) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn hop_limit(&self) -> Result<u8, Error> {
        Err(Error::NotSupported)
    }
    fn set_hop_limit(&self, _: u8) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn receive_buffer_size(&self) -> Result<u64, Error> {
        Err(Error::NotSupported)
    }
    fn set_receive_buffer_size(&self, _: u64) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
    fn send_buffer_size(&self) -> Result<u64, Error> {
        Err(Error::NotSupported)
    }
    fn set_send_buffer_size(&self, _: u64) -> Result<(), Error> {
        Err(Error::NotSupported)
    }
}
