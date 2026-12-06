use std::collections::BTreeSet;
use std::env;
use std::ffi::OsStr;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const PLATFORM_WIT_RELATIVE: &str = "wit/platform";
const RUNTIME_WIT_RELATIVE: &str = "wit/platform/runtime";
const ECHO_WIT_RELATIVE: &str = "examples/echo-contract/wit";

fn main() -> io::Result<()> {
    let manifest_dir = PathBuf::from(
        env::var_os("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR must be set by Cargo"),
    );
    let repository_root = manifest_dir
        .parent()
        .and_then(Path::parent)
        .expect("latent-component-bindings must remain under crates/");
    let output = PathBuf::from(env::var_os("OUT_DIR").expect("OUT_DIR must be set by Cargo"));
    let platform_wit = repository_root.join(PLATFORM_WIT_RELATIVE);
    let runtime_wit = output.join("runtime-wit");
    let echo_wit = output.join("echo-wit");
    let phase3_wit = output.join("phase3-wit");
    let streaming_wit = output.join("streaming-wit");
    let blob_wit = output.join("blob-wit");
    let transaction_wit = output.join("transaction-wit");

    stage_runtime_world(&platform_wit, &runtime_wit, "runtime")?;
    stage_runtime_world(&platform_wit, &phase3_wit, "runtime-phase3")?;
    stage_echo_world(repository_root, &echo_wit)?;
    write_host_bindings(&output, &runtime_wit, &echo_wit)?;
    write_guest_bindings(&output, &runtime_wit)?;
    write_phase3_bindings(&output, &phase3_wit)?;
    stage_runtime_world(&platform_wit, &streaming_wit, "runtime-phase3-streaming")?;
    write_streaming_bindings(&output, &streaming_wit)?;
    stage_runtime_world(&platform_wit, &blob_wit, "runtime-phase3-blobs")?;
    write_blob_bindings(&output, &blob_wit)?;
    stage_runtime_world(&platform_wit, &transaction_wit, "runtime-phase4")?;
    write_transaction_guest_bindings(&output, &transaction_wit)?;
    write_result_payload_bindings(&output, &platform_wit)?;
    write_web_bindings(&output, &platform_wit)?;
    write_activation_bindings(&output, &platform_wit)?;
    write_native_bindings(&output, &platform_wit)?;
    write_http_phase_bindings(&output, &platform_wit)?;
    write_network_nonblocking_bindings(&output, &platform_wit)?;

    println!(
        "cargo:rerun-if-changed={}",
        repository_root.join(RUNTIME_WIT_RELATIVE).display()
    );
    println!(
        "cargo:rerun-if-changed={}",
        repository_root.join(ECHO_WIT_RELATIVE).display()
    );
    println!("cargo:rerun-if-changed={}", platform_wit.display());
    Ok(())
}

fn write_result_payload_bindings(output: &Path, platform: &Path) -> io::Result<()> {
    let wit = output.join("result-payload-wit");
    recreate(&wit)?;
    copy_wit_tree(&platform.join("state"), &wit.join("deps/state"))?;
    copy_wit_tree(
        &platform.join("payload-retention"),
        &wit.join("deps/payload-retention"),
    )?;
    fs::write(
        wit.join("world.wit"),
        "package latent:result-payload-host@0.1.0; world profile { import latent:payloads/retention@0.1.0; }\n",
    )?;
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("result_payload_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
        path: {path}, world: "latent:result-payload-host/profile@0.1.0",
        imports: {{ default: async | trappable }}, exports: {{ default: async }},
        with: {{ "latent:state/key-value@0.2.0": crate::host::transaction::latent::state::key_value }},
    }});"#
        ),
    )?;
    fs::write(
        output.join("result_payload_guest.rs"),
        format!(
            r#"wit_bindgen::generate!({{
        path: {path}, world: "latent:result-payload-host/profile@0.1.0",
        with: {{ "latent:state/key-value@0.2.0": crate::transaction_guest::latent::state::key_value }},
        type_section_suffix: "-phase4-result-payload",
        generate_all,
    }});"#
        ),
    )
}

