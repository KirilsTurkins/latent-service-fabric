use std::{io, io::Read, sync::Arc};

pub(crate) const CONNECTION_ALLOWANCE: usize = 256 * 1024;
pub(crate) const ROOT_ALLOWANCE: usize = 64 * 1024;
const WRITE_BUFFER_BYTES: usize = 16 * 1024;

pub(crate) fn connect(
    config: Arc<rustls::ClientConfig>,
    name: rustls::pki_types::ServerName<'static>,
) -> Result<rustls::ClientConnection, rustls::Error> {
    let mut connection = rustls::ClientConnection::new(config, name)?;
    connection.set_buffer_limit(Some(WRITE_BUFFER_BYTES));
    Ok(connection)
}

pub(crate) fn plaintext(
    connection: &mut rustls::ClientConnection,
    output: &mut [u8],
) -> io::Result<Option<usize>> {
    match connection.reader().read(output) {
        Ok(count) => Ok(Some(count)),
        Err(error) if error.kind() == io::ErrorKind::WouldBlock => Ok(None),
        Err(error) => Err(error),
    }
}

pub(super) fn configure(
    roots: rustls::RootCertStore,
) -> Result<Arc<rustls::ClientConfig>, rustls::Error> {
    let mut config = rustls::ClientConfig::builder_with_provider(Arc::new(
        rustls::crypto::ring::default_provider(),
    ))
    .with_safe_default_protocol_versions()?
    .with_root_certificates(roots)
    .with_no_client_auth();
    config.resumption = rustls::client::Resumption::disabled();
    config.enable_early_data = false;
    config.cert_decompressors.clear();
    config.key_log = Arc::new(rustls::NoKeyLog);
    config.max_fragment_size = Some(4096);
    Ok(Arc::new(config))
}
