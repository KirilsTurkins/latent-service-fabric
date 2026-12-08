# Rollup compiler input

The TypeScript compiler uses Rollup's ES module tree shaking when its first bundling pass retains an optional Node import from an installed dependency. The optimizer runs on the compiler host. The guest receives the resulting application code and its composed source map.

The archive is the original [@rollup/wasm-node 4.70.0 npm distribution](https://registry.npmjs.org/@rollup/wasm-node/-/wasm-node-4.70.0.tgz). The SDK verifies the published SHA-512 integrity and stages the eight files required by the in-memory compiler. The release includes the cross-platform WebAssembly parser and the package's original [licenses](LICENSE.md).
