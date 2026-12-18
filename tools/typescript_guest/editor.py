"""Use the compiler's Jco declarations in an uncaptured TypeScript project."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil

from tools import guest_resources
from tools.dev_workflow import paths
from tools.dev_workflow.common import require
from tools.typescript_application_dependencies import bundle_configuration
from tools.typescript_guest import runtime_profile as runtime, standard_global_types
from tools.typescript_guest.compiler import TypeGenerator
from tools.typescript_guest.probe import semantic
from tools.typescript_guest.project import validate

CONFIG = b'{\n  "extends": "./.latent/editor/typescript/tsconfig.json"\n}\n'


MODULES = ".latent/editor/typescript/node_modules"


def check_paths(owner, application, reviewed):
    # The language service discovers the nearest ancestor tsconfig. Keep this
    # pointer constant across refreshes and never replace personal configuration.
    if os.path.lexists(owner / "tsconfig.json"):
        require(paths.read(owner, "tsconfig.json", 65536) == CONFIG, "existing-project-tsconfig-is-not-sdk-owned")
    if reviewed:
        # A closer tree would shadow the reviewed package exports in the editor.
        for folder in (application / "src", application):
            require(not os.path.lexists(folder / "node_modules"), "nearer-node-modules-shadow-reviewed-packages")
        link = owner / "node_modules"
        require(not os.path.lexists(link) or (link.is_symlink() and os.readlink(link) == MODULES),
                "existing-project-node-modules-is-not-sdk-owned")


def connect(owner):
    if not os.path.lexists(owner / "tsconfig.json"):
        paths.write_new(owner / "tsconfig.json", CONFIG)
    # A paths wildcard bypasses package.json exports and customConditions.
    # A native lookup through this link preserves the exact nested package tree.
    link = owner / "node_modules"
    owned = link.is_symlink() and os.readlink(link) == MODULES
    if (owner / MODULES).is_dir():
        if not owned:
            link.symlink_to(MODULES, target_is_directory=True)
    elif owned:
        link.unlink()


def prepare(workspace):
    project, _, _ = validate(workspace.inputs.files)
    closure = workspace.closure
    modules = bundle_configuration(closure) if closure else None
    check_paths(workspace.inputs.dependency_root, workspace.application, modules is not None)
    profile = runtime.selected_profile(project, closure.lock if closure else None)
    provider = standard_global_types.select(closure) if closure and profile in runtime.NATIVE_PROFILES else None
    staged = workspace.managed(lambda path: path.startswith(("node/", "tools/")))
    node, tools = staged / "node/bin/node", staged / "tools"
    wasm = workspace.sdk / "bin/wasm-tools"
    for name in ("package.json", "package-lock.json"):
        require((tools / name).read_bytes() == workspace.inputs.files["vendor/lsf/sdk/typescript-guest/tools/" + name],
                "typescript-editor-toolchain-lock")
    world, source = project["world"], workspace.work / "wit"
    canonical = workspace.generate("canonical-wit", wasm, "component", "wit", source, "--no-docs").decode()
    graph = semantic(json.loads(workspace.generate("authoritative-types", wasm, "component", "wit", source, "--json")))
    if profile in runtime.NATIVE_PROFILES:
        runtime.check_application_bindings(graph, world, profile=profile)
    jco = tools / "node_modules/@bytecodealliance/jco/dist/jco.js"
    generator = TypeGenerator(workspace.generate, wasm, node, jco, profile, provider, workspace.output)
    declarations = generator.generate(workspace.work, workspace.output, world, canonical, graph,
        application_modules=modules, guest_tls="guestTls" in project,
        packaged_files=guest_resources.select(workspace.inputs.files))
    config = declarations.config
    # Resolve relative imports like ../generated/...js as if the original
    # application and the private declarations were a single source tree.
    app = Path(os.path.relpath(workspace.application, workspace.destination)).as_posix()
    options = config["compilerOptions"]
    options["rootDirs"] = [app, "."]
    config["include"] = [app + "/src/**/*.ts", "generated/**/*.d.ts"]
    shutil.copytree(workspace.work / "generated", workspace.data / "generated")
    if modules:
        shutil.copytree(workspace.work / modules["moduleRoot"], workspace.data / "node_modules")
    entry = "tsconfig.json"
    (workspace.data / entry).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return entry, None
