# Repository tools

`validate_repository.py` uses the Python standard library plus the pinned
`jsonschema` dependency. It validates JSON/TOML syntax, accessible local-only
source-controlled SVGs, Cargo workspace membership and path dependencies,
Protobuf imports, WIT package declarations, required schemas/docs, nonempty
files, benchmark retention bounds, and forbidden Rust placeholder tokens.
The visual rules for those SVGs
are in [`../docs/svg-style.md`](../docs/svg-style.md).

Use the [validation guide](../VALIDATION.md) to select focused checks. The [developer command reference](../docs/how-to/developer-commands.md) covers the application frontend and the [operator CLI](../docs/reference/operator-cli.md) covers node administration.

`build_angular_package.py` is the maintained [observed Angular build](../docs/component-development/angular-build.md)
recipe. `run_angular_build_tests.py` selects the actual produced-package,
admission and generic-rendering tests from existing Cargo harnesses;
`check_angular_hydration.mjs` verifies their exact output in a browser.
