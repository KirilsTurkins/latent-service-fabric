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

from tools.dev_workflow.candidate_inputs import WORKSPACE_SCRIPTS
from tools.prepare_dev_packaged_probe import TRUSTED_ROOT_SHA, VERIFIERS

MODULES = (
    "tools/dev_candidate", "tools/lsf_launcher", "tools/lsf_commands", "tools/lsf_wheel", "tools/dev_workflow/toolkit_versions", "tools/lsf_inventory", "tools/lsf_cache", "tools/lsf_host", "tools/lsf_transfer", "tools/lsf_native", "tools/dev_workflow/candidate_inputs", "tools/dev_workflow/candidate_review",
    "tools/lsf_delivery", "tools/dev_workflow/handoff_files", "tools/dev_workflow/delivery_policy",
    "tools/dev_workflow/delivery_operator", "tools/dev_workflow/client", "tools/dev_workflow/effects",
    "tools/dev_workflow/journal", "tools/dev_workflow/operation_observation", "tools/dev_workflow/transaction_binding",
    "tools/dev_workflow/library_wire", "tools/dev_workflow/workspace_selector", "tools/dev_workflow/candidate_release", "tools/dev_workflow/candidate_runs", "tools/build_process",
    "tools/build_process_signals", "tools/build_process_linux", "tools/build_process_windows",
    "tools/dev_workflow/__init__", "tools/dev_workflow/common", "tools/dev_workflow/public_options", "tools/dev_workflow/process",
    "tools/dev_workflow/paths", "tools/dev_workflow/windows", "tools/dev_workflow/state", "tools/dev_workflow/bundle",
    "tools/native_runtime/__init__", "tools/native_runtime/common", "tools/native_runtime/files",
    "tools/native_runtime/verify", "tools/dev_workflow/node_output", "tools/node_startup_observation",
)


def workspace_scripts(document: str) -> dict[str, bytes]:
    """Take the same LF-terminated scripts the site offers for inspection."""
    scripts = {}
    for name, pin in WORKSPACE_SCRIPTS.items():
        language = "powershell" if name.endswith(".ps1") else "bash"
        marker = f"<!-- lsf-download: {name} -->"
        if document.count(marker) != 1:
            raise ValueError(f"unique-workspace-script-required: {name}")
        block = document.split(marker)[1]
        opening = f"\n\n```{language}\n"
        source, end, _ = block.removeprefix(opening).partition("\n```\n")
        data = (source + "\n").encode("utf-8")
        if not block.startswith(opening) or not end or "sha256:" + hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"review-workspace-script-before-packaging: {name}")
        scripts[name] = data
    return scripts


def build(output: Path, commit: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("exact-candidate-source-required")
    roots = (ROOT / "packaging/dev/qualification-trusted-root.jsonl").read_bytes()
    if hashlib.sha256(roots).hexdigest() != TRUSTED_ROOT_SHA:
        raise ValueError("independent-trust-root-changed")
    # Keep imports self-contained under python -I. Do not copy the checkout or a venv.
    files = {name + ".py": (ROOT / (name + ".py")).read_bytes() for name in MODULES}
    from tools.build_lsf_commands import build as command_help
    files["tools/lsf-help.json"] = command_help()
    files.update(workspace_scripts((ROOT / "docs/start/development-workspace.md").read_text(encoding="utf-8")))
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
