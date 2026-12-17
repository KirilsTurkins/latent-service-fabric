#!/usr/bin/env python3
"""One bounded outside-checkout Rust authoring qualification, with retained evidence.

No release publishing, production trust changes or acceptance-ticket closure.
Compilers run without inherited secrets. Demo signing is a later, distinct
process and its keys never reach a compiler. Every failure keeps its own output.
"""
from __future__ import annotations

import argparse
import base64
from functools import partial
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import tomllib

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_observation import build_environment, resolve_tools
from tools.check_rust_capsule_ownership import check as ownership
from tools.phase3_resource_identity import file_identity, inventory as directory_identity, source_identity
from tools.run_rust_capsule_workflow import run as node_workflow
from tools.rust_capsule_build import Commands, build
from tools.rust_capsule_project import ROOT, TEMPLATES, create, digest, fresh, read_file, read_json, write_json, host_projection_inputs

HELPERS = ("rust_capsule.py", "rust_capsule_project.py", "rust_capsule_build.py", "qualify_rust_capsules.py",
    "run_rust_capsule_workflow.py", "rust_capsule_cases.py", "rust_capsule_node.py", "check_rust_capsule_ownership.py",
    "build_observation.py", "build_process.py", "build_process_linux.py", "build_process_windows.py", "build_process_signals.py",
    "phase2_operator_process.py", "phase2_operator_scenario.py", "phase3_management_scenario.py",
    "phase3_resource_os.py", "phase3_resource_identity.py", "phase3_resource_profile.py", "sdk_provider_scenario.py",
    "sdk_provider_http_fixture.py", "stage_runtime_wit.py", "build_guest_capsules.py", "wait_capsule_audit_idle.py",
    "guest_compatibility.py", "guest_compatibility_build.py", "dev_workflow/common.py")


