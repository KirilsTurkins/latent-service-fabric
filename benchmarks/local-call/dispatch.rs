use latent_guest::service::{self, CallOptions, InvocationOutcome, PlatformErrorCode, Target};
async fn dispatch(service_name: &str, contract: &str, mode: u32, text: &str) -> u32 {
    let function = match mode {
        4 => "fail",
        5 => "trap",
        _ => "answer",
    };
    let payload = if matches!(mode, 4 | 5) {
        b"[]".to_vec()
    } else {
        format!("[{mode},\"{text}\"]").into_bytes()
    };
    let result = service::call(
        Target {
            tenant: None,
            service: format!("examples/{service_name}"),
            contract: contract.into(),
            function: function.into(),
            route: Some(service_name.into()),
        },
        payload,
        "application/vnd.latent.wit-values.v1+json".into(),
        CallOptions {
            deadline_unix_millis: None,
            priority: 0,
            idempotency_key: None,
            metadata: vec![],
        },
    )
    .await;
    match result {
        InvocationOutcome::Success(value) => {
            let bytes = value.payload.as_slice();
            assert!(bytes.len() >= 3 && bytes[0] == b'[' && bytes[bytes.len() - 1] == b']');
            core::str::from_utf8(&bytes[1..bytes.len() - 1])
                .unwrap()
                .parse()
                .unwrap()
        }
        InvocationOutcome::DeclaredError(value) if mode == 4 => {
            assert!(!value.payload.is_empty());
            10
        }
        InvocationOutcome::PlatformFailure(error) => match error.code {
            PlatformErrorCode::PermissionDenied => 11,
            PlatformErrorCode::Cancelled => 12,
            PlatformErrorCode::DeadlineExceeded => 13,
            PlatformErrorCode::ResourceExhausted => 14,
            PlatformErrorCode::GuestTrap => 15,
            code => panic!("unexpected local failure: {code:?}"),
        },
        _ => panic!("unexpected local outcome"),
    }
}
