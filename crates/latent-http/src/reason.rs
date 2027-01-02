//! Observe HTTP/1 response metadata before Hyper normalizes the header map.
use crate::HttpError;
use latent_capabilities::broker::{http::MAXIMUM_HTTP_REASON_BYTES, io::IoBuffer};
use std::sync::{Arc, Mutex};

pub(crate) type Capture = Arc<Mutex<Option<Reason>>>;

pub(crate) fn supports_version(version: http::Version) -> bool {
    matches!(version, http::Version::HTTP_10 | http::Version::HTTP_11)
}

pub(crate) struct Reason {
    buffer: IoBuffer,
    head: Result<(u16, usize), HttpError>,
}
impl Reason {
    pub fn new(buffer: IoBuffer) -> Self {
        Self {
            buffer,
            head: Err(HttpError::ConnectionFailed),
        }
    }

    pub fn finish(mut self, status: u16) -> Result<IoBuffer, HttpError> {
        let (actual, length) = self.head?;
        if actual != status {
            return Err(HttpError::ConnectionFailed);
        }
        self.buffer.advance_written(length)?;
        Ok(self.buffer)
    }
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
enum State {
    #[default]
    Start,
    StartLf,
    Prefix,
    Separator,
    Reason,
    ReasonLf,
    Headers,
    HeaderLf,
    Done,
}

#[derive(Default)]
pub(crate) struct Parser {
    state: State,
    // Reuse the status prefix storage for the only two field names we need.
    prefix: [u8; b"transfer-encoding".len()],
    prefix_length: usize,
    status: u16,
    length: usize,
    observed: usize,
    framing: bool,
}
impl Parser {
    fn next_status(&mut self) {
        self.state = State::Start;
        self.prefix_length = 0;
        self.status = 0;
        self.length = 0;
    }
    fn line_complete(&mut self) {
        self.prefix_length = 0;
        self.framing = false;
        self.state = State::Headers;
    }

    fn header_complete(&mut self) {
        if self.prefix_length != 0 {
            self.prefix_length = 0;
            self.state = State::Headers;
        } else if (100..200).contains(&self.status) && self.status != 101 {
            self.next_status();
        } else {
            self.state = State::Done;
        }
    }

    // Hyper removes Content-Length in the presence of Transfer-Encoding.
    // Enforce our single framing field rule before that information is lost.
    fn header_byte(&mut self, byte: u8) -> Result<(), HttpError> {
        if self.prefix_length > self.prefix.len() {
            return Ok(());
        }
        if byte == b':' {
            let name = &self.prefix[..self.prefix_length];
            if name.eq_ignore_ascii_case(b"content-length")
                || name.eq_ignore_ascii_case(b"transfer-encoding")
            {
                if self.framing {
                    return Err(HttpError::ConnectionFailed);
                }
                self.framing = true;
            }
            // Ignore values and names too long to match, even across reads.
            self.prefix_length = self.prefix.len() + 1;
        } else {
            if let Some(slot) = self.prefix.get_mut(self.prefix_length) {
                *slot = byte;
            }
            self.prefix_length += 1;
        }
        Ok(())
    }

    pub fn read(&mut self, bytes: &[u8], capture: Option<&Capture>) -> Result<(), HttpError> {
        if self.state == State::Done || bytes.is_empty() {
            return Ok(());
        }
        if let Some(slot) = capture {
            let mut slot = slot.lock().map_err(|_| HttpError::ConnectionFailed)?;
            if let Some(reason) = slot.as_mut() {
                let result = reason
                    .buffer
                    .spare_mut()
                    .map_err(HttpError::from)
                    .and_then(|target| self.observe(bytes, Some(target)));
                match result {
                    Ok(()) if self.state == State::Done => {
                        reason.head = Ok((self.status, self.length));
                    }
                    Ok(()) => {}
                    Err(error) => {
                        // Preserve the phase API's exact bounded metadata error.
                        reason.head = Err(error);
                        self.state = State::Done;
                        if error == HttpError::ConnectionFailed {
                            return Err(error);
                        }
                    }
                }
                return Ok(());
            }
        }
        let result = self.observe(bytes, None);
        if result.is_err() {
            self.state = State::Done;
        }
        result
    }

