//! The pinned BCL links datagram entry points even when the application only uses TCP.
use crate::{
    exports::wasi::{
        io::poll::Pollable,
        sockets::{
            network::{ErrorCode, IpAddressFamily, IpSocketAddress, NetworkBorrow},
            udp::{
                self, GuestIncomingDatagramStream, GuestOutgoingDatagramStream, GuestUdpSocket,
                IncomingDatagram, IncomingDatagramStream, OutgoingDatagram, OutgoingDatagramStream,
                UdpSocket,
            },
            udp_create_socket,
        },
    },
    ClosedRuntime,
};

pub enum Unavailable {}
impl udp_create_socket::Guest for ClosedRuntime {
    fn create_udp_socket(_: IpAddressFamily) -> Result<UdpSocket, ErrorCode> {
        Err(ErrorCode::NotSupported)
    }
}
impl udp::Guest for ClosedRuntime {
    type UdpSocket = Unavailable;
    type IncomingDatagramStream = Unavailable;
    type OutgoingDatagramStream = Unavailable;
}
impl GuestUdpSocket for Unavailable {
    fn start_bind(&self, _: NetworkBorrow<'_>, _: IpSocketAddress) -> Result<(), ErrorCode> {
        match *self {}
    }
    fn finish_bind(&self) -> Result<(), ErrorCode> {
        match *self {}
    }
    fn stream(
        &self,
        _: Option<IpSocketAddress>,
    ) -> Result<(IncomingDatagramStream, OutgoingDatagramStream), ErrorCode> {
        match *self {}
    }
    fn local_address(&self) -> Result<IpSocketAddress, ErrorCode> {
        match *self {}
    }
    fn remote_address(&self) -> Result<IpSocketAddress, ErrorCode> {
        match *self {}
    }
    fn unicast_hop_limit(&self) -> Result<u8, ErrorCode> {
        match *self {}
    }
    fn set_unicast_hop_limit(&self, _: u8) -> Result<(), ErrorCode> {
        match *self {}
    }
    fn receive_buffer_size(&self) -> Result<u64, ErrorCode> {
        match *self {}
    }
    fn set_receive_buffer_size(&self, _: u64) -> Result<(), ErrorCode> {
        match *self {}
    }
    fn send_buffer_size(&self) -> Result<u64, ErrorCode> {
        match *self {}
    }
    fn set_send_buffer_size(&self, _: u64) -> Result<(), ErrorCode> {
        match *self {}
    }
    fn subscribe(&self) -> Pollable {
        match *self {}
    }
}
impl GuestIncomingDatagramStream for Unavailable {
    fn receive(&self, _: u64) -> Result<Vec<IncomingDatagram>, ErrorCode> {
        match *self {}
    }
    fn subscribe(&self) -> Pollable {
        match *self {}
    }
}
impl GuestOutgoingDatagramStream for Unavailable {
    fn check_send(&self) -> Result<u64, ErrorCode> {
        match *self {}
    }
    fn send(&self, _: Vec<OutgoingDatagram>) -> Result<u64, ErrorCode> {
        match *self {}
    }
    fn subscribe(&self) -> Pollable {
        match *self {}
    }
}
