use lettre::{address::Envelope, SmtpTransport, Transport};
use std::time::Duration;

pub fn submit(port: u16) -> Result<u16, String> {
    let envelope = Envelope::new(Some("sender@example.test".parse().unwrap()),
                                 vec!["recipient@example.test".parse().unwrap()]).unwrap();
    let client = SmtpTransport::builder_dangerous("127.0.0.1")
        .port(port).timeout(Some(Duration::from_secs(120))).build();
    let response = client.send_raw(&envelope, b"Subject: ordinary client\r\n\r\n..message\r\n")
        .map_err(|error| error.to_string())?;
    response.code().to_string().parse::<u16>().map_err(|error| error.to_string())
}
