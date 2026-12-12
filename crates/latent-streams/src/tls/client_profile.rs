use std::sync::Arc;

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
