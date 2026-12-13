# WASI SDK 29 target C notices

The Linux Rust developer toolkit includes a subset of the
[WASI SDK 29 release](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-29).
The SDK source at [338aec5](https://github.com/WebAssembly/wasi-sdk/tree/338aec5def0debda9de7e47838c9883e4e0d923f)
pins the following submodules. The license files here retain upstream text.

- `wasi-sdk-LICENSE` is the release's LICENSE and is the same text as wasi-libc's LICENSE-APACHE-LLVM.
- `llvm-LICENSE.TXT` and `llvm-clang-LICENSE.TXT` come from the llvm and clang directories of
  [llvm-project at 222fc11](https://github.com/llvm/llvm-project/tree/222fc11f2b8f25f6a0f4976272ef1bb7bf49521d).
- Files prefixed with `wasi-libc-` come from
  [wasi-libc at ac020b8](https://github.com/WebAssembly/wasi-libc/tree/ac020b86fd44bafe60aa4fa12f407d16e3731329).
  Directory separators in the musl, cloudlibc and musl-fts notice paths are replaced with hyphens.

See `sdk/rust-socket-target-c/managed-inputs.json` in the installed payload for
the exact redistributed files, sizes and checksums.
