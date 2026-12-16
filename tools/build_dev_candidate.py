"""Build the signed, source-bound setup tool. No compilers or service code are bundled."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from tools.prepare_dev_packaged_probe import TRUSTED_ROOT_SHA, VERIFIERS

MODULES = (
    "tools/dev_candidate", "tools/dev_workflow/candidate_inputs", "tools/build_process",
    "tools/build_process_signals", "tools/build_process_linux", "tools/build_process_windows",
    "tools/dev_workflow/__init__", "tools/dev_workflow/common", "tools/dev_workflow/process",
    "tools/dev_workflow/paths", "tools/dev_workflow/windows", "tools/dev_workflow/bundle",
    "tools/native_runtime/__init__", "tools/native_runtime/common", "tools/native_runtime/files",
    "tools/native_runtime/verify",
)


def build(output: Path, commit: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("exact-candidate-source-required")
    roots = (ROOT / "packaging/dev/qualification-trusted-root.jsonl").read_bytes()
    if hashlib.sha256(roots).hexdigest() != TRUSTED_ROOT_SHA:
        raise ValueError("independent-trust-root-changed")
    # Keep imports self-contained under python -I. Do not copy the checkout or a venv.
    files = {name + ".py": (ROOT / (name + ".py")).read_bytes() for name in MODULES}
    files.update({"tools/__init__.py": b"", "trusted_root.jsonl": roots,
                  "LICENSE": (ROOT / "LICENSE").read_bytes(), "NOTICE": (ROOT / "NOTICE").read_bytes(),
                  "__main__.py": ("from tools.dev_candidate import main\n"
                                  f"raise SystemExit(main({commit!r}, {VERIFIERS['linux']!r}))\n").encode()})
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x") as archive:
        for path, data in sorted(files.items()):
            entry = zipfile.ZipInfo(path, (2026, 9, 23, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.output, args.commit)
