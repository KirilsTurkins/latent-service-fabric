//! Explicit local-demo publisher/builder trust, using the real admission path.
//! This is never production trust and is not a compiler or a provenance oracle.
#[path = "capsule_authoring/mod.rs"]
mod authoring;
#[path = "capsule_authoring/fixture_tls.rs"]
mod fixture_tls;

fn main() {
    if let Err(error) = run() {
        eprintln!("capsule demo signing failed: {error}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args = std::env::args_os().skip(1).collect::<Vec<_>>();
    if args.first().is_some_and(|mode| {
        mode.as_encoded_bytes()
            .starts_with(b"fixture-sign-installed-java-")
            || mode == "fixture-check-installed-java-child"
    }) {
        return authoring::sign_installed_java(&args);
    }
    if (4..=19).contains(&args.len()) && args[0] == "demo-sign-application" {
        return authoring::sign_application(
            args[1].to_str().ok_or("application tenant must be UTF-8")?,
            std::path::Path::new(&args[2]),
            &args[3..],
        );
    }
    if (3..=4).contains(&args.len()) && args[0] == "demo-sign-static" {
        return authoring::sign_static(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
            args.get(3).map(std::path::Path::new),
        );
    }
    if args.len() == 4 && args[0] == "demo-sign-update" {
        return authoring::sign_update(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
            std::path::Path::new(&args[3]),
        );
    }
    if args.len() == 3 && args[0] == "demo-sign-rust-transaction" {
        return authoring::sign_rust_transaction(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
        );
    }
    if args.len() == 4 && args[0] == "demo-sign-transaction-revision" {
        return authoring::sign_transaction_revision(
            args[1].to_str().ok_or("fixture generation")?.parse()?,
            std::path::Path::new(&args[2]),
            std::path::Path::new(&args[3]),
        );
    }
    if (3..=18).contains(&args.len()) && args[0] == "demo-sign-transaction" {
        return authoring::sign_transaction(std::path::Path::new(&args[1]), &args[2..]);
    }
    if (4..=18).contains(&args.len()) && args[0] == "demo-sign-stateful-reference" {
        return authoring::sign_stateful_reference(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-client-and-recovery" {
        return authoring::sign_client_and_recovery(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
            std::path::Path::new(&args[3]),
        );
    }
    if args.len() == 3 && args[0] == "demo-sign-neutral-resources" {
        return authoring::sign_neutral_resources(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
        );
    }
    if args.len() == 3 && args[0] == "fixture-sign-shared-java-server" {
        return authoring::sign_shared_server(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
        );
    }
    if (4..=5).contains(&args.len()) && args[0] == "demo-check-stale-proofs" {
        return authoring::check_stale_proofs(
            std::path::Path::new(&args[1]),
            std::path::Path::new(&args[2]),
            &args[3..],
        );
    }
    if args.len() == 2 && args[0] == "fixture-tls" {
        return fixture_tls::create(std::path::Path::new(&args[1]));
    }
    if args.len() == 8 && args[0] == "fixture-sign-current-java-inputs" {
        return authoring::sign_current_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("current fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 9 && args[0] == "fixture-sign-current-java-with-negative" {
        return authoring::sign_current_java_with_negative(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("current fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 8 && args[0] == "fixture-sign-rebuilt-current-java-inputs" {
        return authoring::sign_rebuilt_current_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("rebuilt current fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 8 && args[0] == "fixture-sign-fresh-http-current-java-inputs" {
        return authoring::sign_fresh_http_current_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("fresh HTTP current fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-early-http-input" {
        return authoring::sign_early_http(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("early fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-java-child-input" {
        return authoring::sign_child(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("child fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-java-values-input" {
        return authoring::sign_values_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("values fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 8 && args[0] == "fixture-sign-native-memory-current-java-inputs" {
        return authoring::sign_native_memory_current_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("native memory current fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-rebuilt-early-http-input" {
        return authoring::sign_rebuilt_early_http(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("rebuilt early fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-reconstructed-early-http-input" {
        return authoring::sign_reconstructed_early_http(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("reconstructed early fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-november-early-http-input" {
        return authoring::sign_november_early_http(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("November early fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-recovery-event-java-input" {
        return authoring::sign_recovery_event_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("event fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-live-event-java-input" {
        return authoring::sign_live_event_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("event fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-captured-event-java-input" {
        return authoring::sign_captured_event_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("event fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 4 && args[0] == "fixture-sign-poststage-http-java-input" {
        return authoring::sign_poststage_http_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("poststage fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 8 && args[0] == "fixture-sign-reconstructed-current-java-inputs" {
        return sign_reconstructed_current(&args);
    }
    if args.len() == 8 && args[0] == "fixture-sign-refreshed-current-java-inputs" {
        return sign_refreshed_current(&args);
    }
    if args.len() == 8 && args[0] == "fixture-sign-current-465-java-inputs" {
        return authoring::sign_current_465_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("current fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() == 8 && args[0] == "fixture-sign-november-current-java-inputs" {
        return authoring::sign_november_current_java(
            std::path::Path::new(&args[1]),
            args[2]
                .to_str()
                .ok_or("November fixture source must be UTF-8")?,
            &args[3..],
        );
    }
    if args.len() < 3
        || !matches!(args[0].to_str(), Some("demo-sign" | "demo-sign-separated"))
        || args.len() > 18
    {
        return Err("usage: capsule_authoring <demo-sign|demo-sign-separated> <new-private-output> <build-directory>... (at most 16 builds), or demo-sign-transaction <new-private-output> <completed-build>... (at most 16 transaction builds), or demo-sign-stateful-reference <new-private-output> <Angular-build> <completed-transaction-build>... (at most 15 backends), or demo-sign-rust-transaction <new-private-output> <completed-build>, or demo-check-stale-proofs <new-private-output> <policy> <signed-package-directory>... (at most 2 packages); development qualification only".into());
    }
    if args[0] == "demo-sign-separated" {
        authoring::sign_demo_separated(std::path::Path::new(&args[1]), &args[2..])
    } else {
        authoring::sign_demo(std::path::Path::new(&args[1]), &args[2..])
    }
}

fn sign_reconstructed_current(
    args: &[std::ffi::OsString],
) -> Result<(), Box<dyn std::error::Error>> {
    authoring::sign_reconstructed_current_java(
        std::path::Path::new(&args[1]),
        args[2]
            .to_str()
            .ok_or("reconstructed current fixture source must be UTF-8")?,
        &args[3..],
    )
}

fn sign_refreshed_current(args: &[std::ffi::OsString]) -> Result<(), Box<dyn std::error::Error>> {
    authoring::sign_refreshed_current_java(
        std::path::Path::new(&args[1]),
        args[2]
            .to_str()
            .ok_or("refreshed current fixture source must be UTF-8")?,
        &args[3..],
    )
}
