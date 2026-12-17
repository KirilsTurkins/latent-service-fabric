//! Bounded nonblocking client I/O shared by the runtime and the booted provider.
//! The caller owns readiness, deadlines and any more specific native fault.
use rustls::ClientConnection;
use std::io::{self, Read, Write};

const HANDSHAKE_BYTES: usize = 32 * 1024;

#[derive(Default)]
pub(crate) struct Handshake {
    received: usize,
    sent: usize,
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Progress {
    Readable,
    Writable,
    Complete,
}

#[derive(Debug)]
pub(crate) enum Failure {
    Exhausted,
    Io,
    Protocol(rustls::Error),
}

struct CappedWriter<'a, W> {
    wire: &'a mut W,
    remaining: usize,
}

impl<W: Write> Write for CappedWriter<'_, W> {
    fn write(&mut self, input: &[u8]) -> io::Result<usize> {
        if self.remaining == 0 {
            return Err(io::ErrorKind::WriteZero.into());
        }
        let count = self.wire.write(&input[..input.len().min(self.remaining)])?;
        self.remaining -= count;
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.wire.flush()
    }
}

// Ok(None) means the same connection must resume on the next readiness wake.
fn transfer(result: io::Result<usize>) -> Result<Option<usize>, Failure> {
    match result {
        Ok(count) => Ok(Some(count)),
        Err(error) if error.kind() == io::ErrorKind::WouldBlock => Ok(None),
        Err(_) => Err(Failure::Io),
    }
}

fn drain(
    connection: &mut ClientConnection,
    wire: &mut impl Write,
    sent: &mut usize,
    limit: usize,
) -> Result<(), Failure> {
    while connection.wants_write() {
        if *sent >= limit {
            return Err(Failure::Exhausted);
        }
        let mut writer = CappedWriter {
            wire,
            remaining: limit - *sent,
        };
        match transfer(connection.write_tls(&mut writer))? {
            None => break,
            Some(0) => return Err(Failure::Io),
            Some(count) => *sent += count,
        }
    }
    Ok(())
}

pub(crate) fn flush(
    connection: &mut ClientConnection,
    wire: &mut impl Write,
) -> Result<(), Failure> {
    // Only the already buffered application records are eligible to drain.
    drain(connection, wire, &mut 0, usize::MAX)
}

/// Accept one plaintext prefix only after the previous wire flight drains.
/// The caller retains the accepted count across a subsequent flush failure.
pub(crate) fn accept(
    connection: &mut ClientConnection,
    input: &[u8],
) -> Result<Option<usize>, Failure> {
    if connection.wants_write() || connection.is_handshaking() {
        return Ok(None);
    }
    Ok(transfer(connection.writer().write(input))?.filter(|&count| count > 0))
}

pub(crate) fn receive(
    connection: &mut ClientConnection,
    wire: &mut impl Read,
) -> Result<Option<usize>, Failure> {
    let count = transfer(connection.read_tls(wire))?;
    if count.is_some() {
        // Include transport EOF so rustls can distinguish truncation from close_notify.
        connection
            .process_new_packets()
            .map_err(Failure::Protocol)?;
    }
    Ok(count)
}

impl Handshake {
    pub(crate) fn step(
        &mut self,
        connection: &mut ClientConnection,
        wire: &mut (impl Read + Write),
    ) -> Result<Progress, Failure> {
        drain(connection, wire, &mut self.sent, HANDSHAKE_BYTES)?;
        if connection.wants_write() {
            return Ok(Progress::Writable);
        }
        if !connection.is_handshaking() {
            return Ok(Progress::Complete);
        }
        if self.received >= HANDSHAKE_BYTES {
            return Err(Failure::Exhausted);
        }
        let mut input = wire.take((HANDSHAKE_BYTES - self.received) as u64);
        match receive(connection, &mut input)? {
            Some(0) => return Err(Failure::Io),
            Some(count) => self.received += count,
            None => return Ok(Progress::Readable),
        }
        // The last outbound flight is subject to the same cumulative cap.
        Ok(if connection.wants_write() {
            Progress::Writable
        } else if connection.is_handshaking() {
            Progress::Readable
        } else {
            Progress::Complete
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Wire {
        capacity: usize,
        input: &'static [u8],
    }

    impl Write for Wire {
        fn write(&mut self, input: &[u8]) -> io::Result<usize> {
            if self.capacity == 0 {
                return Err(io::ErrorKind::WouldBlock.into());
            }
            let count = self.capacity.min(input.len());
            self.capacity -= count;
            Ok(count)
        }

        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }

    impl Read for Wire {
        fn read(&mut self, output: &mut [u8]) -> io::Result<usize> {
            self.input.read(output)
        }
    }

    fn client() -> ClientConnection {
        let config =
            super::super::client_profile::configure(rustls::RootCertStore::empty()).unwrap();
        super::super::client_profile::connect(config, "stream.test".try_into().unwrap()).unwrap()
    }

    #[test]
    fn plaintext_is_never_accepted_before_the_peer_handshake() {
        let mut connection = client();
        assert_eq!(accept(&mut connection, b"held").unwrap(), None);
        flush(&mut connection, &mut io::sink()).unwrap();
        assert!(!connection.wants_write());
        assert_eq!(accept(&mut connection, b"held").unwrap(), None);
    }

    #[test]
    fn ciphertext_retries_cannot_renew_the_write_budget() {
        let mut connection = client();
        let mut handshake = Handshake {
            received: 0,
            sent: HANDSHAKE_BYTES - 7,
        };
        let mut wire = Wire {
            capacity: 4,
            input: &[],
        };
        assert_eq!(
            handshake.step(&mut connection, &mut wire).unwrap(),
            Progress::Writable
        );
        assert_eq!(handshake.sent, HANDSHAKE_BYTES - 3);
        wire.capacity = 10;
        assert!(matches!(
            handshake.step(&mut connection, &mut wire),
            Err(Failure::Exhausted)
        ));
        assert_eq!(wire.capacity, 7);
        assert_eq!(handshake.sent, HANDSHAKE_BYTES);
    }

    #[test]
    fn input_is_capped_before_parsing_the_next_fragment() {
        let mut connection = client();
        let mut handshake = Handshake {
            received: HANDSHAKE_BYTES - 2,
            sent: 0,
        };
        let mut wire = Wire {
            capacity: HANDSHAKE_BYTES,
            input: &[22, 3, 3, 0, 4],
        };
        assert_eq!(
            handshake.step(&mut connection, &mut wire).unwrap(),
            Progress::Readable
        );
        assert!(matches!(
            handshake.step(&mut connection, &mut wire),
            Err(Failure::Exhausted)
        ));
        assert_eq!(wire.input, &[3, 0, 4]);
    }
}