fn write_native_bindings(output: &Path, platform: &Path) -> io::Result<()> {
    let wit = output.join("native-wit");
    recreate(&wit)?;
    copy_wit_tree(
        &platform.join("native-runtime"),
        &wit.join("deps/native-runtime"),
    )?;
    copy_wit_tree(
        &platform.join("activation-runtime"),
        &wit.join("deps/activation-runtime"),
    )?;
    fs::write(wit.join("world.wit"), "package latent:native-host@0.1.0; world support { import latent:runtime/activation@0.1.0; import latent:runtime-native/threads@0.1.0; }\n")?;
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("native_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
        path: {path}, world: "latent:native-host/support@0.1.0",
        imports: {{ default: async }}, exports: {{ default: async }},
        with: {{ "latent:runtime/activation@0.1.0": crate::host::activation::latent::runtime::activation }},
    }});"#
        ),
    )
}

fn write_web_bindings(output: &Path, platform: &Path) -> io::Result<()> {
    let wit = output.join("web-wit");
    recreate(&wit)?;
    copy_wit_tree(&platform.join("web"), &wit)?;
    copy_wit_tree(&platform.join("context"), &wit.join("deps/context"))?;
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("web_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
        path: {path}, world: "latent:web/application-service@0.1.0",
        imports: {{ default: async }}, exports: {{ default: async }},
        with: {{ "latent:context/context@0.1.0": crate::host::runtime::latent::context::context }},
    }});"#
        ),
    )?;
    fs::write(
        output.join("web_guest.rs"),
        format!(
            r#"wit_bindgen::generate!({{
        path: {path}, world: "latent:web/application-service@0.1.0", generate_all, pub_export_macro: true,
    }});"#
        ),
    )
}

fn stage_runtime_world(platform_wit: &Path, destination: &Path, world: &str) -> io::Result<()> {
    recreate(destination)?;
    fs::create_dir_all(destination.join("deps"))?;
    copy_wit_tree(&platform_wit.join(world), destination)?;
    // These aggregate worlds deliberately contain only exact interface imports.
    // Loading unrelated package versions can rename generated Rust modules.
    let source = fs::read_to_string(platform_wit.join(world).join("world.wit"))?;
    let mut required = BTreeSet::new();
    for line in source.lines() {
        if let Some(import) = line
            .trim()
            .strip_prefix("import ")
            .and_then(|s| s.strip_suffix(';'))
        {
            let (package, interface) = import.split_once('/').expect("versioned aggregate import");
            let (_, version) = interface
                .rsplit_once('@')
                .expect("versioned aggregate import");
            required.insert(format!("{package}@{version}"));
        }
    }

    let mut packages = fs::read_dir(platform_wit)?.collect::<Result<Vec<_>, _>>()?;
    packages.sort_by_key(std::fs::DirEntry::file_name);
    for package in packages {
        if !package.file_type()?.is_dir()
            || package.file_name() == OsStr::new("runtime")
            || package
                .file_name()
                .to_string_lossy()
                .starts_with("runtime-")
        {
            continue;
        }
        let source = fs::read_to_string(package.path().join("package.wit"))?;
        let identity = source
            .lines()
            .find_map(|line| {
                line.trim()
                    .strip_prefix("package ")
                    .and_then(|s| s.strip_suffix(';'))
            })
            .expect("platform package identity");
        if !required.remove(identity) {
            continue;
        }
        copy_wit_tree(
            &package.path(),
            &destination.join("deps").join(package.file_name()),
        )?;
    }
    assert!(
        required.is_empty(),
        "missing runtime WIT dependencies: {required:?}"
    );
    Ok(())
}

fn write_activation_bindings(output: &Path, platform: &Path) -> io::Result<()> {
    let wit = output.join("activation-wit");
    stage_runtime_world(platform, &wit, "runtime-phase3-activation")?;
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("activation_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
        path: {path}, world: "latent:platform/capsule@0.5.0",
        imports: {{ default: async }}, exports: {{ default: async }},
    }});"#
        ),
    )?;
    fs::write(
        output.join("activation_guest.rs"),
        format!(
            r#"wit_bindgen::generate!({{
        path: {path}, world: "latent:platform/capsule@0.5.0", generate_all,
        type_section_suffix: "-phase3-activation",
    }});"#
        ),
    )
}

fn stage_echo_world(repository_root: &Path, destination: &Path) -> io::Result<()> {
    recreate(destination)?;
    fs::create_dir_all(destination.join("deps"))?;
    copy_wit_tree(&repository_root.join(ECHO_WIT_RELATIVE), destination)?;
    copy_wit_tree(
        &repository_root.join("wit/platform/context"),
        &destination.join("deps/context"),
    )?;
    copy_wit_tree(
        &repository_root.join("wit/platform/log"),
        &destination.join("deps/log"),
    )?;
    Ok(())
}

