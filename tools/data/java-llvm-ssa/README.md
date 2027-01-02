# LLVM SjLj backport for the Java compiler

The [patch manifest](patch.json) binds four LLVM 21.1.4 source files before
and after the backport. The utility changes come from upstream commits
`0e025418`, `f140491d`, `23f6a8ae` and `ca9f43fe`. The LSF change selects
`RewriteAndOptimizeAllUses(DT)` while rebuilding WebAssembly SjLj handlers.
Keep the upstream source headers and [LLVM license](LICENSE.txt) with any
redistribution.

The [private scalar patch](../java-llvm-private-stores/supplement.json)
builds on this change. The normal Java toolchain uses the
[reviewed compiler profile](../java-compiler-profile.json). Its installer
checks the managed compiler, its provenance and the original SDK files.
A compiler built directly from these sources has no authority to replace
the selected toolchain.

## Check the compiler sources

From the repository root, run the focused producer tests with
`python3 -B -m unittest tools.tests.test_java_llvm_ssa_producer tools.tests.test_java_llvm_private_store_producer`.
These tests check source identities, build controls and archive admission.

The [LLVM builder](../../java_guest/llvm_ssa_producer.py) verifies both
archives before extraction and checks the full source tree before and
after compilation. The [test manifest](tests.json) fixes the thirteen SjLj
regression files at `222fc11f2b8f25f6a0f4976272ef1bb7bf49521d`. The build
also runs all nine `SSAUpdaterBulk` cases and the PHI regression through
SjLj, WinEH, the verifier and instruction selection.

The builder needs four effective CPUs, 12 GiB of memory with 10 GiB
available and 18 GiB of free disk space. The 90-minute deadline includes
setup and the build, which gets up to 75 minutes. Ninja runs at most four
jobs at once, including at most one linker. The builder checks the
installed Clang, LLVM and clang-cpp libraries and retains the original
WASI SDK 29 runtime, sysroot and linker. Component execution requires
the separate [Java guest checks](../../../docs/component-development/guest-sdk.md).
