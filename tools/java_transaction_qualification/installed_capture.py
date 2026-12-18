"""Prepare portable Java inputs from the five selected compiler runs.

This copies only bounded inputs into a fresh private directory. The checked-in
selection is read-only. Running this tool confers no signing or runtime trust.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.rust_capsule_project import checked_path, fresh, read_file, snapshot
from . import acceptance_inputs, current_inputs, early_http_inputs, installed_inputs, poststage_http_inputs
from .inputs import digest, require

# The schema signer requires this order. The sixth component is a negative control.
SCHEMA = ("aggregate", "put-once-legacy-v1", "put-once-compatible-v2", "put-once-writer-v2",
          "put-once-diagnostics", "forbidden-http")
SINGLES = {
    "values": ("put-once-values", acceptance_inputs.load),
    "child": ("forbidden-child", acceptance_inputs.load),
    "early-http": ("forbidden-http-before-stage", early_http_inputs.load),
    "poststage": ("put-once-poststage-http-denial", poststage_http_inputs.load),
}
MATERIAL = {"component": "component.wasm", "report": "report.json", "sourceInputs": "source-inputs.json",
            "compilerInputs": "compiler-inputs.json", "recipeInputs": "recipe-inputs.json",
            "sourceArchive": "source.tar.gz"}


def write(path: Path, raw: bytes):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with path.open("xb") as output:
        output.write(raw)


def capture(source: Path, destination: Path, name: str, pins: dict, loader) -> dict:
    checked_path(source)
    for key, filename in MATERIAL.items():
        path = source / "compiled" / filename if key == "component" else source / filename
        raw = read_file(checked_path(path), 32 * 1024 * 1024)
        require(len(raw) == pins[key]["bytes"] and digest(raw) == pins[key]["sha256"],
                "installed-java-material-mismatch-" + name + "-" + key)
        write(destination / filename, raw)
    for relative, raw in snapshot(source / "project").items():
        write(destination / "project" / relative, raw)
    selection = current_inputs.CurrentSelection(
        installed_inputs.SOURCE, name, pins["report"]["sha256"], pins["component"]["sha256"],
        pins["compilerInputs"]["sha256"])
    item = loader(destination, selection)
    require(item.name == name and item.component_digest == selection.component_digest
            and item.compiler_source == selection.source_commit, "installed-java-selection-mismatch")
    return dict(sourceCommit=selection.source_commit, variant=name, reportDigest=selection.report_digest,
                componentDigest=selection.component_digest, compilerInputsDigest=selection.compiler_inputs_digest)


def prepare(*, schema: Path, diagnostic: Path, acceptance: Path, early_http: Path, poststage: Path,
            output: Path) -> dict:
    roots = {name: checked_path(schema) for name in SCHEMA}
    roots.update({"put-once-diagnostics": checked_path(diagnostic), "put-once-values": checked_path(acceptance),
                  "forbidden-child": checked_path(acceptance), "forbidden-http-before-stage": checked_path(early_http),
                  "put-once-poststage-http-denial": checked_path(poststage)})
    pins = installed_inputs.materials()
    require(roots.keys() == pins.keys(), "installed-java-capture-inventory")
    for folder in roots.values():
        require(folder.is_dir() and not checked_path(output).is_relative_to(folder),
                "separate-installed-java-output-required")
    directory = fresh(output)
    portable = directory / "portable"
    selections = {}
    for name in SCHEMA:
        selections[name] = capture(roots[name] / name, portable / name, name, pins[name], current_inputs.load_current)
    documents = {"selections": {"schemaVersion": "latent.java.current-campaign-selections.v1",
                               "selections": list(selections.values())}}
    for group, (name, loader) in SINGLES.items():
        documents[group] = {"schemaVersion": f"latent.java.{group}-selection.v1",
                            "selection": capture(roots[name] / name, portable / name, name, pins[name], loader)}
    # Publish selection documents only after all ten input validators succeed.
    result = {}
    for name, document in documents.items():
        raw = (json.dumps(document, indent=2) + "\n").encode()
        write(directory / (name + ".json"), raw)
        result[name] = digest(raw)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("schema", "diagnostic", "acceptance", "early-http", "poststage", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    print(json.dumps(prepare(**vars(parser.parse_args())), sort_keys=True))


if __name__ == "__main__":
    main()
