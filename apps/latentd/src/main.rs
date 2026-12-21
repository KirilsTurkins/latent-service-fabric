//! Data-plane node runtime entry point.

fn main() -> std::process::ExitCode {
    #[cfg(feature = "measurement-stages")]
    let output = std::env::var_os("LSF_STAGE_OUTPUT").map(|path| {
        let stride = std::env::var("LSF_STAGE_STRIDE")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(64);
        assert!(
            latent_core::measurement::begin(stride, 131_072),
            "invalid sample stride"
        );
        std::fs::File::create_new(path).expect("fresh stage output file")
    });
    let result = latentd::main_entry();
    #[cfg(feature = "measurement-stages")]
    if let Some(output) = output {
        latent_core::measurement::write(std::io::BufWriter::new(output)).expect("write stages");
    }
    result
}
