"""Closed inputs for the development signer and the installed Java HTTP campaigns."""

from pathlib import Path

from tools.rust_capsule_project import read_file
from .current_inputs import NAMES
from .inputs import decode, digest, require

PINS = "tools/fixtures/java-transaction/installed-http.json"
SOURCE = "72078151e2129962ddb26725d93668a928c1fbb8"
PROFILE = "qualified-http-v1:06ebbd52091425f1bf868cf2b375b96d67d51ef5f154fba1401f0635cd52155b"
SETS = {
    "schema": frozenset(NAMES) - {"forbidden-http"},
    "values": frozenset({"put-once-values"}),
    "child": frozenset({"forbidden-child"}),
    "early": frozenset({"forbidden-http-before-stage"}),
    "poststage": frozenset({"put-once-poststage-http-denial"}),
}


def materials():
    packet = decode(read_file(Path(__file__).resolve().parents[2] / PINS, 32768), 32768)["captures"]
    require(packet["sourceCommit"] == SOURCE and packet["nativeIdempotencyProfile"] == PROFILE
            and set(packet["variants"]) == set(NAMES).union(*SETS.values()),
            "installed-java-compiler-and-recipient-pins")
    return {name: variant["materials"] for name, variant in packet["variants"].items()}


def check_selections(selected):
    """Include the denied case even though the signer accepts only positive schema inputs."""
    if not any(row.source_commit == SOURCE for row in selected):
        return
    pins = materials()
    require(len(selected) == len(NAMES) and {row.variant for row in selected} == set(NAMES)
            and all(row.source_commit == SOURCE
                    and row.report_digest == pins[row.variant]["report"]["sha256"]
                    and row.component_digest == pins[row.variant]["component"]["sha256"]
                    and row.compiler_inputs_digest == pins[row.variant]["compilerInputs"]["sha256"]
                    for row in selected), "installed-java-exact-six-captures")


def signing_mode(group, items):
    """Route only the complete selected set. The native signer verifies the actual files again."""
    names = SETS[group]
    pins = materials()
    require(len(items) == len(names) and {item.name for item in items} == names
            and all(item.compiler_source == SOURCE
                    and item.component_digest == pins[item.name]["component"]["sha256"]
                    and digest(read_file(item.directory / "report.json", 262144))
                    == pins[item.name]["report"]["sha256"] for item in items),
            "installed-java-exact-signing-set")
    if group == "child":
        return "fixture-check-installed-java-child"
    return "fixture-sign-installed-java-" + group
