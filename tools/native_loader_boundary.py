"""Review tripwire for the audited native-loader, result and stack exceptions.

Rust's deny/forbid lints enforce unsafe-code policy. This source guard also makes
changes to the reviewed exception and its dependency pin explicit in CI; it is
not a Rust parser or a substitute for reviewing provenance and owner lifetimes.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

CRATE = "crates/latent-wasmtime"
GUEST = "tools/angular-renderer-adapter"
# The existing wasm-only Rust-ABI stdio export needs an unsafe symbol attribute,
# not an unsafe body. Bind its entire reviewed bridge and retain every Clippy
# lint; this does not grant another host loader or handwritten memory operation.
STANDARD_STDIO = "sdk/rust-standard-stdio"
STANDARD_STDIO_SHA256 = "e62d4a4f666199e96d10908125c7a8181657ead199942b2cc5049476a1ba0731"
# Seven same-compiler exports share the connection and its nonblocking mode.
# Scalar and vectored transfers use the same generated typed bindings.
STANDARD_NETWORK = "sdk/rust-standard-network"
STANDARD_NETWORK_SHA256 = "f3b5081d770a22943be097a483f4215c887d70c269de26aaae4bc63b5c6d85c9"
STANDARD_NETWORK_WORLD_SHA256 = "29e6a7c8bc1cf758024d6ffe1146ec979e5f4843d9dd0eac268983028478de89"
# Fixed protected factory ioctl only: reviewed OwnedFd adoption, no generic
# syscall interface. Deny remains mandatory outside its one pinned FFI module.
STREAM_FACTORY = "crates/latent-stream-factory-native"
STREAM_FACTORY_SHA256 = "47233b07b205adfd04cfbd22b47632576cf564d56effd6e21e675defec1b88f7"
GUEST_ALLOW = '#[allow(unsafe_code)] // Only wit-bindgen\'s generated canonical ABI and export.\nmod abi;'
GUEST_ABI = '''#![allow(clippy::same_length_and_capacity, reason = "wit-bindgen consumes allocations transferred by the canonical ABI")]
#[cfg(not(feature = "backend-http"))]
wit_bindgen::generate!({
    path: ["../../wit/platform/context", "../../wit/platform/http-v2", "../../wit/platform/web", "wit"],
    world: "latent:angular-renderer-internal/adapter@0.1.0",
    generate_all,
});
#[cfg(feature = "backend-http")]
wit_bindgen::generate!({
    path: ["../../wit/platform/context", "../../wit/platform/http-v2", "../../wit/platform/web", "wit"],
    world: "latent:angular-renderer-internal/adapter-http@0.1.0",
    generate_all,
});
use super::Adapter;
export!(Adapter);'''
LOADER = f"{CRATE}/src/aot/loader.rs"
# This separate exception implements only the pinned ComponentType/Lower
# delegation for five resource-free results. It never deserializes code, reads
# raw memory, changes canonical storage, or releases an accepted native owner
# before actual result lowering completes. Its whole normalized source is
# reviewed; another unsafe site, result shape, allowance or implementation
# requires a new review. The engine version is checked above both exceptions.
FIXED_RESULT = f"{CRATE}/src/host/runtime/fixed_result.rs"
FIXED_RESULT_SHA256 = "250215cc98e4aa89d079b1d5434de202ee864eedc4ceb5d1d8dbc6b423626f3f"
# The owner and timer tables prepay both backings before allocating the replacement.
# This helper requests a checked, nonzero array layout and transfers that
# exact allocation into an empty Vec. The original table drops the old
# storage before refunding the overlap. Pin only this reviewed source.
OWNER_STORAGE = f"{CRATE}/src/host/runtime/owner_storage.rs"
OWNER_STORAGE_SHA256 = "a5741864c9ed1b1f80b5d694d54023dd9e67ff0b65f6fd8e4d1f9757099066d0"
# The random-byte result forwards only Result<Vec<u8>, RandomError> through the
# same pinned generated ABI. The exact output buffer is zeroized/freed before
# its affine ProviderCall drops. No host pointer, resource or raw access is added.
RANDOM_RESULT = f"{CRATE}/src/host/random/completion.rs"
RANDOM_RESULT_SHA256 = "4490c7099ef74dd0c5cb0ae0c7a280904f71f8f97f2b5c91a752b1c681443802"
# The fixed event array owns its original host reservation through canonical
# lowering. Only the checked event prefix is passed to the pinned slice ABI.
STREAM_EVENTS = f"{CRATE}/src/host/networking/nonblocking/watch/events.rs"
STREAM_EVENTS_SHA256 = "15e95fe879f2ffb260ea34e7acaf6d2bed880ecfefb98ce122386ab9c01dfad7"
# Exact paid-copy wrapper only: both audited unsafe trait implementations
# delegate the unchanged pinned list<u8> ABI while the original copy stays live.
# Whole-file identity and the two item allowances/sites must all remain exact.
STREAM_COPY_RESULT = f"{CRATE}/src/host/io_copy.rs"
STREAM_COPY_RESULT_SHA256 = "032f6811f59841b185ae3805ec5a0a8b3f65cf36a0647b0006fa23c1e138a4e8"
# The actual allocator-failure test must implement Wasmtime's unsafe trait,
# but this exact item always refuses and creates no memory or native pointer.
# Strip only this item at this test path; every other allowance/site is checked.
REFUSING_CREATOR_TEST = f"{CRATE}/src/host/native_linear_memory_tests.rs"
REFUSING_CREATOR_IMPL = '''#[allow(unsafe_code)]
unsafe impl wasmtime::MemoryCreator for RefusingCreator {
    fn new_memory(
        &self,
        _: wasmtime::MemoryType,
        _: usize,
        _: Option<usize>,
        _: Option<usize>,
        _: usize,
    ) -> Result<Box<dyn wasmtime::LinearMemory>, String> {
        Err("native-linear-original-creator-refusal".into())
    }
}'''
# Exact test-only allocator for the Go overlap physical-release observation.
# Authenticate the entire source, including the cfg(test) module, then strip
# only the reviewed item; every other unsafe site remains subject to the scan.
GO_OVERLAP_TEST = f"{CRATE}/src/development_go_timer_overlap.rs"
GO_OVERLAP_TEST_MARKER = '#[cfg(test)]\nmod tests {\n'
# Re-review after PR #2244: only the two stop-first Case variants, their fixed
# activation labels and selector entries were added (six lines). Reversing
# those additions reproduces the prior c80771db... source identity exactly;
# the allocator, complete cfg(test) module and release-before-refund paths
# remain byte-identical. Keep the whole-source and exact-item checks below.
GO_OVERLAP_TEST_SHA256 = "43732af928143a2fbd12cc8dd270c7bc515485b79fd9680427b4c269ed8689a5"
GO_OVERLAP_TEST_ALLOCATOR = '''    #[allow(unsafe_code, reason = "test-only exact allocator-release observation")]
    unsafe impl GlobalAlloc for WatchingAllocator {
        unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
            unsafe { System.alloc(layout) }
        }
        unsafe fn dealloc(&self, pointer: *mut u8, layout: Layout) {
            unsafe { System.dealloc(pointer, layout) };
            let _ = WATCH.try_with(|cell| {
                let mut watch = cell.get();
                if pointer as usize == watch.payload {
                    watch.payload_freed = true;
                }
                if pointer as usize == watch.billing {
                    watch.billing_freed = true;
                }
                cell.set(watch);
            });
        }
    }'''
# This third exception only allocates and unmaps guarded activation stacks through
# Wasmtime's pinned public StackCreator interface. Original activation Native
# and memory admission precede mapping; actual successful munmap precedes refund.
# The ordinary profile keeps canonical thread creation closed; explicit child
# admission retains distinct prepaid original Task tokens. Ordinary async workers
# admit their own original Native/memory owners under a live mapped parent;
# parents retire only after successful munmap, with failed unmapping quarantined.
# The fixed combined diagnostic checks its final-byte proof before selecting
# both paths; no raw mapping, child-admission or physical-retirement operation
# changes. Bind all four sources; child/worker/combined state gets no unsafe
# allowance. Strong-only context custody uses Arc::into_inner on every holder:
# the original metadata reservation outlives its Arc backing, including concurrent
# last drops. Mapping admission and munmap-before-refund are unchanged.
# See docs/testing/rust-combined-http-diagnostic.md.
NATIVE_STACK = f"{CRATE}/src/native_stacks.rs"
NATIVE_STACK_CHILD = f"{CRATE}/src/native_stacks/children.rs"
NATIVE_STACK_WORKER = f"{CRATE}/src/native_stacks/workers.rs"
NATIVE_STACK_COMBINED = f"{CRATE}/src/native_stacks/combined.rs"
NATIVE_STACK_CHILD_SHA256 = "d1814527adf59a2ca9c94f7b5dd9fbcd32b3c02d265863856a62ca3ada73a9a4"
# Logical refusal reports each original bucket after subtracting known physical stacks.
NATIVE_STACK_SHA256 = "676553680180e6bb2eb38da8941c3e79adb962047c8e859893a2df0d3fa02d99"
NATIVE_STACK_WORKER_SHA256 = "dba9018a5401e807dac8b9853e9a327c566054d700b519eff2788b2289a19bb9"
NATIVE_STACK_COMBINED_SHA256 = "51ffcf163668709b590dd9001c95664f7a6d785f92f2418d9e20e96d5b611b69"
# Exact test-only System allocator observer, not a production unsafe allowance.
# Its immutable inner cfg requires test + Linux x86_64 + the explicit feature;
# construction capture is thread-local and every worker is released on unwind.
# See docs/testing/native-stack-context-custody.md.
NATIVE_STACK_CUSTODY_TEST = f"{CRATE}/src/native_stacks/tests/stack_custody_allocation.rs"
NATIVE_STACK_CUSTODY_TEST_SHA256 = "89439b39bede6f17d9a809e3ac07c3e0c12b503103322291d03f2f089611e032"
ALLOW = '''#[allow(
    unsafe_code,
    reason = "the sole native loader accepts only a private proof over authenticated immutable bytes"
)]'''
FUNCTION = '''fn deserialize_authenticated(
    engine: &Engine,
    proof: &AuthenticatedNative<'_>,
) -> Result<Component, PlatformError> {
    unsafe { Component::deserialize(engine, proof.bytes()) }.map_err(|_| load_failed())
}'''


def compact(text: str) -> str:
    # The allowlisted function has no strings or block comments. Requiring this
    # exact shape is deliberately stricter than accepting arbitrary Rust syntax.
    return re.sub(r"\s+", "", re.sub(r"(?m)//[^\n]*", "", text))


def rust_code_for_unsafe_scan(source: str) -> str:
    # This is a lexical tripwire, not a Rust parser or macro expander. Keep code
    # tokens while replacing comments and literal contents with whitespace, so
    # comments cannot split `unsafe` / `allow` from the tokens we inspect.
    masked = list(source)
    size = len(source)

    def hide(start: int, end: int) -> None:
        for index in range(start, end):
            if source[index] not in "\r\n":
                masked[index] = " "

    index = 0
    while index < size:
        start = index
        if source.startswith("//", index):
            end = source.find("\n", index + 2)
            index = size if end < 0 else end
            hide(start, index)
            continue
        if source.startswith("/*", index):
            index += 2
            depth = 1
            while index < size and depth:
                if source.startswith("/*", index):
                    depth += 1
                    index += 2
                elif source.startswith("*/", index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            if depth:
                raise ValueError("unterminated Rust block comment")
            hide(start, index)
            continue
        if source[index] == "r":
            quote = index + 1
            while quote < size and source[quote] == "#":
                quote += 1
            if quote < size and source[quote] == '"':
                closing = '"' + source[index + 1:quote]
                end = source.find(closing, quote + 1)
                if end < 0:
                    raise ValueError("unterminated Rust raw string")
                index = end + len(closing)
                hide(start, index)
                continue
        if source[index] == '"':
            index += 1
            while index < size and source[index] != '"':
                if source[index] == "\\":
                    index += 1
                index += 1
            if index >= size:
                raise ValueError("unterminated Rust string")
            index += 1
            hide(start, index)
            continue
        if source[index] == "'" and index + 1 < size:
            # Distinguish a character literal from a lifetime such as `'a`.
            end = index + 2
            if source[index + 1] == "\\":
                if index + 2 >= size:
                    raise ValueError("unterminated Rust character")
                escape = source[index + 2]
                end = index + 3
                if escape == "x":
                    end += 2
                elif escape == "u" and end < size and source[end] == "{":
                    close = source.find("}", end + 1)
                    if close < 0:
                        raise ValueError("unterminated Rust character")
                    end = close + 1
            if end < size and source[end] == "'":
                index = end + 1
                hide(start, index)
                continue
        index += 1
    return "".join(masked)


def has_unreviewed_rust(code: str) -> bool:
    # The input already has comments and literal contents masked. Square
    # delimiters can themselves occur inside an attribute's token trees;
    # examine the complete outer attribute rather than stopping at its first ].
    unsafe = re.compile(r"(?<!r#)\bunsafe\s*(?:\{|fn\b|impl\b|trait\b|extern\b)")
    attribute_start = re.compile(r"#\s*!?\s*\[")
    unsafe_attribute = re.compile(r"(?<!r#)\bunsafe\s*\(")
    lowered = re.compile(r"\b(?:allow|expect)\s*\([^)]*\bunsafe_code\b", re.S)
    unreviewed = bool(unsafe.search(code))
    offset = 0
    while match := attribute_start.search(code, offset):
        start = match.end()
        offset = start
        depth = 1
        while offset < len(code) and depth:
            if code[offset] == "[":
                depth += 1
            elif code[offset] == "]":
                depth -= 1
            offset += 1
        if depth:
            raise ValueError("unterminated Rust attribute")
        attribute = code[start:offset - 1]
        if unsafe_attribute.search(attribute) or lowered.search(attribute):
            unreviewed = True
    return unreviewed


def validate(root: Path) -> list[str]:
    errors: list[str] = []
    workspace = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]
    if workspace["lints"]["rust"].get("unsafe_code") != "forbid":
        errors.append("workspace unsafe_code must remain forbid")
    engine = workspace["dependencies"]["wasmtime"]
    if engine.get("version") != "=48.0.11" or engine.get("default-features") is not False:
        errors.append("native loader requires review of the pinned Wasmtime engine")
    if "parallel-compilation" in engine.get("features", []):
        errors.append("isolated compiler must not enable parallel-compilation")
    for member in workspace["members"]:
        manifest = tomllib.loads((root / member / "Cargo.toml").read_text(encoding="utf-8"))
        lints = manifest.get("lints", {})
        if member == CRATE:
            if lints != {"rust": {"unsafe_code": "deny"}, "clippy": workspace["lints"]["clippy"]}:
                errors.append("Wasmtime must preserve all workspace lints except its audited deny")
        elif member == "tools/toolchain-smoke":
            # Existing generated wasm export probes do not inherit workspace
            # lints; this change must not introduce a second native exception.
            if lints:
                errors.append("toolchain probe lint policy changed; review separately")
        elif member == GUEST:
            if lints != {"rust": {"unsafe_code": "deny"}, "clippy": workspace["lints"]["clippy"]}:
                errors.append("Angular guest must retain deny and all workspace Clippy lints")
            errors.extend(validate_guest(root))
        elif member in (STANDARD_STDIO, STANDARD_NETWORK):
            errors.extend(validate_standard_bridge(root, workspace["lints"]["clippy"], member))
        elif member == STREAM_FACTORY:
            errors.extend(validate_stream_factory(root, workspace["lints"]["clippy"]))
        elif lints != {"workspace": True}:
            errors.append(f"{member} must inherit workspace unsafe-code prohibition")
    if "#![deny(unsafe_code)]" not in (root / CRATE / "src/lib.rs").read_text(encoding="utf-8"):
        errors.append("Wasmtime crate must deny unsafe code outside the audited boundaries")
    loader = (root / LOADER).read_text(encoding="utf-8")
    if loader.count(ALLOW) != 1:
        errors.append("native loader must have exactly its reviewed unsafe allowance")
    start = loader.find("fn deserialize_authenticated(")
    end = loader.find("\nfn load_failed()", start)
    if start < 0 or end < 0 or compact(loader[start:end]) != compact(FUNCTION):
        errors.append("audited deserialize function changed; review its proof and copied-load safety")
    if start >= 0 and not loader[:start].rstrip().endswith(ALLOW):
        errors.append("unsafe allowance must apply only to the private deserialize function")
    unsafe = re.compile(r"(?<!r#)\bunsafe\s*(?:\{|fn\b|impl\b|trait\b|extern\b)")
    lowered = re.compile(r"#\s*!?\s*\[[^]]*\b(?:allow|expect)\s*\([^]]*\bunsafe_code\b", re.S)
    for path in (root / CRATE).rglob("*.rs"):
        source = path.read_text(encoding="utf-8")
        relative = path.relative_to(root).as_posix()
        if relative == LOADER:
            source = source.replace(ALLOW, "", 1)
            if start >= 0 and end >= 0:
                source = source.replace(loader[start:end], "", 1)
        elif relative == FIXED_RESULT:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != FIXED_RESULT_SHA256:
                errors.append("audited fixed-result lowering changed; review its pinned ABI and original physical owner")
            else:
                source = ""
        elif relative == OWNER_STORAGE:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != OWNER_STORAGE_SHA256:
                errors.append("audited owner-table allocation changed; review exact layout and original-ledger custody")
            else:
                source = ""
        elif relative == RANDOM_RESULT:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != RANDOM_RESULT_SHA256:
                errors.append("audited random-result lowering changed; review pinned ABI, zeroization and physical output ownership")
            else:
                source = ""
        elif relative == STREAM_EVENTS:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != STREAM_EVENTS_SHA256:
                errors.append("audited stream event lowering changed; review the checked event slice and its memory owner")
            else:
                source = ""
        elif relative == STREAM_COPY_RESULT:
            if (hashlib.sha256(source.encode("utf-8")).hexdigest() != STREAM_COPY_RESULT_SHA256
                    or len(unsafe.findall(source)) != 2 or len(lowered.findall(source)) != 2
                    or source.count("unsafe impl ComponentType for ChunkBytes") != 1
                    or source.count("unsafe impl Lower for ChunkBytes") != 1):
                errors.append("audited stream-copy lowering changed; review pinned ABI and physical copy ownership")
            else:
                source = ""
        elif relative == REFUSING_CREATOR_TEST:
            if source.count(REFUSING_CREATOR_IMPL) != 1:
                errors.append("audited refusing memory creator test changed; review its sole always-error trait item")
            else:
                source = source.replace(REFUSING_CREATOR_IMPL, "", 1)
        elif relative == GO_OVERLAP_TEST:
            if (source.count(GO_OVERLAP_TEST_MARKER) != 1
                    or hashlib.sha256(source.encode("utf-8")).hexdigest() != GO_OVERLAP_TEST_SHA256
                    or source.count(GO_OVERLAP_TEST_ALLOCATOR) != 1):
                errors.append("audited Go overlap test allocator changed; review its cfg(test) scope and physical release witness")
            else:
                source = source.replace(GO_OVERLAP_TEST_ALLOCATOR, "", 1)
        elif relative == NATIVE_STACK_CUSTODY_TEST:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != NATIVE_STACK_CUSTODY_TEST_SHA256:
                errors.append("audited native-stack custody test allocator changed; review test-only scope and physical-release observation")
            else:
                source = ""
        elif relative == NATIVE_STACK:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != NATIVE_STACK_SHA256:
                errors.append("audited native-stack allocator changed; review original admission and physical unmapping")
            else:
                source = ""
        elif relative == NATIVE_STACK_CHILD:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != NATIVE_STACK_CHILD_SHA256:
                errors.append("audited native child admission/retirement changed; review original permits and host-only post-StoreDrop release")
            # No unsafe allowance is granted to the child state machine.
        elif relative == NATIVE_STACK_WORKER:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != NATIVE_STACK_WORKER_SHA256:
                errors.append("audited native worker admission/retirement changed; review live parents, original limits and post-munmap release")
            # No unsafe allowance is granted to ordinary worker admission.
        elif relative == NATIVE_STACK_COMBINED:
            if hashlib.sha256(source.encode("utf-8")).hexdigest() != NATIVE_STACK_COMBINED_SHA256:
                errors.append("audited combined stack selection changed; review immutable proof and shared original ledgers")
            # Proof-gated selection is safe Rust, not another unsafe exception.
        try:
            code = rust_code_for_unsafe_scan(source)
            if has_unreviewed_rust(code):
                errors.append(f"unreviewed unsafe code or allowance in {relative}")
        except ValueError:
            errors.append(f"unreadable Rust comments, literals or attributes in {relative}")
    return errors


def validate_stream_factory(root: Path, clippy: dict) -> list[str]:
    errors = []
    crate = root / STREAM_FACTORY
    manifest = tomllib.loads((crate / "Cargo.toml").read_text(encoding="utf-8"))
    package_keys = {"name", "version", "edition", "rust-version", "license", "authors", "description"}
    if set(manifest) - {"package", "lints", "target", "dev-dependencies"} or set(manifest.get("package", {})) - package_keys:
        errors.append("fixed stream factory must not add targets, build scripts, links or unreviewed Cargo fields")
    if manifest.get("lints") != {"rust": {"unsafe_code": "deny"}, "clippy": clippy}:
        errors.append("stream factory must retain deny and all workspace Clippy lints")
    target = {'cfg(all(target_os = "linux", target_arch = "x86_64"))':
        {"dependencies": {"rustix": {"version": "=1.1.6", "features": ["fs"]}}}}
    if manifest.get("package", {}).get("name") != "latent-stream-factory-native" or manifest.get("target") != target:
        errors.append("fixed stream factory identity or pinned rustix target changed; review its FD ownership ABI")
    sources = sorted(path.relative_to(crate).as_posix() for path in crate.rglob("*.rs"))
    source = (crate / "src/lib.rs").read_text(encoding="utf-8")
    if sources != ["src/lib.rs"] or hashlib.sha256(source.encode("utf-8")).hexdigest() != STREAM_FACTORY_SHA256:
        errors.append("audited fixed stream factory source changed; review its sole protected ioctl and OwnedFd lifetime")
    return errors


def validate_standard_stdio(root: Path, clippy: dict) -> list[str]:
    return validate_standard_bridge(root, clippy, STANDARD_STDIO)


def validate_standard_bridge(root: Path, clippy: dict, member: str) -> list[str]:
    digests = {STANDARD_STDIO: STANDARD_STDIO_SHA256, STANDARD_NETWORK: STANDARD_NETWORK_SHA256}
    errors = []
    crate = root / member
    manifest = tomllib.loads((crate / "Cargo.toml").read_text(encoding="utf-8"))
    if manifest.get("lints") != {"rust": {"unsafe_code": "deny"}, "clippy": clippy}:
        errors.append(f"{member} must retain deny and all workspace Clippy lints")
    sources = sorted(path.relative_to(crate).as_posix() for path in (crate / "src").rglob("*.rs"))
    source = (crate / "src/lib.rs").read_text(encoding="utf-8")
    if sources != ["src/lib.rs"] or hashlib.sha256(source.encode("utf-8")).hexdigest() != digests[member]:
        errors.append(f"{member} changed its audited Rust-ABI bridge or source inventory")
    if member == STANDARD_NETWORK:
        world = crate / "wit/world.wit"
        if (not world.is_file() or
                hashlib.sha256(world.read_text(encoding="utf-8").encode()).hexdigest() != STANDARD_NETWORK_WORLD_SHA256):
            errors.append(f"{member} changed its audited nonblocking WIT world")
    return errors


def validate_guest(root: Path) -> list[str]:
    """One selected canonical export from two closed wasm profiles, no native loader."""
    errors = []
    crate = root / GUEST
    library = (crate / "src/lib.rs").read_text(encoding="utf-8")
    abi = (crate / "src/abi.rs").read_text(encoding="utf-8")
    if '#![cfg(target_arch = "wasm32")]' not in library or library.count(GUEST_ALLOW) != 1:
        errors.append("Angular unsafe allowance must apply only to the generated wasm guest ABI")
    if compact(abi) != compact(GUEST_ABI):
        errors.append("Angular ABI module must contain only the reviewed generator and export")
    for path in (crate / "src").rglob("*.rs"):
        source = path.read_text(encoding="utf-8")
        if path.name == "lib.rs":
            source = source.replace(GUEST_ALLOW, "", 1)
        try:
            code = rust_code_for_unsafe_scan(source)
            if has_unreviewed_rust(code):
                errors.append(f"unreviewed handwritten unsafe code in {path.relative_to(root).as_posix()}")
        except ValueError:
            errors.append(f"unreadable Rust comments, literals or attributes in {path.relative_to(root).as_posix()}")
    return errors
