"""Run the selected provider's real-peer unit controls; enable no TLS profile."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import host_stream_tls_provider as provider
from tools.host_stream_tls_allocation import provider_allocations
from tools import ci_rust_artifacts as artifacts
from tools import ci_suite_discovery as discovery
from tools import ci_suite_inventory as registry
from tools.owned_test_process import ProcessFailure, run_owned
from tools.rust_capsule_project import fresh
from tools.test_run import digest, redact

SUITE = "latent-streams.lib.latent-streams"
TLS_CASES = frozenset("tests::tls::" + name for name in (
    "direct_host_tls_validates_peer_transfers_and_retires_original_charges",
    "wrong_tls_hostname_fails_closed_without_cleartext_fallback",
    "stalled_tls_handshake_uses_original_deadline_and_physical_owner",
    "tls_rotation_preserves_pending_original_owner_until_peer_socket_retires",
))
ACCOUNTING_CASES = frozenset("tests::tls::" + name for name in (
    "current_maximum_valid_chain_roots_and_stapled_extension_retire_actual_owners",
    "retained_trust_configuration_refunds_only_after_the_last_physical_owner",
    "abort::held_tls_write_denies_foreign_reuse_until_retirement",
    "abort::retained_tls_plaintext_stays_charged_to_its_reader_across_foreign_reuse",
))
ABORT_CASES = frozenset("tests::sockets::" + name for name in (
    "abort_both_wakes_read_and_keeps_the_held_write_owner_until_drop",
    "abort_both_is_available_after_the_send_half_was_closed",
    "abort_both_unpolled_reserves_control_and_blocks_new_send_without_dispatch",
    "abort_both_cancels_an_accepted_send_shutdown_owner",
    "dropped_write_before_dispatch_keeps_the_same_connection_usable",
    "dropped_write_after_synthetic_no_progress_keeps_the_same_connection_usable",
    "dropped_write_during_synthetic_audit_wait_keeps_original_owners_and_never_replays",
    "synthetic_audit_failure_reports_the_accepted_prefix_once_and_fences_reuse",
    "dropped_read_after_consumption_fences_reuse_and_retains_pending_owner",
    "failed_read_audit_fences_reuse_after_consuming_bytes",
    "dropped_read_before_consumption_keeps_connection_usable",
    "dropped_read_after_socket_consumption_fences_before_currentness_return",
)) | frozenset("tests::tls::abort::" + name for name in (
    "abort_both_wakes_tls_waiters_and_retains_held_write",
    "abort_both_unpolled_tls_control_releases_slot_without_dispatch",
    "abort_both_after_tls_peer_close_notify_retires_original_owner",
    "abort_both_cancels_tls_ciphertext_flush_under_real_backpressure",
    "unavailable_completion_audit_preserves_accepted_tls_plaintext",
    "dropped_write_with_synthetically_held_tls_ciphertext_retains_original_owners",
))
KERNEL_CASE = 'tests::kernel::current_linux_pressure_and_active_close_distinguish_kernel_tail_from_fd_refund'
KERNEL_RETIREMENT_CASES = frozenset(('tests::kernel::current_linux_kernel_tail_keeps_original_leases_quarantined', 'tests::kernel::current_linux_failed_connect_quarantines_original_dial_and_native_charge', 'tests::kernel::current_linux_cancelled_dns_quarantines_original_scope_and_native_charge', 'tests::kernel::current_unqualified_kernel_profile_refuses_normal_install_without_allocation'))
NATIVE_CLOSE_CASES = frozenset('kernel::native::tests::' + name for name in (
    'close_status_preserves_original_expiry_and_never_accepts_ready_as_retirement',
    'real_file_close_transfer_keeps_exact_frame_and_refuses_short_or_error_reply',
    'fixed_file_close_receipt_stays_paid_until_drop_without_refunding_backing',
))
DENIAL = "tests::tls::unqualified_tls_installation_fails_before_contact_and_leaves_no_owner"
NODE_CASES = frozenset('kernel::native::node_bootstrap::controls::' + name for name in (
    'node_wire_refuses_old_ack_foreign_generation_and_funding_bits',
    'node_postopen_refusal_retains_original_whole_escrow',
    'node_abandoned_waiter_keeps_custody_after_real_worker_returns',
    'node_epoch_retired_during_open_refuses_attach_and_keeps_original_escrow',
    'node_epoch_retired_during_attach_refuses_prepare_and_keeps_original_escrow',
    'node_epoch_retired_during_prepare_refuses_prefix_and_keeps_original_escrow',
    'node_uncertain_attach_after_retirement_keeps_original_error_and_escrow',
))
CONNECTION_LIMIT_CASES = frozenset((
    "tests::connection_limits_preserve_default_encoding_and_refuse_invalid_counts",
    "tests::sockets::configured_connection_caps_cover_unpolled_and_connected_owners",
))
REQUIRED_CASES = (CONNECTION_LIMIT_CASES | TLS_CASES | ACCOUNTING_CASES | ABORT_CASES | KERNEL_RETIREMENT_CASES | NATIVE_CLOSE_CASES |
                  NODE_CASES | {DENIAL, KERNEL_CASE,
                  'tests::tls::protected_root_replacement_digest_and_link_denials_precede_contact',
                  'tests::unimplemented_host_tls_is_never_silently_replaced_with_tcp',
                  'transport::tests::private_wire_fault_keeps_uncertainty_without_ciphertext_as_plaintext_prefix'})


def validate_obligations(available: frozenset[str], ignored: frozenset[str]) -> None:
    if not REQUIRED_CASES <= available - ignored:
        raise ValueError("tls-provider-reference-required-case-missing")


def digest_file(path: Path, maximum: int) -> str:
    return digest(path, maximum).removeprefix("sha256:")


def snapshot(root: Path) -> dict:
    selected = provider.verify(root)
    names = {"Cargo.toml", "Cargo.lock", "rust-toolchain.toml", provider.RECORD,
             "crates/latent-streams/Cargo.toml", "tools/ci/suites.d/outbound-streams.json",
             "tools/qualify_host_stream_tls_provider.py", "tools/host_stream_tls_allocation.py",
             "tools/artifact_identity_evidence/heaptrack.py"}
    names.update(path.relative_to(root).as_posix()
                 for path in (root / "crates/latent-streams/src").rglob("*.rs"))
    if not 10 <= len(names) <= 128:
        raise ValueError("tls-provider-reference-source-count")
    return {"selectedProvider": selected,
            "inputs": {name: digest_file(root / name, 4 * 1024 * 1024) for name in sorted(names)}}


def suite_contract(root: Path) -> dict:
    data = registry.load(root / "tools/ci/suites.json")
    matches = [row for row in data["suites"] if row["id"] == SUITE]
    if len(matches) != 1:
        raise ValueError("tls-provider-reference-suite-owner")
    row = matches[0]
    if row["expectedIgnored"] or row["ignoredLeaves"] or row["timeoutSeconds"] != 900:
        raise ValueError("tls-provider-reference-suite-contract")
    return row


def outcomes(raw: bytes, expected: set[str]) -> list[str]:
    if len(raw) > 4 * 1024 * 1024 or not REQUIRED_CASES <= expected:
        raise ValueError("tls-provider-reference-result-bound")
    passed = re.findall(rb"^test ([a-zA-Z0-9_:]+) \.\.\. ok$", raw, re.M)
    names = [name.decode("ascii") for name in passed]
    totals = re.findall(rb"^test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out;", raw, re.M)
    if (len(names) != len(expected) or set(names) != expected
            or totals != [(str(len(expected)).encode(), b"0", b"0", b"0", b"0")]):
        raise ValueError("tls-provider-reference-missing-or-failed-case")
    return sorted(names)


def worker_stack_residency(raw: bytes, *, peer=False) -> dict:
    if len(raw) > 65536:
        raise ValueError("tls-worker-stack-log-size")
    marker = b"TLS_PEER_STACK" if peer else b"TLS_STACK"
    values = {}
    for line in raw.splitlines():
        if not line.startswith(marker):
            continue
        row = re.fullmatch(marker + rb" tls12=(true|false) phase=(before|established|retired) mapping=(\d{1,10}) rss=(\d{1,10})", line)
        if not row:
            raise ValueError("tls-worker-stack-record")
        version = "TLS 1.2" if row[1] == b"true" else "TLS 1.3"
        phase = row[2].decode("ascii")
        size, resident = int(row[3]), int(row[4])
        selected = values.setdefault(version, {"mappingBytes": size, "residentBytes": {}})
        if not 0 < resident <= size or size % 4096 or resident % 4096 or size != selected["mappingBytes"]:
            raise ValueError("tls-worker-stack-size")
        if phase in selected["residentBytes"]:
            raise ValueError("tls-worker-stack-duplicate")
        selected["residentBytes"][phase] = resident
    if len(values) != 2 or any(list(item["residentBytes"]) != ["before", "established", "retired"]
                              for item in values.values()):
        raise ValueError("tls-worker-stack-phases")
    return values


def established_socket_buffers(raw: bytes) -> dict:
    case = b"tests::tls::current_maximum_valid_chain_roots_and_stapled_extension_retire_actual_owners"
    lines = raw.splitlines()
    if len(raw) > 65536 or lines.count(b"test " + case + b" ... ok") != 1:
        raise ValueError("tls-provider-reference-buffer-case")
    values = {}
    for line in lines:
        if not line.startswith(b"TLS_SOCKET_BUFFERS"):
            continue
        row = re.fullmatch(rb"TLS_SOCKET_BUFFERS tls12=(true|false) send=(\d{1,8}) receive=(\d{1,8}) allowance=(\d{1,8})", line)
        if row is None:
            raise ValueError("tls-provider-reference-buffer-record")
        version = "TLS 1.2" if row[1] == b"true" else "TLS 1.3"
        send, receive, allowance = map(int, row.groups()[1:])
        if version in values or min(send, receive) == 0 or send + receive > allowance or allowance != 96 * 1024:
            raise ValueError("tls-provider-reference-buffer-allowance")
        values[version] = {"sendBytes": send, "receiveBytes": receive, "allowanceBytes": allowance}
    if set(values) != {"TLS 1.2", "TLS 1.3"}:
        raise ValueError("tls-provider-reference-buffer-protocols")
    return values


def compiled_tls(root: Path, inventory: Path, target: Path) -> dict:
    rows = discovery.artifact_records(inventory)
    selected = {}
    for label, manifest in (("boundedProvider", root / provider.PROVIDER / "Cargo.toml"),
                            ("upstreamPeer", None)):
        matches = [row for row in rows
                   if row.get("target", {}).get("kind") == ["lib"]
                   and row["target"].get("name") == "rustls"
                   and (Path(row["manifest_path"]).resolve() == manifest.resolve() if manifest
                        else row["package_id"].startswith("registry+")
                        and row["package_id"].endswith("#rustls@0.23.46"))]
        if len(matches) != 1:
            raise ValueError("tls-provider-reference-compiled-identity")
        row = matches[0]
        libraries = [Path(name) for name in row["filenames"] if name.endswith(".rlib")]
        if len(libraries) != 1 or not libraries[0].resolve().is_relative_to((target / "debug/deps").resolve()):
            raise ValueError("tls-provider-reference-compiled-path")
        selected[label] = {"packageId": row["package_id"], "features": row["features"],
                           "librarySha256": digest_file(libraries[0], 128 * 1024 * 1024)}
    if set(selected["boundedProvider"]["features"]) != {"ring", "std", "tls12"}:
        raise ValueError("tls-provider-reference-feature-profile")
    return selected


def physical_profiles(command, output: Path, executable: Path, buffer_case: str) -> dict:
    profiles = {}
    for label, case in (
        ("maximum", buffer_case),
        ("exchange", "tests::tls::direct_host_tls_validates_peer_transfers_and_retires_original_charges"),
        ("denied", "tests::tls::wrong_tls_hostname_fails_closed_without_cleartext_fallback"),
        ("abort", "tests::tls::abort::abort_both_wakes_tls_waiters_and_retains_held_write"),
        ("reuse", "tests::tls::abort::held_tls_write_denies_foreign_reuse_until_retirement"),
        ("plaintext", "tests::tls::abort::retained_tls_plaintext_stays_charged_to_its_reader_across_foreign_reuse"),
    ):
        prefix = "heap-" + label
        argv = [str(executable), "--exact", case, "--show-output", "--test-threads=1"]
        log = command(["heaptrack", "--output", str(output / prefix), *argv], prefix, 120, 65536)
        if (log.splitlines().count(f"test {case} ... ok".encode()) != 1
                or log.count(b"test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured;") != 1):
            raise ValueError("tls-profile-case-" + label)
        if case == buffer_case:
            established_socket_buffers(log)
        trace = output / (prefix + ".zst")
        trace_hash = digest_file(trace, 16 * 1024 * 1024)
        command(["zstd", "--decompress", "--stdout", str(trace)], prefix + "-records", 60, 16 * 1024 * 1024)
        data = provider_allocations(output / (prefix + "-records.stdout.log"), argv)
        profiles[label] = {"case": case, "traceSha256": trace_hash, **data}
    return profiles


def qualify(root: Path, output: Path, revision: str) -> dict:
    target = root / "target"
    environment = {**os.environ, "CARGO_BUILD_JOBS": "2", "CARGO_INCREMENTAL": "0",
                   "CARGO_TARGET_DIR": str(target)}
    artifacts.require_source(root, revision, environment)
    before = snapshot(root)
    suite = suite_contract(root)
    output = fresh(output)

    def command(args: list[str], name: str, timeout: int, maximum: int):
        try:
            selected = environment
            if name == "established-socket-buffers":
                selected = {**environment, "LSF_TEST_TLS_STACK_RESIDENCY": "1"}
            result = run_owned(args, cwd=root, env=selected, timeout=timeout,
                               maximum=maximum, separate_stderr=True)
        except ProcessFailure as error:
            result = error.result
            if result is not None:
                (output / (name + ".stdout.log")).write_bytes(result.output)
                (output / (name + ".stderr.log")).write_text(redact(result.stderr.decode("utf-8", "replace")))
            raise
        (output / (name + ".stdout.log")).write_bytes(result.output)
        (output / (name + ".stderr.log")).write_text(redact(result.stderr.decode("utf-8", "replace")))
        if result.returncode != 0:
            raise ValueError("tls-provider-reference-command-failed:" + name)
        return result.output

    def clean():
        if command(["git", "status", "--porcelain", "--untracked-files=no"], "source-status", 30, 65536).strip():
            raise ValueError("tls-provider-reference-dirty-source")

    clean()
    compiler = command(["rustc", "--version"], "compiler", 30, 4096).decode().strip()
    if not compiler.startswith("rustc 1.97.1 "):
        raise ValueError("tls-provider-reference-compiler-pin")
    inventory = output / "cargo.stdout.log"
    command(["cargo", "test", "--locked", "--all-features", "-p", "latent-streams", "--lib",
             "--no-run", "--message-format=json"], "cargo", 2400, 16 * 1024 * 1024)
    descriptor = artifacts.Suite(suite["manifest"], suite["target"], suite["source"], "",
                                 REQUIRED_CASES, False)
    executable = artifacts.read_inventory(inventory, root, descriptor, target=target)
    libraries = compiled_tls(root, inventory, target)
    environment = artifacts.cargo_environment(root, executable, environment, target=target)
    listed = command([str(executable.executable), "--list"], "list", 30, 65536)
    ignored = command([str(executable.executable), "--ignored", "--list"], "ignored", 30, 65536)
    available, skipped = discovery.listing(listed), discovery.listing(ignored)
    discovery.validate_cases(suite, available, skipped, {})
    validate_obligations(available, skipped)
    raw = command([str(executable.executable), "--test-threads=1"], "tests", suite["timeoutSeconds"], 4 * 1024 * 1024)
    cases = outcomes(raw, set(available))
    buffer_case = "tests::tls::current_maximum_valid_chain_roots_and_stapled_extension_retire_actual_owners"
    buffer_run = command([str(executable.executable), "--exact", buffer_case, "--show-output", "--test-threads=1"],
                         "established-socket-buffers", suite["timeoutSeconds"], 65536)
    established = established_socket_buffers(buffer_run)
    stacks = worker_stack_residency(buffer_run)
    peers = worker_stack_residency(buffer_run, peer=True)
    profiles = physical_profiles(command, output, executable.executable, buffer_case)
    clean()
    after = snapshot(root)
    if before != after:
        raise ValueError("tls-provider-reference-input-changed")
    receipt = {"schemaVersion": "lsf.host-tls-provider-reference.v1", "sourceRevision": revision,
               "compiler": compiler, "compiledTls": libraries, "sourceBefore": before,
               "sourceAfter": after, "testExecutableSha256": digest_file(executable.executable, 1024 * 1024 * 1024),
               "cases": cases, "ignored": [], "testExitCode": 0, "establishedSocketBuffers": established,
               "allocationProfiles": profiles, "testThreadStackResidency": stacks,
               "peerThreadStackResidency": peers,
               "accountingQualified": False, "productionInstallation": False,
               "nativeStackQualified": False, "kernelAccountingQualified": False,
               "signedComponentQualified": False}
    (output / "receipt.json").write_bytes((json.dumps(receipt, indent=2) + "\n").encode())
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source-commit", default=os.environ.get("GITHUB_SHA"))
    args = parser.parse_args()
    receipt = qualify(provider.ROOT, args.output, args.source_commit)
    print(f"Actual bounded TLS provider: {len(receipt['cases'])} cases passed; accounting remains unqualified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
