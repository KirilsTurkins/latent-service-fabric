# Check Rust capsule authoring

Install the tools in the [Rust authoring guide](../component-development/rust-authoring.md).
Run the following command on the supported Linux build host from the repository
root. Use a fresh output directory outside the checkout.

```sh
python3 tools/qualify_rust_capsules.py --output /tmp/my-fresh-rust-qualification
```

Add `--application-dependencies` for the dependency workflow. Use `--offline`
only after the required tools and dependencies are available locally.
See [Rust dependencies](../component-development/rust-dependencies.md) for
lock review and offline builds.

Check the process exit status and the final `qualification.json` in the output
directory. On failure, identify the first failed stage before repeating the
run. If a publication or deployment timed out, inspect its original operation
before submitting another request. A successful local run covers the selected
inputs and options. Check [installed application behavior](packaged-developer-qualification.md)
separately.