fn recreate(path: &Path) -> io::Result<()> {
    if path.exists() {
        fs::remove_dir_all(path)?;
    }
    fs::create_dir_all(path)
}

fn copy_wit_tree(source: &Path, destination: &Path) -> io::Result<()> {
    fs::create_dir_all(destination)?;
    let mut entries = fs::read_dir(source)?.collect::<Result<Vec<_>, _>>()?;
    entries.sort_by_key(std::fs::DirEntry::file_name);
    for entry in entries {
        let source_path = entry.path();
        let destination_path = destination.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            copy_wit_tree(&source_path, &destination_path)?;
        } else if source_path.extension() == Some(OsStr::new("wit")) {
            fs::copy(source_path, destination_path)?;
        }
    }
    Ok(())
}

fn write_host_bindings(output: &Path, runtime_wit: &Path, echo_wit: &Path) -> io::Result<()> {
    let runtime_path = format!("{:?}", runtime_wit.to_string_lossy());
    let runtime = format!(
        r#"wasmtime::component::bindgen!({{
    path: {runtime_path},
    world: "latent:platform/capsule@0.1.0",
    imports: {{
        "latent:context/context@0.1.0.remaining-budget": store | trappable,
        "latent:context/context@0.1.0.activation-id": async | trappable,
        "latent:context/context@0.1.0.root-activation-id": async | trappable,
        "latent:context/context@0.1.0.parent-activation-id": async | trappable,
        "latent:context/context@0.1.0.principal": async | trappable,
        "latent:context/context@0.1.0.trace": async | trappable,
        "latent:context/context@0.1.0.deadline-unix-millis": async | trappable,
        "latent:context/context@0.1.0.metadata": async | trappable,
        "latent:clock/monotonic@0.1.0.now-nanos": async | trappable,
        "latent:clock/wall@0.1.0.now-unix-millis": async | trappable,
        default: async,
    }},
    exports: {{ default: async }},
}});
"#
    );
    fs::write(output.join("runtime_host.rs"), runtime)?;

    let echo_path = format!("{:?}", echo_wit.to_string_lossy());
    let echo = format!(
        r#"wasmtime::component::bindgen!({{
    path: {echo_path},
    world: "examples:echo/service@0.1.0",
    imports: {{ default: async }},
    exports: {{ default: async }},
}});
"#
    );
    fs::write(output.join("echo_host.rs"), echo)
}

fn write_guest_bindings(output: &Path, runtime_wit: &Path) -> io::Result<()> {
    let runtime_path = format!("{:?}", runtime_wit.to_string_lossy());
    let runtime = format!(
        "wit_bindgen::generate!({{\n    path: {runtime_path},\n    world: \"latent:platform/capsule@0.1.0\",\n    generate_all,\n}});\n"
    );
    fs::write(output.join("runtime_guest.rs"), runtime)
}

fn write_phase3_bindings(output: &Path, wit: &Path) -> io::Result<()> {
    let path = format!("{:?}", wit.to_string_lossy());
    let host = format!(
        r#"wasmtime::component::bindgen!({{
    path: {path},
    world: "latent:platform/capsule@0.2.0",
    imports: {{ default: async }},
    exports: {{ default: async }},
    with: {{
        "latent:context/context@0.1.0": crate::host::runtime::latent::context::context,
        "latent:log/log@0.1.0": crate::host::runtime::latent::log::log,
        "latent:clock/monotonic@0.1.0": crate::host::runtime::latent::clock::monotonic,
        "latent:clock/wall@0.1.0": crate::host::runtime::latent::clock::wall,
    }},
}});
"#
    );
    fs::write(output.join("phase3_host.rs"), host)?;
    let guest = format!(
        r#"wit_bindgen::generate!({{
    path: {path},
    world: "latent:platform/capsule@0.2.0",
    generate_all,
}});
"#
    );
    fs::write(output.join("phase3_guest.rs"), guest)
}

fn write_streaming_bindings(output: &Path, wit: &Path) -> io::Result<()> {
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("streaming_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
        path: {path},
        world: "latent:platform/capsule@0.3.0",
        imports: {{ default: async }},
        exports: {{ default: async }},
    }});"#
        ),
    )?;
    fs::write(
        output.join("streaming_guest.rs"),
        format!(
            r#"wit_bindgen::generate!({{
        path: {path},
        world: "latent:platform/capsule@0.3.0",
        generate_all,
    }});"#
        ),
    )
}

