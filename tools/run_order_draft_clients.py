#!/usr/bin/env python3
"""Read the same signed draft using the six independently built client examples."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("endpoint", "incarnation", "publication", "committed_key", "rejected_key", "command", "attempt", "route")
MAX_CREDENTIAL = 256  # Shared ceiling of the six transports, including C.


def participants():
    target = ROOT / "target"
    rust = Path(os.environ.get("CARGO_TARGET_DIR") or target)
    return {
        "rust": (rust / "debug/examples/order_draft_recovery",),
        "typescript": ("node", ROOT / "sdk/typescript-client/examples/order-draft-recovery.mjs"),
        "go": (target / "go-order-draft",),
        "c": (target / "c-sdk/order-draft-recovery",),
        "java": ("java", "-cp", ROOT / "sdk/java-client/build/latent-java-client.jar",
                 "dev.latent.sdk.examples.OrderDraftRecovery"),
        "dotnet": ("dotnet", ROOT / "sdk/dotnet/Latent.Sdk.OrderDraftRecovery/bin/Debug/net8.0/Latent.Sdk.OrderDraftRecovery.dll"),
    }


def credentials(stream):
    pair = [stream.readline(MAX_CREDENTIAL + 2) for _ in range(2)]
    if not all(len(line) <= MAX_CREDENTIAL + 1 and re.fullmatch(rb"[!-~]+\n", line) for line in pair) or pair[0] == pair[1]:
        raise ValueError("two distinct LF-terminated credentials required on standard input")
    return b"".join(pair)


def run(args, stream):
    endpoint = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})", args.endpoint)
    if not endpoint or int(endpoint[1]) > 65535:
        raise ValueError("use the fixture's http://127.0.0.1:PORT management endpoint")
    selectors = tuple(getattr(args, field) for field in FIELDS)
    if args.committed_key == args.rejected_key or any(not item or len(item) > 512 for item in selectors):
        raise ValueError("use the two distinct original keys and bounded draft selectors")
    if args.verify_restored and args.verify_expired:
        raise ValueError("use one recovery scenario per installation")
    if args.verify_restored:
        selectors += ("--verify-restored",)
    elif args.verify_expired:
        selectors += ("--verify-expired",)
    pair = credentials(stream)
    for language, command in participants().items():
        try:
            result = subprocess.run([*command, *selectors], cwd=ROOT, timeout=60, input=pair,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError(f"{language} client unavailable or timed out") from None
        if result.returncode:
            raise ValueError(f"{language} refused recovery, run that example separately for its diagnostic")
        print(f"PASS {language} Order Draft recovery", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument("--verify-expired", action="store_true",
                          help="Require expired commit and rejection bodies, both original identities and pending effects.")
    scenario.add_argument("--verify-restored", action="store_true",
                          help="After reviewed restore, require conflict on the old minimum and read the new history.")
    for field in FIELDS:
        parser.add_argument(field)
    args = parser.parse_args()
    try:
        run(args, sys.stdin.buffer)
    except ValueError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
