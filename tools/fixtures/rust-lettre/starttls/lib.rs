use lettre::{address::Envelope, SmtpTransport, Transport};
use std::time::Duration;
use lettre::transport::smtp::client::{Certificate, Tls, TlsParameters};

pub fn submit(port: u16) -> Result<String, String> {
    let envelope = Envelope::new(Some("sender@example.test".parse().unwrap()),
                                 vec!["recipient@example.test".parse().unwrap()]).unwrap();
    let tls = TlsParameters::builder("mail.sdk.test".into())
        .add_root_certificate(Certificate::from_pem(include_bytes!("root.pem")).unwrap())
        .build().unwrap();
    let client = SmtpTransport::builder_dangerous("127.0.0.1")
        .tls(Tls::Required(tls)).port(port).timeout(Some(Duration::from_secs(2))).build();
    let reply = client.send_raw(&envelope, b"Subject: ordinary client\r\n\r\nmessage\r\n");
    reply.map(|response| response.code().to_string()).map_err(|error| error.to_string())
}
