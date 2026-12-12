use super::rustls;

fn exact_certificate(
    params: &rcgen::CertificateParams,
    key: &rcgen::KeyPair,
    issuer: Option<&rcgen::Issuer<'_, rcgen::KeyPair>>,
    wanted: usize,
) -> rcgen::Certificate {
    let mut payload = wanted - 512;
    for _ in 0..4 {
        let mut params = params.clone();
        let [high, low] = u16::try_from(payload)
            .expect("bounded extension")
            .to_be_bytes();
        let mut content = vec![4, 0x82, high, low];
        content.resize(payload + 4, 0);
        params.custom_extensions = vec![rcgen::CustomExtension::from_oid_content(
            &[1, 3, 6, 1, 4, 1, 55555, 1],
            content,
        )];
        let cert = match issuer {
            Some(issuer) => params.signed_by(key, issuer).unwrap(),
            None => params.self_signed(key).unwrap(),
        };
        if cert.der().len() == wanted {
            return cert;
        }
        payload = if cert.der().len() < wanted {
            payload + wanted - cert.der().len()
        } else {
            payload - (cert.der().len() - wanted)
        };
    }
    panic!("fixed Ed25519 certificate size did not converge");
}

fn authority_params(name: &str) -> rcgen::CertificateParams {
    let mut params = rcgen::CertificateParams::new(Vec::<String>::new()).unwrap();
    params
        .distinguished_name
        .push(rcgen::DnType::CommonName, name);
    params.is_ca = rcgen::IsCa::Ca(rcgen::BasicConstraints::Unconstrained);
    params.key_usages = vec![
        rcgen::KeyUsagePurpose::KeyCertSign,
        rcgen::KeyUsagePurpose::CrlSign,
        rcgen::KeyUsagePurpose::DigitalSignature,
    ];
    params
}

pub(super) struct Identity {
    pub(super) roots: Vec<rustls::pki_types::CertificateDer<'static>>,
    pub(super) chain: Vec<rustls::pki_types::CertificateDer<'static>>,
    pub(super) key: rustls::pki_types::PrivateKeyDer<'static>,
}

pub(super) fn generate() -> Identity {
    let mut roots = Vec::new();
    let mut root_certificate = None;
    let mut root_issuer = None;
    for ordinal in 0..8 {
        let params = authority_params(&format!("profile-root-{ordinal}"));
        let key = rcgen::KeyPair::generate_for(&rcgen::PKCS_ED25519).unwrap();
        let cert = exact_certificate(&params, &key, None, 4096);
        roots.push(cert.der().clone());
        if ordinal == 0 {
            root_certificate = Some(cert.der().clone());
            root_issuer = Some(rcgen::Issuer::new(params, key));
        }
    }
    assert_eq!(roots.len(), 8);
    let mut issuer = root_issuer.unwrap();
    let mut chain = vec![root_certificate.unwrap()];
    // Exact pinned webpki permits six subordinate CAs; leaf+six+root fills
    // the captured TLS parser's eight-entry profile without a fake chain.
    for ordinal in 0..6 {
        let params = authority_params(&format!("profile-intermediate-{ordinal}"));
        let key = rcgen::KeyPair::generate_for(&rcgen::PKCS_ED25519).unwrap();
        let cert = exact_certificate(&params, &key, Some(&issuer), 3300);
        chain.insert(0, cert.der().clone());
        issuer = rcgen::Issuer::new(params, key);
    }
    let mut params = rcgen::CertificateParams::new(vec!["stream.test".into()]).unwrap();
    params.extended_key_usages = vec![rcgen::ExtendedKeyUsagePurpose::ServerAuth];
    let key = rcgen::KeyPair::generate().unwrap();
    let leaf = exact_certificate(&params, &key, Some(&issuer), 3300);
    chain.insert(0, leaf.der().clone());
    assert_eq!(chain.len(), 8);
    let key = rustls::pki_types::PrivateKeyDer::Pkcs8(rustls::pki_types::PrivatePkcs8KeyDer::from(
        key.serialize_der(),
    ));
    Identity { roots, chain, key }
}