def inputs(language="rust"):
    helpers = HELPERS
    if language == "rust":
        helpers += ("application_dependencies.py", "application_dependency_store.py", "application_dependency_tools.py",
                    "application_dependency_approval.py", "rust_application_dependencies.py", "captured_compiler_isolation.py",
                    "rust_dependency_fixture.py", "rust_dependency_authoring.py", "cargo_native_authoring.py",
                    "rust_dependency_recovery.py", "rust_dependency_failures.py")
    elif language == "c":
        helpers += ("c_capsule.py", "c_capsule_project.py", "c_capsule_build.py",
                    "qualify_c_capsules.py", "c_guest/compiler.py", "c_guest/bindings.py", "c_guest/closed_headers.py",
                    "application_dependencies.py", "application_dependency_store.py", "application_dependency_tools.py",
                    "c_application_dependencies.py", "c_static_symbols.py", "c_static_archive_build.py",
                    "captured_compiler_isolation.py", "c_dependency_fixture.py", "c_dependency_controls.py",
                    "c_generator_authoring.py", "c_generator_fixture.py", "c_dependency_authoring.py")
    elif language == "go":
        helpers += ("go_capsule.py", "go_capsule_project.py", "go_capsule_build.py",
                    "qualify_go_capsules.py", "build_go_guest_capsules.py", "guest_runtime_grants.py", "guest_runtime_profiles.py",
                    "go_guest/compiler.py", "go_guest/runtime.py", "go_guest/managed_idle.py", "go_guest/sdk.py", "go_guest/standard_log.py", "../.cargo/managed-guest.toml",
                    "application_dependencies.py", "application_dependency_store.py", "application_dependency_tools.py",
                    "application_dependency_approval.py", "go_application_dependencies.py", "go_proxy_tls.py", "captured_compiler_isolation.py",
                    "go_generator_authoring.py", "go_generator_fixture.py", "go_dependency_fixture.py", "go_dependency_recovery.py", "go_dependency_authoring.py", "go_native_authoring.py", "guest_authoring_frontend.py")
    elif language == "typescript":
        helpers += ("typescript_capsule.py", "build_typescript_guest_capsules.py", "qualify_typescript_capsules.py",
                    "typescript_guest/project.py", "typescript_guest/build.py", "typescript_guest/compiler.py",
                    "typescript_guest/probe.py", "typescript_guest/componentize.mjs", "typescript_guest/bundle.mjs",
                    "typescript_guest/signed64.mjs", "typescript_guest/resources.mjs", "typescript_guest/source_splicer.mjs",
                    "typescript_guest/async_waiters.mjs", "../.cargo/managed-guest.toml",
                    "application_dependencies.py", "application_dependency_store.py", "application_dependency_tools.py",
                    "application_dependency_approval.py", "typescript_application_dependencies.py", "captured_compiler_isolation.py",
                    "typescript_generator_authoring.py", "typescript_generator_fixture.py", "typescript_dependency_fixture.py", "typescript_dependency_authoring.py", "typescript_registry_tls.py", "guest_authoring_frontend.py",
                    "typescript_console_probe.py", "typescript_guest/console_profile.py", "typescript_guest/console.mjs",
                    "typescript_guest/activation_module.mjs", "typescript_guest/entropy.mjs", "typescript_guest/entropy_profile.py")
    elif language == "dotnet":
        helpers += ("dotnet_capsule.py", "build_dotnet_guest_capsules.py", "qualify_dotnet_capsules.py",
                    "dotnet_guest/project.py", "dotnet_guest/build.py", "dotnet_guest/compiler.py", "dotnet_guest/composer.py", "dotnet_guest/compatibility.py", "dotnet_guest/outputs.py", "dotnet_guest/sdk.py",
                    "dotnet_guest/runtime.py", "dotnet_guest/entropy.py", "dotnet_guest/entropy_grants.py",
                    "dotnet_guest_bindings.py", "check_dotnet_capsule_ownership.py", "guest_runtime_grants.py", "guest_runtime_profiles.py",
                    'application_dependencies.py', 'application_dependency_store.py', 'application_dependency_tools.py',
                    'application_dependency_approval.py', 'captured_compiler_isolation.py', 'dotnet_compiler_isolation.py',
                    'dotnet_application_dependencies.py', 'dotnet_registry_tls.py', 'dotnet_dependency_fixture.py', 'dotnet_dependency_recovery.py',
                    'dotnet_resource_fixture.py', 'dotnet_guest/resources.py', 'guest_resources.py',
                    "../.cargo/managed-guest.toml")
    host_projection = host_projection_inputs() if language == "rust" else {}
    selected = {"runtime": source_identity(ROOT), "sdk": directory_identity(ROOT / f"sdk/{language}-guest"),
            "wit": directory_identity(ROOT / "wit/platform"), "schemas": directory_identity(ROOT / "schemas"),
            "guide": file_identity(ROOT / f"docs/component-development/{language}-authoring.md"),
            "helpers": {name: file_identity(ROOT / "tools" / name, 1024 * 1024) for name in helpers}}
    if host_projection:
        selected["hostProjection"] = {name: file_identity(ROOT / name, 1024 * 1024) for name in host_projection}
    return selected


def guide_steps(article: str) -> list[str]:
    """Collect one executable Bash block from each numbered tutorial step."""
    steps = []
    section = None
    language = None
    body = []
    for line in article.splitlines(keepends=True):
        marker = line.rstrip("\r\n")
        if language is not None:
            if marker == "```":
                if language == "bash" and section is not None:
                    section.append("".join(body))
                language = None
            else:
                body.append(line)
        elif marker.startswith("```"):
            language = marker[3:]
            body = []
        elif marker.startswith("## "):
            numbered = re.fullmatch(r"## ([0-9]+)\. .+", marker)
            section = None
            if numbered:
                if int(numbered[1]) != len(steps) + 1:
                    raise ValueError("review the authoring guide step order")
                section = []
                steps.append(section)
    if language is not None or len(steps) != 6 or any(len(step) != 1 for step in steps):
        raise ValueError("review the authoring guide execution steps")
    return [step[0] for step in steps]


def read_authoring_guide(source: Path, language: str) -> bytes:
    # The C and Java tutorials include their optional library and runtime profiles.
    limit = 65536 if language in {"c", "java"} else 32768
    return read_file(source, limit)