fn write_blob_bindings(output: &Path, wit: &Path) -> io::Result<()> {
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("blob_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
        path: {path},
        world: "latent:platform/capsule@0.4.0",
        imports: {{ default: async }},
        exports: {{ default: async }},
    }});"#
        ),
    )?;
    fs::write(
        output.join("blob_guest.rs"),
        format!(
            r#"wit_bindgen::generate!({{
        path: {path},
        world: "latent:platform/capsule@0.4.0",
        generate_all,
    }});"#
        ),
    )
}

fn write_transaction_guest_bindings(output: &Path, wit: &Path) -> io::Result<()> {
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("transaction_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
            path: {path}, world: "latent:platform/capsule@0.5.0",
            imports: {{ default: async | trappable }}, exports: {{ default: async }},
            with: {{
                "latent:context/context@0.1.0": crate::host::runtime::latent::context::context,
                "latent:log/log@0.1.0": crate::host::runtime::latent::log::log,
                "latent:clock/monotonic@0.1.0": crate::host::runtime::latent::clock::monotonic,
                "latent:clock/wall@0.1.0": crate::host::runtime::latent::clock::wall,
                "latent:random/random@0.1.0": crate::host::phase3::latent::random::random,
            }},
        }});"#
        ),
    )?;
    // Two installed profiles use the same package/version with different
    // aggregate worlds. Keep the public host profile unchanged and give this
    // import-only SDK staging world its own metadata identity.
    let guest_wit = output.join("transaction-guest-wit");
    recreate(&guest_wit)?;
    copy_wit_tree(wit, &guest_wit)?;
    let world = fs::read_to_string(guest_wit.join("world.wit"))?;
    if world.matches("world capsule {").count() != 1 {
        return Err(io::Error::other("exact transaction staging world required"));
    }
    fs::write(
        guest_wit.join("world.wit"),
        world.replacen("world capsule {", "world transaction-bindings {", 1),
    )?;
    let guest_path = format!("{:?}", guest_wit.to_string_lossy());
    fs::write(
        output.join("transaction_guest.rs"),
        format!(
            r#"wit_bindgen::generate!({{
        path: {guest_path},
        world: "latent:platform/transaction-bindings@0.5.0",
        generate_all,
        type_section_suffix: "-phase4-transaction",
    }});"#
        ),
    )
}

fn write_http_phase_bindings(output: &Path, platform: &Path) -> io::Result<()> {
    let wit = output.join("http-phase-wit");
    recreate(&wit)?;
    copy_wit_tree(&platform.join("http-v3"), &wit.join("deps/http-v3"))?;
    copy_wit_tree(&platform.join("http-phases"), &wit.join("deps/http-phases"))?;
    fs::write(wit.join("world.wit"), "package latent:http-phase-host@0.1.0; world profile { import latent:http/streaming@0.3.0; import latent:http/phase-timing@0.4.0; }\n")?;
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("http_phase_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
            path: {path}, world: "latent:http-phase-host/profile@0.1.0",
            imports: {{ default: async | trappable }}, exports: {{ default: async }},
            with: {{ "latent:http/streaming@0.3.0": crate::host::streaming::latent::http0_3_0::streaming }},
        }});"#
        ),
    )
}

fn write_network_nonblocking_bindings(output: &Path, platform: &Path) -> io::Result<()> {
    let wit = output.join("network-nonblocking-wit");
    recreate(&wit)?;
    for package in ["network", "network-nonblocking"] {
        copy_wit_tree(&platform.join(package), &wit.join("deps").join(package))?;
    }
    fs::write(
        wit.join("world.wit"),
        "package latent:network-nonblocking-host@0.2.0; world profile { import latent:network/streams@0.1.0; import latent:network-nonblocking/streams@0.2.0; }\n",
    )?;
    let path = format!("{:?}", wit.to_string_lossy());
    fs::write(
        output.join("network_nonblocking_host.rs"),
        format!(
            r#"wasmtime::component::bindgen!({{
            path: {path}, world: "latent:network-nonblocking-host/profile@0.2.0",
            imports: {{ default: async | trappable }}, exports: {{ default: async }},
            with: {{ "latent:network/streams@0.1.0": crate::host::activation::latent::network::streams }},
        }});"#
        ),
    )
}
