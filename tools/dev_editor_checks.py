"""Check editor views of maintained projects before building the actual components."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile

from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.dev_authoring_checks import identity, installed
from tools.dev_managed_tools import unpack
from tools.dev_workflow import project
from tools.dev_workflow.common import require


def regenerate(payload, author, *, failure=False, app=False):
    descriptor = project.load(author)[0]
    language = descriptor["language"]
    before = identity(author, descriptor)
    response = installed(payload, language, "editor", author / "app" if app else author, status=int(failure))
    require(identity(author, project.load(author)[0]) == before, "editor-altered-inputs-or-lock")
    return response.decode(errors="replace")


def clangd(author, name, *, mismatch=False):
    compiler = shutil.which("clangd-18") or shutil.which("clangd")
    require(compiler, "clangd-required-for-c-editor-check")
    source = author / "app/src" / name
    directory = author / ".latent/editor/c"
    result = run_bounded_result([compiler, "--enable-config=0", "--check=" + str(source),
        "--compile-commands-dir=" + str(directory)], author, build_environment(author.parent), 60, 2 * 1024 * 1024)
    logs = (result.stdout + result.stderr).decode(errors="replace")
    if mismatch:
        require(result.returncode and "Line 5:" in logs and "exports_examples_greeting_api_greet" in logs,
                "clangd-must-report-original-export-signature")
    elif result.returncode:
        raise ValueError(f"clangd failed for {name}\n" + "\n".join(
            row[:256] for row in logs.splitlines() if row.startswith("E["))[:2048])


def c_reviewed(author):
    from tools import c_dependency_authoring as authoring
    outside = author.parent / "reviewed-library"
    outside.mkdir()
    (outside / "reviewed.h").write_text(
        "#if GREETING_FACTOR != 7\n#error reviewed macro missing\n#endif\n"
        "static inline int scale(int x) { return x * GREETING_FACTOR; }\n", encoding="utf-8")
    (author / "app/src/second.c").write_text(
        '#include "reviewed.h"\nint scale_greeting(int n) { return scale(n); }\n', encoding="utf-8")
    artifact = {"id": "sample/greeting/1", "role": "application", "format": "directory",
                "mount": "dependencies/reviewed", "source": {"path": "../reviewed-library"}, "dependencies": [],
                "metadata": {"includeDirectories": ["."], "defines": {"GREETING_FACTOR": "7"}}}
    authoring.edit(author, "add", [artifact], [])
    candidate = author.parent / "candidate.json"
    captured = authoring.resolve(author, candidate)
    authoring.review(author, candidate, captured["candidateDigest"])
    (outside / "reviewed.h").unlink()


def check_c_review(payload, original):
    author = original.parent / "reviewed-c"
    shutil.copytree(original, author, ignore=shutil.ignore_patterns(".latent"))
    config = author / "app/capsule-project.json"
    values = json.loads(config.read_bytes())
    values["languageStandard"] = "c23"
    config.write_text(json.dumps(values), encoding="utf-8")
    c_reviewed(author)
    lock = author / "latent.dependencies.lock.json"
    reviewed = lock.read_bytes()
    regenerate(payload, author)
    commands = json.loads((author / ".latent/editor/c/compile_commands.json").read_bytes())
    require(len(commands) == 2 and all("-std=c23" in row["arguments"] and "wasm32-wasi" in row["arguments"]
            and "-DGREETING_FACTOR=7" in row["arguments"] for row in commands), "c-editor-reviewed-options")
    clangd(author, "second.c")
    require(lock.read_bytes() == reviewed, "c-editor-changed-reviewed-lock")


def check_typescript_review(payload, original, node, npm):
    from tools import typescript_application_dependencies as native, typescript_dependency_authoring as authoring
    from tools.build_snapshot import digest
    from tools.npm_lock_authoring import create_lock

    author = original.parent / "reviewed-npm"
    shutil.copytree(original, author, ignore=shutil.ignore_patterns(".latent", "tsconfig.json"))
    package = original.parent / "outside-module"
    package.mkdir()
    (package / "package.json").write_text(json.dumps({
        "name": "editor-library", "version": "1.0.0", "type": "module",
        "exports": {".": {"lsf-selected": "./selected.d.ts", "default": "./other.d.ts"}}}), encoding="utf-8")
    (package / "selected.d.ts").write_text('export declare const C: "selected";\n', encoding="utf-8")
    (package / "other.d.ts").write_text('export declare const C: "other";\n', encoding="utf-8")
    with (author / "app/src/main.ts").open("a", encoding="utf-8") as source:
        source.write('\nimport { C } from "editor-library";\nexport const value: "selected" = C;\n')
    authoring.edit(author, "add", identity="editor-library", local=package)
    create_lock(author, node=node, npm=npm)
    candidate = original.parent / "npm-candidate.json"
    native.resolve(author, candidate, node=node, npm=npm, selected={"conditions": ["lsf-selected"]})
    authoring.review(author, candidate, digest(candidate.read_bytes()))
    (package / "selected.d.ts").unlink()
    regenerate(payload, author)
    return author


def service_result(root, staged, native, author, *, changed):
    script = Path(__file__).with_name("dev_editor_service.mjs")
    result = run_bounded_result([str(staged / "node/bin/node"), str(script), str(staged / native / "tsc"),
                                 str(author)], root, build_environment(root), 75, 1024 * 1024)
    if result.returncode:
        raise ValueError("TypeScript language service failed\n" + result.stderr.decode(errors="replace")[-1536:])
    value = json.loads(result.stdout)
    expected = "name: number" if changed else "name: string"
    require(expected in value["hover"]["contents"]["value"], "typescript-editor-contextual-type")
    require({2584, 2591} <= {item["code"] for item in value["ambient"]}, "typescript-editor-dom-or-node-leak")
    if changed:
        require(any(row["code"] == 2345 and row["range"]["start"]["line"] == 6 for row in value["diagnostics"]),
                "typescript-editor-original-handler-line")
    else:
        require(not value["diagnostics"], "typescript-editor-unresolved-greeting")


def typescript_service(payload, author, *, changed):
    # The same native TypeScript package that owns tsc also serves LSP.
    with tempfile.TemporaryDirectory(prefix="lsf-editor-service-") as directory:
        root = Path(directory)
        native = "tools/node_modules/@typescript/typescript-linux-x64/lib/"
        staged = unpack(payload / "sdk", root / "typescript", lambda: None,
                        include=lambda path: path.startswith(("node/", native)))
        service_result(root, staged, native, author, changed=changed)
        if not changed:
            reviewed = check_typescript_review(payload, author, staged / "node/bin/node",
                                                staged / "node/lib/node_modules/npm/bin/npm-cli.js")
            service_result(root, staged, native, reviewed, changed=False)


def open_design_project(payload, author, root):
    """Exercise the actual SDK imports in the generated project as well as direct csc."""
    with tempfile.TemporaryDirectory(prefix="lsf-roslyn-project-") as directory:
        home = Path(directory)
        tools = unpack(payload / "sdk", home / "managed", lambda: None,
                       include=lambda name: name.startswith("dotnet/"))
        dotnet = tools / "dotnet"
        env = build_environment(home)
        env.update(HOME=directory, DOTNET_ROOT=str(dotnet), DOTNET_CLI_HOME=directory,
                   DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1", DOTNET_MULTILEVEL_LOOKUP="0",
                   DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1", NUGET_PACKAGES=str(home / "packages"))
        for suffix in ("props", "targets"):
            (root.parent / ("Directory.Build." + suffix)).write_text(
                f'<Project><Target Name="Unexpected{suffix}" BeforeTargets="CoreCompile">'
                '<Error Text="Unexpected parent import" /></Target></Project>', encoding="utf-8")
        result = run_bounded_result([str(dotnet / "dotnet"), "build", "Capsule.Editor.csproj",
                                     "--nologo", "--disable-build-servers", "-nr:false"], root, env, 120, 1024 * 1024)
        if result.returncode:
            raise ValueError("editor project failed\n" + (result.stdout + result.stderr).decode(errors="replace")[-1536:])
        require((root / "obj/project.assets.json").is_file() and not (author / "app/obj").exists()
                and not (author / "app/bin").exists(), "dotnet-editor-intermediate-leak")


def check_editor(payload, author, descriptor, name):
    language = descriptor["language"]
    if {"java": "shipping", "dotnet": "greeting", "typescript": "greeting", "c": "greeting"}.get(language) != name:
        return
    before = identity(author, descriptor)
    root = author / ".latent/editor" / language
    wit = author / "app/wit/world.wit"
    original = wit.read_bytes()
    regenerate(payload, author)
    if language == "c":
        clangd(author, "main.c")
        check_c_review(payload, author)
    elif language == "typescript":
        typescript_service(payload, author, changed=False)
    elif language == "java":
        settings = json.loads((root / "Capsule.code-workspace").read_bytes())["settings"]
        require("app/src" in settings["java.project.sourcePaths"] and
                any("teavm-interop-" in jar for jar in settings["java.project.referencedLibraries"]),
                "java-editor-needs-source-roots-and-interop")
    elif language == "dotnet":
        open_design_project(payload, author, root)
        config = (root / "Capsule.Editor.csproj").read_text(encoding="utf-8")
        require('Link="src/Main.cs"' in config and "PackageReference" not in config and
                "<RunAnalyzers>false</RunAnalyzers>" in config, "dotnet-editor-passive-design-project")
    try:
        mutation = (b"quote:", b"price:") if language == "java" else (b"name: string", b"name: u32")
        require(original.count(mutation[0]) == 1, "editor-test-expects-current-handler")
        wit.write_bytes(original.replace(*mutation))
        errors = regenerate(payload, author, app=True, failure=language in {"java", "dotnet"})
        if language == "c":
            clangd(author, "main.c", mismatch=True)
        elif language == "typescript":
            typescript_service(payload, author, changed=True)
        elif language == "java":
            require("Capsule.java:6:" in errors and "price(" in errors, "javac-original-handler")
        else:
            require("Main.cs(6," in errors and "CS0535" in errors and "Greet(uint)" in errors,
                    "roslyn-original-handler")
    finally:
        wit.write_bytes(original)
    regenerate(payload, author)
    if language == "typescript":
        # The next component build and scenarios must ignore deleted and
        # corrupted editor inputs, even when starting without a cached build.
        (author / "tsconfig.json").unlink()
        (root / "tsconfig.json").write_bytes(b"not JSON")
    elif language == "c":
        (root / "bindings/probe.h").write_bytes(b"#error editor headers are not compiler inputs\n")
    elif language == "java":
        (root / "generated/dev/latent/generated/Bindings.java").unlink()
    else:
        (root / "Capsule.Editor.csproj").write_bytes(b"not XML")
    require(before == identity(author, descriptor), "editor-refresh-must-preserve-build-snapshot")