def guide(output: Path, environment: dict[str, str], language="rust"):
    """Execute the six printed tutorial steps with the built tools."""
    output = fresh(output)
    source = ROOT / f"docs/component-development/{language}-authoring.md"
    before = read_authoring_guide(source, language)
    blocks = guide_steps(before.decode().replace("\r\n", "\n"))
    script = output / "guide.sh"
    script.write_text("\n".join(blocks), encoding="utf-8")
    projects = output / "projects"
    commands = Commands(ROOT, output, dict(environment, **{f"LSF_{language.upper()}_PROJECTS": str(projects)}))
    bash = shutil.which("bash", path=environment["PATH"])
    if bash is None:
        raise ValueError("Bash is required to execute the printed authoring guide")
    commands.run("printed-guide", bash, "--noprofile", "--norc", script)
    for filename, category, expected in (
        ("answer.json", "success", [{"ok": "Hello, Ada!"}]),
        ("error.json", "declared-error", [{"err": "Please enter a name."}]),
    ):
        value = read_json(projects / "results" / filename)
        payload = value["data"].get("payload") or value["data"]["declaredError"]["payload"]
        actual = json.loads(base64.b64decode(payload["data"], validate=True))
        if value["category"] != category or not value["outcomeKnown"] or actual != expected:
            raise ValueError("printed authoring guide result mismatch")
    if read_authoring_guide(source, language) != before:
        raise ValueError("authoring guide changed during execution")
    result = {"status": "passed", "sourceDigest": digest(before), "bashSteps": len(blocks), "commands": commands.records}
    write_json(output / "guide.json", result)
    return result


