use poll::Pollable as ClosedPoll;
use streams::{Input as ClosedInput, Output as ClosedOutput, StreamFailure as ClosedError};
include!("../closed_support.rs");

use exports::wasi::sockets::{ip_name_lookup, network};
use std::cell::Cell;

struct NumericAddress {
    address: Cell<Option<network::Ipv4Address>>,
    _slot: quota::Slot,
}

impl ip_name_lookup::Guest for ClosedRuntime {
    type ResolveAddressStream = NumericAddress;

    fn resolve_addresses(
        _: network::NetworkBorrow<'_>,
        name: String,
    ) -> Result<ip_name_lookup::ResolveAddressStream, network::ErrorCode> {
        // This profile parses dotted IPv4 locally. Hostnames require a separately granted resolver.
        let address: std::net::Ipv4Addr =
            name.parse().map_err(|_| network::ErrorCode::AccessDenied)?;
        let [a, b, c, d] = address.octets();
        Ok(ip_name_lookup::ResolveAddressStream::new(NumericAddress {
            address: Cell::new(Some((a, b, c, d))),
            _slot: quota::Slot::new(),
        }))
    }
}

impl ip_name_lookup::GuestResolveAddressStream for NumericAddress {
    fn resolve_next_address(&self) -> Result<Option<network::IpAddress>, network::ErrorCode> {
        Ok(self.address.take().map(network::IpAddress::Ipv4))
    }

    fn subscribe(&self) -> io::poll::Pollable {
        ClosedPoll::closed()
    }
}
