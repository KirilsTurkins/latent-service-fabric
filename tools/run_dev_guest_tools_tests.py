#!/usr/bin/env python3
"""Compile maintained applications outside checkout using only staged tools."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.dev_workflow import build, build_cache, paths, project, snapshot, state, tool_inventory
from tools.dev_workflow.common import DevError, GUEST_HOST_ABIS, HOST_ABI, TRANSACTION_HOST_ABI, decode, digest, encode, guest_host_abi, require


def draft_profile(language):
    """Compile and sign inert selectors. This does not provision either provider."""
    from tools.dev_workflow.transaction_profile import DRAFT_PROFILE
    policies = {"state": "draft-state", "staging": "draft-stage"}
    if language in {"java", "dotnet", "go"}:
        policies["clockMonotonic"] = "clock-nanos"
    if language in {"java", "go"}:
        policies["clockWall"] = "clock-wall"
    if language == "go":
        policies["random"] = "runtime-random"
    return {"schemaVersion": DRAFT_PROFILE, "draftId": "alice", "policies": policies,
            "eventProfile": "js-window-v1:" + "3" * 64, "httpProfile": "qualified-http-v1:" + "4" * 64}


def build_sample(operation):
    """One Linux controller interval, separating waited-for child CPU from wall time."""
    import resource

    def usage():
        counters = resource.getrusage(resource.RUSAGE_CHILDREN)
        return {"childUserMicros": round(counters.ru_utime * 1_000_000),
                "childSystemMicros": round(counters.ru_stime * 1_000_000),
                "minorFaults": counters.ru_minflt, "majorFaults": counters.ru_majflt}

    before = usage()
    start = time.monotonic_ns()
    controller = time.process_time_ns()
    result = operation()
    elapsed = {"wallNs": time.monotonic_ns() - start, "controllerCpuNs": time.process_time_ns() - controller}
    elapsed.update({key: value - before[key] for key, value in usage().items()})
    require(elapsed["wallNs"] > 0 and min(elapsed.values()) >= 0, "build-counter-regression")
    return result, elapsed


def exercise(payload: Path, packager: Path, output: Path, language: str, *, source_node: Path | None = None,
             host_abi: str = HOST_ABI) -> dict:
    require(language in project.LANGUAGES, "unsupported-application-build-test-language")
    require(sys.platform == "linux" and os.geteuid() != 0 and not output.exists(), "unprivileged-linux-and-new-test-output-required")
    host_abi = guest_host_abi(host_abi)
    phase4 = host_abi == TRANSACTION_HOST_ABI
    require(not phase4 or source_node is None, "phase4-node-scenarios-require-separately-configured-transaction-node")
    raw_inventory = paths.read(payload, "guest-tools.json", tool_inventory.MAX_DOCUMENT)
    tool_inventory.validate(decode(raw_inventory, tool_inventory.MAX_DOCUMENT), language, project.LANGUAGES[language],
                            "linux-x86_64", host_abi=host_abi)
    index = decode(paths.read(payload, "templates.json"))
    expected_templates = {"transactional-aggregate", "order-draft"} if phase4 else {"greeting", "word-count", "shipping"}
    if language == "dotnet" and not phase4:
        expected_templates.add("task-delay")
    require(set(index["templates"]) == expected_templates, "maintained-templates-for-selected-abi-required")
    output.mkdir(mode=0o700, parents=True)
    temporary = Path(tempfile.mkdtemp(prefix="lsf-" + language + "-dev-tests-"))
    require(not temporary.is_relative_to(Path(__file__).resolve().parents[1]), "application-test-must-be-outside-checkout")
    require(not temporary.is_relative_to(payload), "application-test-must-be-outside-tool-prefix")
    receipt = {"schemaVersion": "latent.dev." + language + "-tools-test.v1", "language": language, "hostAbi": host_abi,
               "passed": False, "cleanup": "unconfirmed",
               "publisherAuthenticated": False, "wslQualified": False, "templates": {},
               "host": {"os": sys.platform, "architecture": platform.machine(), "kernel": platform.release(),
                        "effectiveUser": os.geteuid(), "libc": list(platform.libc_ver())}}
    start = time.monotonic()
    try:
        cli = temporary / "latent"
        shutil.copyfile(packager, cli)
        cli.chmod(0o700)
        receipt["packager"] = paths.digest_file(temporary, "latent", 256 * 1024 * 1024)[0]
        if source_node is not None:
            require(paths.digest_file(source_node, "bin/latent", 256 * 1024 * 1024)[0] == receipt["packager"],
                    "source-node-requires-the-same-observed-packager")
        for name, entry in index["templates"].items():
            case = temporary / (name + " spaces-\u00fc")
            case.mkdir(mode=0o700)
            # The frontend captures an arbitrary author path into a separately
            # named Linux workspace. Match that boundary: Unicode/spaces belong
            # to the author path, while compiler staging uses the owned ID path.
            author, root = case / "author", temporary / ("test-" + name)
            root.mkdir(mode=0o700)
            (root / "snapshots").mkdir(mode=0o700)
            template = payload / entry["path"]
            manifest = decode(paths.read(template, "template.json"))
            selection = draft_profile(language) if name == "order-draft" else None
            project.scaffold(template, author, manifest, entry["identity"], transaction_profile=selection)
            descriptor = project.load(author)[0]
            require(descriptor["language"] == language and descriptor["hostAbi"] == host_abi,
                    "maintained-template-language-and-abi-required")
            if not phase4 and language in {"rust", "go"}:
                from tools.dev_authoring_checks import host_units
                host_units(payload, author, descriptor, name)
            elif not phase4:
                from tools.dev_editor_checks import check_editor
                check_editor(payload, author, descriptor, name)
            trusted = project.trust_identity(descriptor)
            def compile_current():
                record, content = snapshot.observe(author, descriptor["inputRoots"], tuple(descriptor["exclude"]))
                source = root / "snapshots" / record["identity"][7:]
                if not source.exists():
                    snapshot.materialize(source, record, content)
                state.atomic(root, "project.json", {"descriptor": descriptor, "trust": trusted,
                    "source": str(source), "snapshot": record["identity"]})
                return build.execute(root, source, descriptor, payload, trusted=trusted, cli=cli)
            compiled, initial_cost = build_sample(compile_current)
            cached, cached_cost = build_sample(compile_current)
            require(cached == compiled, "unchanged-build-must-reuse-verified-attempt")
            source = root / "builds" / compiled["attempt"] / "source"
            if selection is not None:
                from tools.dev_workflow.transaction_profile import deployment_grants
                grants = deployment_grants(descriptor, source)
                require({row["policy"] for row in grants} == set(selection["policies"].values()),
                        "order-draft-test-policies-required")
            complete = decode(paths.read(source, "output/BUILD-COMPLETE.json"))
            compiler = decode(paths.read(source, "output/compiler-BUILD-COMPLETE.json"))
            require(compiler["packageAssembled"] is False
                    and not any(item["stage"] == "package" for item in compiler["commands"]),
                    "language-recipe-must-leave-package-assembly-to-controller")
            packaging = decode(paths.read(source, "output/controller-packaging.json"))
            require(complete["packageAssembled"] is True and packaging["authority"] == "observed-local-build"
                    and packaging["compilerObservation"] == compiler["observationDigest"]
                    == digest(paths.read(source, "output/compiler-build-observation.json"))
                    and packaging["observation"] == complete["observationDigest"]
                    == digest(paths.read(source, "output/build-observation.json"))
                    and packaging["packager"] == receipt["packager"]
                    and packaging["packageDigest"] == compiled["package"]["packageDigest"],
                    "controller-packaging-must-retain-actual-compiler-and-packager-observations")
            require(complete["componentDigest"] == compiler["componentDigest"] == compiled["artifacts"]["component"],
                    "observed-compiler-component-identity")
            # Retain exact common scenarios and compiled bytes for Windows/Linux
            # differential execution. This build probe itself does not invoke them.
            retained = output / name
            retained.mkdir(mode=0o700)
            (retained / "latent.project.json").write_bytes(encode(descriptor))
            shutil.copytree(author / "tests", retained / "tests")
            shutil.copytree(source / "output", retained / "output")
            receipt["templates"][name] = {"build": compiled, "cacheHit": True, "outsideCheckout": True,
                                          "authorPathIncludesSpacesAndUnicode": True}
            if phase4:
                from tools.dev_workflow import node_test_signing, portable
                signed, signing_cost = build_sample(lambda: node_test_signing.prepare(root, descriptor, payload))
                receipt["templates"][name]["buildHost"] = {
                    "platform": "linux-x86_64", "sourceToPackage": initial_cost,
                    "unchangedVerification": cached_cost, "signing": signing_cost,
                }
                require(signed["component"] == compiled["artifacts"]["component"],
                        "transaction-signer-selected-another-build")
                # The ephemeral trust files stay in the disposable workspace.
                # Exercise the actual portable entry point before any host starts.
                try:
                    portable.execute(cli, author, source, descriptor, [], host_identity={})
                except DevError as error:
                    require(error.code == "portable-transaction-profile-not-qualified" and not error.uncertain,
                            "portable-transaction-refusal-required")
                else:
                    raise DevError("portable-accepted-transaction-profile")
                receipt["templates"][name].update(
                    signedComponent=signed["component"], signedPackage=signed["packageDigest"],
                    signedCompanion=digest(paths.read(source, descriptor["artifacts"]["transactionBinding"])),
                    testSigner=signed["signer"], portable="unsupported", nodeQualified=False)
            if source_node is not None:
                from tools.dev_node_application_probe import run as run_node
                options = {}
                if name == "task-delay":
                    from tools.dev_authoring_checks import check_task_delay, task_delay_fixtures
                    options["fixtures"] = task_delay_fixtures(root, source, payload, descriptor)
                node = run_node(root, source_node, payload, descriptor, output / name / "node", **options)
                if name == "task-delay":
                    check_task_delay(node)
                receipt["templates"][name]["node"] = node
            if language == "go" and name == "greeting":
                contract = author / "app/wit/world.wit"
                original_wit = contract.read_bytes()
                contract.write_bytes(original_wit.replace(b"greet: func", b"salute: func"))
                try:
                    compile_current()
                except DevError as error:
                    require(any(item["path"] == "app/src/main.go" and "Salute" in item["message"]
                                for item in error.diagnostics), "renamed-go-export-must-point-to-adapter")
                else:
                    raise DevError("missing-go-export-was-accepted")
                finally:
                    contract.write_bytes(original_wit)
            if name == "greeting":
                source_name = "app/src/" + {"rust": "lib.rs", "c": "main.c", "java": "dev/latent/app/Capsule.java",
                    "dotnet": "Main.cs", "go": "greeting/greeting.go", "typescript": "main.ts"}[language]
                original = (author / source_name).read_bytes()
                (author / source_name).write_bytes(original + b"\nthis is not valid source;\n")
                try:
                    compile_current()
                except DevError as error:
                    require(not error.uncertain and error.code == "guest-build-failed-last-deployment-retained",
                            "compiler-failure-must-be-known-and-reaped")
                    require(any(item["path"] == source_name for item in error.diagnostics), "source-diagnostic-required")
                else:
                    raise DevError("invalid-source-was-accepted")
                require(state.load(root, "last-build.json")["receipt"] == compiled, "failed-compile-replaced-last-accepted-build")
                require(b"Hello, " in original, "maintained-greeting-change-needs-review")
                # The C template uses fixed buffer offsets; preserve that length.
                (author / source_name).write_bytes(original.replace(b"Hello, ", b"Howdy, "))
                changed = compile_current()
                require(changed["artifacts"]["component"] != compiled["artifacts"]["component"]
                        and changed["attempt"] != compiled["attempt"], "changed-source-must-build-a-new-component")
                receipt["templates"][name].update(compileFailureRetainedPrevious=True,
                    failureDiagnosticsMapped=True, changedComponent=changed["artifacts"]["component"])
        if language == "typescript" and source_node is not None:
            from tools.static_api_build import exercise as static_api
            receipt["staticApi"] = static_api(payload, cli, source_node, output / "static-api")
            require(receipt["staticApi"]["passed"], "static-api-build-or-cleanup-failed")
        receipt.update(passed=True, cleanup="reaped")
    finally:
        attempts = list(temporary.glob("test-*/builds/*"))
        known = False
        try:
            known = all(build_cache.owner(path)["state"] in {"created", "failed", "complete"} for path in attempts)
            for path in temporary.glob("test-*/source-node-probe.json"):
                known &= decode(paths.read(path.parent, path.name))["cleanup"] == "owned-node-and-client-processes-reaped"
            if not receipt["passed"]:
                for attempt in attempts:
                    retained = output / "failed-attempts" / attempt.name
                    retained.mkdir(mode=0o700, parents=True)
                    for name in ("output/BUILD-FAILED.json", "build-cache/compiler-stdout.log", "build-cache/compiler-stderr.log"):
                        if (attempt / "source" / name).is_file():
                            (retained / Path(name).name).write_bytes(paths.read(attempt / "source", name, 4 * 1024 * 1024))
                    used = 0
                    for directory in ("logs", "compiler-logs"):
                        for log in sorted((attempt / "source/output" / directory).glob("*")):
                            if log.is_file() and log.suffix in {".log", ".txt", ".json"}:
                                raw = paths.read(log.parent, log.name, 4 * 1024 * 1024)
                                used += len(raw)
                                require(used <= 20 * 1024 * 1024, "failed-compiler-evidence-limit")
                                (retained / (directory + "-" + log.name)).write_bytes(raw)
        except (DevError, OSError):
            known = False
        if known:
            try:
                shutil.rmtree(temporary)
                receipt["cleanup"] = "reaped"
            except OSError:
                receipt.update(passed=False, cleanup="filesystem-cleanup-incomplete", retainedAttemptRoot=str(temporary))
        else:
            receipt.update(passed=False, cleanup="unconfirmed", retainedAttemptRoot=str(temporary))
        receipt["seconds"] = round(time.monotonic() - start, 3)
        (output / "receipt.json").write_bytes(encode(receipt))
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--packager", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--language", choices=sorted(project.LANGUAGES), required=True)
    parser.add_argument("--host-abi", choices=sorted(GUEST_HOST_ABIS), default=HOST_ABI)
    parser.add_argument("--source-node", type=Path, help="Explicit contributor node binaries/helper; never installed-artifact qualification")
    args = parser.parse_args()
    receipt = exercise(args.payload.resolve(strict=True), args.packager.resolve(strict=True), args.output.absolute(), args.language,
                       source_node=args.source_node.resolve(strict=True) if args.source_node else None, host_abi=args.host_abi)
    print(json.dumps({"passed": receipt["passed"], "cleanup": receipt["cleanup"], "templates": list(receipt["templates"]),
                      "hostAbi": receipt["hostAbi"], "publisherAuthenticated": False, "wslQualified": False}))
    return 0 if receipt["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