def qualify(output: Path, *, offline=False, language="rust", typescript_tools=None, dotnet_tools=None,
            application_dependencies=False, static_application_dependencies=False, approved_generator=False,
            standard_typescript_console=False, go_sdk_proxy=None):
    if go_sdk_proxy is not None and (language != "go" or application_dependencies):
        raise ValueError("Go SDK module proxy requires standalone Go qualification")
    if type(standard_typescript_console) is not bool or standard_typescript_console and (language != 'typescript' or application_dependencies):
        raise ValueError('standard console qualification requires standalone TypeScript')
    if language not in {"rust", "c", "go", "typescript", "dotnet"}:
        raise ValueError("unsupported authoring qualification language")
    if static_application_dependencies and (language != "c" or not application_dependencies):
        raise ValueError("static application qualification requires captured C source qualification")
    if type(approved_generator) is not bool or approved_generator and (language not in {"c", "go", "typescript"} or not application_dependencies):
        raise ValueError("approved generator qualification requires captured C, Go or TypeScript source qualification")
    if language == "typescript" and typescript_tools is None:
        raise ValueError("explicit pinned TypeScript compiler installation required")
    creator, builder = create, build
    if language == "c":
        from tools.c_capsule_project import create as creator
        from tools.c_capsule_build import build as builder
    elif language == "go":
        from tools.go_capsule_project import create as creator
        from tools.go_capsule_build import build as builder
        if go_sdk_proxy is not None:
            builder = partial(builder, sdk_module_proxy=go_sdk_proxy)
    elif language == "typescript":
        from tools.typescript_guest.project import create as creator
        from tools.typescript_guest.build import build as builder
        typescript_tools = Path(typescript_tools).resolve(strict=True)
    elif language == "dotnet":
        from tools.dotnet_guest.project import create as creator
        from tools.dotnet_guest.build import build as builder
        if dotnet_tools is None:
            raise ValueError("explicit pinned .NET compiler installation required")
        dotnet_tools = Path(dotnet_tools).resolve(strict=True)
    output = output.absolute()
    if output == ROOT or ROOT in output.parents:
        raise ValueError("qualification projects must be outside the runtime checkout")
    output = fresh(output)
    result = {"schemaVersion": f"latent.{language}-capsule.qualification.v1", "status": "in-progress",
              "releasePublication": "not-performed", "newcomerReview345": "pending-human-review"}
    stage = "source"
    try:
        before = inputs(language)
        write_json(output / "source-inputs.json", before)
        result["sourceIdentityDigest"] = digest((output / "source-inputs.json").read_bytes())
        pins = tomllib.loads((ROOT / "tools/toolchain.toml").read_text())
        environment = build_environment(output)
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
        environment.update(CARGO_TARGET_DIR=str(target), CARGO_PROFILE_DEV_DEBUG="0", CARGO_PROFILE_TEST_DEBUG="0",
                           CARGO_INCREMENTAL="0", RUSTUP_TOOLCHAIN=pins["rust"]["toolchain"])
        if offline:
            environment["CARGO_NET_OFFLINE"] = "true"
        paths, materials = resolve_tools(pins, ROOT, environment)
        environment["RUSTC"] = str(paths["rustc"])
        cargo_options = ["--config", ROOT / ".cargo/managed-guest.toml"] if language in {"go", "typescript", "dotnet"} else []
        if language == "typescript":
            environment["LSF_TYPESCRIPT_TOOLS"] = str(typescript_tools)
        if language == "dotnet":
            environment["LSF_DOTNET_TOOLS"] = str(dotnet_tools)
        commands = Commands(ROOT, output, environment, **(
            {"deadline_seconds": 3600, "command_seconds": 1800} if language in {"go", "typescript", "dotnet"} else {}))
        result["commandLimits"] = {"overallSeconds": 3600 if language in {"go", "typescript", "dotnet"} else 900,
                                   "perCommandSeconds": commands.command_seconds}
        result["tools"] = materials
        stage = "host-build"
        go_diagnostic = ["-p", "latent-wasmtime", "--example", "go_runtime_probe"] if language == "go" else []
        commands.run(stage, paths["cargo"], *cargo_options, "build", "--locked", "-p", "latent", "-p", "latentd", "--bins",
            "-p", "latent-packaging", "--example", "package", "--example", "capsule_contracts",
            "-p", "latent-policy", "--example", "capsule_authoring", *go_diagnostic)
        if inputs(language) != before:
            raise ValueError("host sources changed during compilation")
        binaries = {name: target / "debug" / name for name in ("latent", "latentd", "examples/package", "examples/capsule_contracts", "examples/capsule_authoring")}
        if language == "go":
            binaries["examples/go_runtime_probe"] = target / "debug/examples/go_runtime_probe"
        # Shared Cargo targets can be rebuilt by another qualification. Keep
        # the exact completed products owned by this immutable observation.
        owned_binaries = output / "native-binaries"
        owned_binaries.mkdir(mode=0o700)
        frozen = {}
        for name, binary in binaries.items():
            expected = file_identity(binary, 512 * 1024 * 1024)
            owned = owned_binaries / name.replace("/", "-")
            shutil.copyfile(binary, owned)
            owned.chmod(0o700)
            if file_identity(owned, 512 * 1024 * 1024) != expected or file_identity(binary, 512 * 1024 * 1024) != expected:
                raise ValueError("completed native product changed during qualification capture")
            frozen[name] = owned
        binaries = frozen
        result["binaries"] = {name: file_identity(path) for name, path in binaries.items()}
        stage = "standalone-builds"
        built = []
        result["builds"] = {}
        (output / "projects").mkdir(mode=0o700)
        (output / "builds").mkdir(mode=0o700)
        for template in TEMPLATES:
            project = creator(output / "projects" / template, template)
            if standard_typescript_console and template == 'greeting':
                from tools.typescript_console_probe import prepare as prepare_console
                result['standardConsole'] = prepare_console(project)
            executable_approval = None
            if language == "dotnet" and template == "greeting":
                from tools.dotnet_resource_fixture import install as install_resources
                result["embeddedResources"] = install_resources(project)
                if not application_dependencies:
                    # This standard lookup fixture uses CLR string hashing.
                    # Its seed needs the existing explicit noncrypto port;
                    # dependency qualification declares the same port itself.
                    from tools.dotnet_guest.entropy_grants import declare
                    declare(project)
                write_json(output / "embedded-resource-fixture.json", result["embeddedResources"])
            if language == "rust" and application_dependencies and template == "greeting":
                from tools.rust_dependency_fixture import install
                stage = "application-dependency-capture"
                result["applicationDependencies"] = install(project, output / "outside-project-dependencies", paths["cargo"])
                write_json(output / "application-dependency-fixture.json", result["applicationDependencies"])
                stage = "unapproved-executable-input-denial"
                denied = output / "builds/greeting-approval-required"
                try:
                    builder(project, denied, binaries["examples/capsule_contracts"], binaries["examples/package"],
                            "https://github.com/KirilsTurkins/latent-service-fabric", offline=True)
                except ValueError:
                    request = read_json(denied / "executable-input-approval-request.json")
                    failure = read_json(denied / "BUILD-FAILED.json")
                    if failure["stage"] != "executable-input-approval" or (denied / "BUILD-COMPLETE.json").exists():
                        raise ValueError("unapproved executable input failed outside the retained approval boundary")
                    # Only this SDK-owned fixture policy reviews a freshly retained
                    # request. Normal application builds never self-approve it.
                    executable_approval = request["identity"]
                    result["applicationDependencies"]["executableApproval"] = executable_approval
                else:
                    raise ValueError("application build tools executed without exact approval")
                stage = "standalone-builds"
            if language == "c" and application_dependencies and template == "greeting":
                from tools.c_dependency_fixture import install
                stage = "application-dependency-capture"
                result["applicationDependencies"] = install(project, output / "outside-project-dependencies")
                write_json(output / "application-dependency-fixture.json", result["applicationDependencies"])
                if approved_generator:
                    from tools.c_generator_fixture import install as install_generator
                    stage = "approved-c-generator"
                    result["approvedGenerator"] = install_generator(project, output / "outside-project-generator")
                stage = "standalone-builds"
            if language == "typescript" and application_dependencies and template == "greeting":
                from tools.typescript_dependency_fixture import install
                stage = "application-dependency-capture"
                result["applicationDependencies"] = install(project, output / "outside-project-dependencies")
                write_json(output / "application-dependency-fixture.json", result["applicationDependencies"])
                if approved_generator:
                    from tools.typescript_generator_fixture import install as install_typescript_generator
                    stage = "approved-typescript-generator"
                    result["approvedGenerator"] = install_typescript_generator(project, output / "outside-project-generator")
                stage = "standalone-builds"
            if language == "go" and template == "greeting" and not application_dependencies:
                # The qualification owns this freshly created, trusted starter.
                commands.run("go-host-unit-tests", sys.executable, "-B", ROOT / "tools/go_capsule.py",
                             "host-test", project)
                result["goHostUnitTests"] = "passed"
            if language == "go" and application_dependencies and template == "greeting":
                from tools.go_dependency_fixture import install
                stage = "application-dependency-capture"
                go = shutil.which("go", path=commands.environment["PATH"])
                if go is None:
                    raise ValueError("missing pinned Go module resolver")
                result["applicationDependencies"] = install(project, output / "outside-project-dependencies", Path(go).resolve(strict=True))
                write_json(output / "application-dependency-fixture.json", result["applicationDependencies"])
                if approved_generator:
                    from tools.go_generator_fixture import install as install_go_generator
                    stage = "approved-go-generator"
                    result["approvedGenerator"] = install_go_generator(project, output / "outside-project-generator")
                stage = "standalone-builds"
            if language == 'dotnet' and application_dependencies and template == 'greeting':
                from tools.dotnet_dependency_fixture import install
                stage = 'application-dependency-capture'
                result['applicationDependencies'] = install(project, output / 'outside-project-dependencies', dotnet_tools)
                write_json(output / 'application-dependency-fixture.json', result['applicationDependencies'])
                stage = 'unapproved-executable-input-denial'
                denied = output / 'builds/greeting-approval-required'
                try:
                    builder(project, denied, binaries['examples/capsule_contracts'], binaries['examples/package'],
                            'https://github.com/KirilsTurkins/latent-service-fabric', tools=dotnet_tools, offline=True)
                except ValueError as error:
                    failure = read_json(denied / 'BUILD-FAILED.json')
                    if failure['stage'] != 'executable-input-approval' or (denied / 'BUILD-COMPLETE.json').exists():
                        raise ValueError('unapproved NuGet generator failed outside the retained approval boundary') from error
                    request = read_json(denied / 'executable-input-approval-request.json')
                    # Only the SDK-owned controlled fixture policy approves this
                    # freshly retained exact request. Normal builds never do so.
                    executable_approval = request['identity']
                    result['applicationDependencies']['executableApproval'] = executable_approval
                else:
                    raise ValueError('application NuGet generator executed without exact approval')
                stage = 'standalone-builds'
            artifact = builder(project, output / "builds" / template, binaries["examples/capsule_contracts"],
                binaries["examples/package"], "https://github.com/KirilsTurkins/latent-service-fabric",
                **({"offline": offline or executable_approval is not None, "executable_approval": executable_approval} if language == "rust" else
                   {"tools": typescript_tools} if language == "typescript" else
                   {"tools": dotnet_tools, "offline": offline or executable_approval is not None,
                    "executable_approval": executable_approval} if language == "dotnet" else {}))
            built.append(artifact)
            result["builds"][template] = read_json(artifact / "BUILD-COMPLETE.json")
            if approved_generator and template == "greeting":
                stage = "generated-source-offline-rebuild"
                rebuilt = builder(project, output / "builds/greeting-offline-rebuild",
                    binaries["examples/capsule_contracts"], binaries["examples/package"],
                    "https://github.com/KirilsTurkins/latent-service-fabric",
                    **({"tools": typescript_tools} if language == "typescript" else {}))
                original_complete, rebuilt_complete = result["builds"][template], read_json(rebuilt / "BUILD-COMPLETE.json")
                if any(original_complete[key] != rebuilt_complete[key] for key in ("sourceDigest", "sdkBindingDigest")):
                    raise ValueError("generated source offline rebuild changed captured source or SDK identity")
                for candidate in (artifact, rebuilt):
                    material = next(item for item in read_json(candidate / "build-observation.json")["materials"]
                                    if item["name"] == language + "-generator-inputs")
                    if material != {"name": language + "-generator-inputs",
                            "digest": result["approvedGenerator"]["generatedInputsDigest"],
                            "size": len(read_file(project / (language + '-generated-inputs.json')))}:
                        raise ValueError("generated source provenance does not bind the signable captured inputs")
                result["builds"]["greeting-offline-rebuild"] = rebuilt_complete
                result["approvedGenerator"]["offlineRebuild"] = "same-captured-source-and-sdk"
                stage = "standalone-builds"
            if language == 'dotnet' and application_dependencies and template == 'greeting':
                receipt = read_json(artifact / 'executable-input-outputs.json')
                outputs = receipt['outputs']
                generated = [name for name in outputs if 'CapturedPayload' in name and name.endswith('.cs')]
                if not generated or receipt['approvalIdentity'] != executable_approval or receipt['compilerCommandSucceeded'] is not True:
                    raise ValueError('approved serializer generator did not emit the actual captured payload source')
                for name, expected in outputs.items():
                    data = (artifact / 'executable-input-outputs' / name).read_bytes()
                    if {'digest': digest(data), 'size': len(data)} != expected:
                        raise ValueError('retained NuGet generated output differs from the compiled capture')
                result['applicationDependencies']['generatedOutputs'] = outputs
        if language == "go":
            stage = "go-recovery-diagnostic"
            commands.run(stage, binaries["examples/go_runtime_probe"],
                         output / "builds/recovery/component.wasm", "--recovery")
        stage = "ownership"
        if language == "rust":
            result["ownership"] = ownership(output / "ownership", offline=offline)
        elif language == "c":
            commands.run("c-scope-compile", "zig", "cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                "-I", ROOT / "sdk/c-guest/include", ROOT / "sdk/c-guest/tests/ownership.c", "-o", output / "c-ownership")
            commands.run("c-scope-runtime", output / "c-ownership")
        elif language == "go":
            commands.run("go-owner-tests", "go", "test", ROOT / "sdk/go-guest/ownership/owner.go",
                         ROOT / "sdk/go-guest/ownership/owner_test.go")
        elif language == "dotnet":
            from tools.check_dotnet_capsule_ownership import check
            result["ownership"] = check(output / "ownership", environment)
        else:
            node = shutil.which("node", path=environment["PATH"])
            if node is None:
                raise ValueError("pinned Node compiler required")
            owners = output / "typescript-owners"
            commands.run("typescript-owner-compile", node, typescript_tools / "node_modules/typescript/bin/tsc",
                "--target", "ES2022", "--module", "NodeNext", "--moduleResolution", "NodeNext", "--strict",
                "--lib", "ES2022", "--outDir", owners, ROOT / "sdk/typescript-guest/capabilities/owner.ts",
                ROOT / "sdk/typescript-guest/capabilities/result.ts")
            write_json(owners / "package.json", {"type": "module"})
            commands.environment["LSF_TYPESCRIPT_OWNERS"] = str(owners)
            commands.run("typescript-owner-tests", node, "--test", ROOT / "sdk/typescript-guest/tests/owner.test.mjs",
                         ROOT / "sdk/typescript-guest/tests/signed64.test.mjs")
        stage = "sdk-runtime-ownership"
        # Rust/C qualifications preserve their combined runtime gate. Go runs
        # the same ten provider/ownership cases with actual Go components.
        sdk_builder = f"build_{language}_guest_capsules.py" if language in {"go", "typescript", "dotnet"} else "build_guest_capsules.py"
        sdk_tools = (["--contracts-tool", binaries["examples/capsule_contracts"], "--packager", binaries["examples/package"]]
                     if language == "go" else [])
        if go_sdk_proxy is not None:
            sdk_tools.extend(["--sdk-module-proxy", go_sdk_proxy])
        commands.run("build-sdk-guests", sys.executable, ROOT / "tools" / sdk_builder, "--output", output / "sdk-guests",
                     *sdk_tools,
                     *(["--tools", typescript_tools] if language == "typescript" else
                       ["--tools", dotnet_tools] if language == "dotnet" else []))
        commands.environment["LSF_GUEST_CAPSULES"] = str(output / "sdk-guests")
        if language in {"go", "typescript", "dotnet"}:
            commands.environment["LSF_GUEST_SDK_LANGUAGE"] = language
        if language == "typescript":
            commands.run("typescript-real-sdk-error-boundary", paths["cargo"], *cargo_options,
                "run", "--locked", "-p", "latent-wasmtime", "--example", "typescript_runtime_probe", "--",
                output / "sdk-guests/typescript-random/component.wasm", "speed", "sdk-random")
            commands.run("typescript-sdk-resources", paths["cargo"], *cargo_options, "run", "--locked", "-p", "latent-wasmtime",
                "--example", "typescript_runtime_probe", "--", output / "sdk-guests/typescript-blob/component.wasm",
                "speed", "sdk-blob")
            for role in ("service", "callee"):
                commands.run("typescript-sdk-" + role + "-memory", paths["cargo"], *cargo_options,
                    "run", "--locked", "-p", "latent-wasmtime", "--example", "typescript_runtime_probe", "--",
                    output / f"sdk-guests/typescript-{role}/component.wasm", "speed", "sdk-" + role + "-memory")
        if language == "dotnet":
            commands.run("dotnet-real-sdk-secret-cleanup", paths["cargo"], *cargo_options,
                "run", "--locked", "-p", "latent-wasmtime", "--example", "typescript_runtime_probe", "--",
                output / "sdk-guests/dotnet-secrets/component.wasm", "speed", "sdk-dotnet-secrets")
        commands.run("sdk-runtime-tests", paths["cargo"], *cargo_options, "test", "--locked", "-p", "latent-wasmtime", "--test", "guest_sdk",
                     "--", "--ignored", "--test-threads=1", "--show-output")
        stage = "sign-demo"
        commands.run(stage, binaries["examples/capsule_authoring"], "demo-sign", output / "releases", *built)
        if approved_generator and language == 'go':
            write_json(output / 'releases/go-generator-probe.json',
                {key: result['approvedGenerator'][key] for key in ('nonce', 'value')})
        if approved_generator and language == 'typescript':
            write_json(output / 'releases/typescript-generator-probe.json',
                {key: result['approvedGenerator'][key] for key in ('nonce', 'value')})
        stage = "enforced-node"
        result["node"] = node_workflow(binaries["latent"], binaries["latentd"], output / "releases", output / "node",
            language=language, noncrypto_entropy=language == "dotnet",
            captured_dependency_recovery=language in {"rust", "dotnet", "go"} and application_dependencies,
            approved_go_generator=language == 'go' and approved_generator,
            approved_typescript_generator=language == 'typescript' and approved_generator,
            **({'standard_typescript_console': True} if standard_typescript_console else {}))
        if approved_generator and language == 'typescript':
            if (result['node'].get('approvedTypeScriptGenerator', {}).get('status') != 'passed'
                    or len(result['node']['approvedTypeScriptGenerator']['cases']) != 3):
                raise ValueError('approved TypeScript generated results were not observed on the signed component')
            result['approvedGenerator']['signedGeneratedResults'] = result['node']['approvedTypeScriptGenerator']
        if standard_typescript_console:
            if len(result['node'].get('typescriptConsoleCases', [])) != 8:
                raise ValueError('all signed TypeScript console cases must pass')
            result['standardConsole']['signedExecution'] = 'signed-admitted-component'
        if approved_generator and language == 'go':
            if (result['node'].get('approvedGoGenerator', {}).get('status') != 'passed'
                    or len(result['node']['approvedGoGenerator']['cases']) != 3):
                raise ValueError('approved Go generated results were not observed on the signed component')
            result['approvedGenerator']['signedGeneratedResults'] = result['node']['approvedGoGenerator']
        if language == "rust" and application_dependencies:
            from tools.rust_dependency_failures import qualify as qualify_ffi
            stage = "captured-native-ffi-failure"
            result["applicationDependencies"]["nativeFfi"] = qualify_ffi(output / "projects/greeting",
                output / "native-ffi", binaries["examples/capsule_contracts"], binaries["examples/package"],
                paths["wasm-tools"], commands)
        if language == "dotnet":
            result["embeddedResources"]["runtimeExecution"] = "signed-admitted-component"
        if approved_generator:
            result["approvedGenerator"]["runtimeExecution"] = "signed-admitted-component"
        if static_application_dependencies:
            from tools.c_static_archive_build import build as build_archive
            from tools.c_dependency_fixture import use_static_archive
            project = output / "projects/greeting"
            stage = "static-library-source-build"
            archive_output = build_archive(project, output / "static-library", "https://github.com/KirilsTurkins/latent-service-fabric")
            result["staticArchive"] = read_json(archive_output / "STATIC-ARCHIVE-COMPLETE.json")
            stage = "static-library-explicit-capture"
            result["staticApplicationDependencies"] = use_static_archive(project, archive_output / "library.a",
                read_json(archive_output / "archive-profile.json"), output / "outside-static-library-inputs",
                library_identity="outside-c-catalogue/library/2026.10")
            write_json(output / "static-application-dependency-fixture.json", result["staticApplicationDependencies"])
            stage = "static-library-component-build"
            static_artifact = builder(project, output / "builds/greeting-static", binaries["examples/capsule_contracts"],
                binaries["examples/package"], "https://github.com/KirilsTurkins/latent-service-fabric")
            result["builds"]["greeting-static"] = read_json(static_artifact / "BUILD-COMPLETE.json")
            stage = "static-library-sign-demo"
            source_greeting = output / "builds/greeting"
            static_builds = [static_artifact if path == source_greeting else path for path in built]
            commands.run(stage, binaries["examples/capsule_authoring"], "demo-sign", output / "releases-static", *static_builds)
            stage = "static-library-enforced-node"
            static_node = node_workflow(binaries["latent"], binaries["latentd"], output / "releases-static", output / "node-static", language="c")
            result["staticNode"] = {"status": static_node["status"], "receiptDigest": file_identity(output / "node-static/workflow.json")["sha256"]}
        stage = "printed-guide"
        if go_sdk_proxy is not None:
            environment["LSF_GO_SDK_MODULE_PROXY"] = str(go_sdk_proxy)
        result["guide"] = guide(output / "guide", environment, language)
        stage = "final-integrity"
        after = inputs(language)
        after_binaries = {name: file_identity(path) for name, path in binaries.items()}
        write_json(output / "source-inputs-after.json", after)
        write_json(output / "binaries-after.json", after_binaries)
        if after != before or after_binaries != result["binaries"]:
            raise ValueError("qualification inputs changed")
        result.update(status="passed", commands=commands.records)
        # Large raw OS observations live in the node receipt rather than being
        # duplicated in the parent qualification marker.
        result["node"] = {"status": result["node"]["status"], "receiptDigest": file_identity(output / "node/workflow.json")["sha256"]}
        write_json(output / "qualification.json", result)
        return result
    except BaseException as error:
        result.pop("node", None)
        result.update(status="failed", stage=stage, reason=str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__)
        write_json(output / "QUALIFICATION-FAILED.json", result)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--application-dependencies", action="store_true")
    args = parser.parse_args()
    print(json.dumps(qualify(args.output, offline=args.offline, application_dependencies=args.application_dependencies)))


if __name__ == "__main__":
    main()