    // No header values or body bytes are retained. The optional reason
    // buffer is charged before contact, including for informational replies.
    fn observe(&mut self, bytes: &[u8], mut target: Option<&mut [u8]>) -> Result<(), HttpError> {
        for &byte in bytes {
            if self.state == State::Done {
                break;
            }
            self.observed += 1;
            if self.observed > 32768 {
                return Err(HttpError::ResponseTooLarge);
            }
            match self.state {
                State::Start => match byte {
                    b'\n' => {}
                    b'\r' => self.state = State::StartLf,
                    b'H' => {
                        self.prefix[0] = byte;
                        self.prefix_length = 1;
                        self.state = State::Prefix;
                    }
                    _ => return Err(HttpError::ConnectionFailed),
                },
                State::StartLf => {
                    if byte != b'\n' {
                        return Err(HttpError::ConnectionFailed);
                    }
                    self.state = State::Start;
                }
                State::Prefix => {
                    self.prefix[self.prefix_length] = byte;
                    self.prefix_length += 1;
                    if self.prefix_length == 12 {
                        if !matches!(&self.prefix[..9], b"HTTP/1.0 " | b"HTTP/1.1 ")
                            || !self.prefix[9..12].iter().all(u8::is_ascii_digit)
                        {
                            return Err(HttpError::ConnectionFailed);
                        }
                        self.status = self.prefix[9..12]
                            .iter()
                            .fold(0, |value, digit| value * 10 + u16::from(*digit - b'0'));
                        self.state = State::Separator;
                    }
                }
                State::Separator => match byte {
                    b' ' => self.state = State::Reason,
                    b'\r' => self.state = State::ReasonLf,
                    b'\n' => self.line_complete(),
                    _ => return Err(HttpError::ConnectionFailed),
                },
                State::Reason => match byte {
                    b'\r' => self.state = State::ReasonLf,
                    b'\n' => self.line_complete(),
                    b'\t' | b' '..=b'~' | 0x80..=0xff => {
                        let Some(target) = target.as_deref_mut() else {
                            continue;
                        };
                        if self.length == MAXIMUM_HTTP_REASON_BYTES || self.length == target.len() {
                            return Err(HttpError::ResponseTooLarge);
                        }
                        target[self.length] = byte;
                        self.length += 1;
                    }
                    _ => return Err(HttpError::ConnectionFailed),
                },
                State::ReasonLf => {
                    if byte != b'\n' {
                        return Err(HttpError::ConnectionFailed);
                    }
                    self.line_complete();
                }
                State::Headers => match byte {
                    b'\r' => self.state = State::HeaderLf,
                    b'\n' => self.header_complete(),
                    _ => self.header_byte(byte)?,
                },
                State::HeaderLf => {
                    if byte != b'\n' {
                        return Err(HttpError::ConnectionFailed);
                    }
                    self.header_complete();
                }
                State::Done => unreachable!("completed capture stops before body bytes"),
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fragmented_informational_and_raw_final_reason_do_not_capture_body_or_stale_bytes() {
        let mut parser = Parser::default();
        let mut target = [0; MAXIMUM_HTTP_REASON_BYTES];
        for byte in b"\r\nHTTP/1.1 103 Early hints\r\nX-Test: ignored\r\n\r\nHTTP/1.0 200 Caf\xe9\r\nContent-Length: 4\r\n\r\nbody" {
            parser.observe(&[*byte], Some(&mut target)).unwrap();
        }
        assert!(parser.state == State::Done);
        assert_eq!(parser.status, 200);
        assert_eq!(&target[..parser.length], b"Caf\xe9");
        let before = (parser.observed, target);
        parser
            .observe(b"more body data", Some(&mut target))
            .unwrap();
        assert_eq!((parser.observed, target), before);
    }

    #[test]
    fn framing_uses_complete_field_names_and_stops_before_body_bytes() {
        let wire = b"HTTP/1.1 103 Early\r\nLink: <a>\r\n\r\nHTTP/1.1 200 OK\r\n\
            Content-Length-Extra: 12\r\nX-Note: Transfer-Encoding: chunked\r\n\
            Long-Header-Not-Related: value\r\nContent-Length: 28\r\n\r\n\
            Transfer-Encoding: chunked\r\n";
        let mut parser = Parser::default();
        for byte in wire {
            parser.read(&[*byte], None).unwrap();
        }
        assert!(parser.state == State::Done);
        let wire = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nTRANSFER-ENCODING: chunked\r\n\r\n";
        for split in 0..=wire.len() {
            let mut parser = Parser::default();
            let result = parser
                .read(&wire[..split], None)
                .and_then(|()| parser.read(&wire[split..], None));
            assert_eq!(result, Err(HttpError::ConnectionFailed));
        }
    }

    #[test]
    fn malformed_status_and_bounded_prefix_or_reason_refuse_without_growing_storage() {
        for wire in [
            &b"HTTP/2.0 200 OK\r\n"[..],
            &b"HTTP/1.1 20x Bad\r\n"[..],
            &b"HTTP/1.1 200 forbidden\0value\r\n"[..],
            &b"HTTP/1.1 200 invalid\rX"[..],
        ] {
            let mut parser = Parser::default();
            assert!(matches!(
                parser.observe(wire, Some(&mut [0; MAXIMUM_HTTP_REASON_BYTES])),
                Err(HttpError::ConnectionFailed)
            ));
        }
        let mut target = [0; MAXIMUM_HTTP_REASON_BYTES];
        let mut parser = Parser::default();
        parser.observe(b"HTTP/1.1 200 ", Some(&mut target)).unwrap();
        parser
            .observe(&[b'x'; MAXIMUM_HTTP_REASON_BYTES], Some(&mut target))
            .unwrap();
        assert!(matches!(
            parser.observe(b"x", Some(&mut target)),
            Err(HttpError::ResponseTooLarge)
        ));
        let mut parser = Parser::default();
        parser
            .observe(b"HTTP/1.1 103 Early\r\nX: ", Some(&mut target))
            .unwrap();
        assert!(matches!(
            parser.observe(&vec![b'x'; 32768], Some(&mut target)),
            Err(HttpError::ResponseTooLarge)
        ));
    }
}
