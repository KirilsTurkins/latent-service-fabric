#!/usr/bin/env python3
"""Build a source-bound, separately attestable six-client developer bundle."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dev_distribution as distribution
from tools.dev_workflow import external_client as protocol, paths
from tools.dev_workflow.common import TRANSACTION_HOST_ABI, digest, encode, require

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "sdk"


def put(out, relative, raw):
    dest = out / paths.relative(relative)
    dest.parent.mkdir(parents=True, exist_ok=True)
    paths.write_new(dest, raw)


def include(out, root, source, target=None):
    put(out, target or source, paths.read(root, source, protocol.MAX_ENTRY))


def collect(out, root, directory, pattern, *, skip=()):
    for path in sorted((root / directory).rglob(pattern)):
        if not path.name.endswith(skip):
            include(out, root, path.relative_to(root).as_posix())


def rust(out):
    # This SDK shares an owned result representation with the two wire crates.
    # Preserve the reviewed bytes implementation and its retirement semantics.
    cargo = (ROOT / "Cargo.toml").read_text(encoding="utf-8")
    keep = {"bytes", "prost", "tonic", "tonic-prost", "tonic-prost-build", "protoc-bin-vendored",
            "tokio", "http-body", "hyper-util", "tower", "serde_json"}
    deps = cargo.split("[workspace.dependencies]\n")[1].split("\n[", 1)[0].splitlines()
    subset = [line for line in deps if line.split(" ", 1)[0] in keep]
    require(len(subset) == len(keep), "client-rust-workspace-dependencies")
    package = cargo.split("[workspace.package]\n")[1].split("\n[", 1)[0]
    manifest = ['[workspace]', 'resolver = "2"', 'members = ["sdk/rust", "crates/latent-core", "crates/latent-rpc"]',
                'exclude = ["crates/vendor/bytes"]', '[workspace.package]', package, '[workspace.dependencies]',
                *subset, '', '[patch.crates-io]', 'bytes = { path = "crates/vendor/bytes" }',
                '[workspace.lints.rust]', 'unsafe_code = "forbid"', '']
    put(out, "Cargo.toml", "\n".join(manifest).encode())
    include(out, ROOT, "Cargo.lock")
    for item in ("sdk/rust", "crates/latent-core", "crates/latent-rpc"):
        collect(out, ROOT, item + "/src", "*.rs")
        name = item + "/Cargo.toml"
        spec = (ROOT / name).read_text(encoding="utf-8").split("[dev-dependencies]", 1)[0]
        if item == "sdk/rust":
            spec += "[dev-dependencies]\nserde_json.workspace = true\n"
        put(out, name, spec.encode())
    for item in ("Cargo.toml", "LICENSE", "PHYSICAL-RETIREMENT.md", "UPSTREAM.json", "README.md"):
        include(out, ROOT, "crates/vendor/bytes/" + item)
    collect(out, ROOT, "crates/vendor/bytes/src", "*.rs")
    collect(out, ROOT, "api/proto", "*.proto")
    collect(out, ROOT, "wit/platform", "*.wit")
    for name in ("crates/latent-rpc/build.rs", "api/proto/latent-api.protos",
                 "sdk/rust/examples/order_draft/mod.rs", "sdk/rust/examples/order_draft_recovery.rs",
                 "sdk/rust/examples/order_draft_edit.rs"):
        include(out, ROOT, name)
    # Prune unrelated workspace roots without updating any selected dependency.
    subprocess.run(["cargo", "metadata", "--offline", "--format-version", "1",
                    "--filter-platform", "x86_64-unknown-linux-gnu"], cwd=out,
                   check=True, stdout=subprocess.DEVNULL, timeout=90)
    original = tomllib.loads((ROOT / "Cargo.lock").read_text())["package"]
    subset = tomllib.loads((out / "Cargo.lock").read_text())["package"]
    def key(row):
        return row["name"], row["version"], row.get("checksum"), row.get("source")
    require({key(row) for row in subset} <= {key(row) for row in original}, "client-rust-dependency-drift")


def go(out):
    sdk = SDK / "go"
    for folder in ("profile", "transaction", "transport", "internal/rpc"):
        collect(out, sdk, folder, "*.go", skip=("_test.go",))
    for file in ("go.mod", "go.sum", "cmd/order-draft-recovery/main.go", "cmd/order-draft-edit/main.go"):
        include(out, sdk, file)
    require(any((out / "internal/rpc").rglob("*.pb.go")), "missing-generated-go-rpc")


def client_query(payload):
    """Build the read-only connectivity check with the same locked client as applications."""
    sdk = SDK / "go"
    def go(*args):
        return subprocess.check_output(["go", *args], cwd=sdk, timeout=180, text=True,
            env=dict(os.environ, GOENV="off", GOWORK="off", CGO_ENABLED="0", GOTOOLCHAIN="local")).strip()
    require(go("env", "GOOS") == "linux" and go("env", "GOARCH") == "amd64", "client-check-target")
    (payload / "bin").mkdir()
    go("build", "-mod=readonly", "-buildvcs=false", "-trimpath", "-o",
       str((payload / "bin/lsf-client-query").absolute()), "./cmd/lsf-client-query")
    module = json.loads(go("list", "-mod=readonly", "-m", "-json", "google.golang.org/protobuf"))
    include(payload, Path(go("env", "GOROOT")), "LICENSE", "licenses/go.txt")
    include(payload, Path(module["Dir"]), "LICENSE", "licenses/protobuf-go.txt")
    put(payload, "query-dependencies.json", encode({"go": go("env", "GOVERSION"), "protobuf": module["Version"]}))


def typescript(out):
    sdk = SDK / "typescript-client"
    for file in ("package.json", "package-lock.json", "examples/order-draft-recovery.mjs", "examples/order-draft-edit.mjs"):
        include(out, sdk, file)
    collect(out, sdk, "dist", "*.js")
    collect(out, sdk, "dist", "*.d.ts")
    require((out / "dist/node/index.js").is_file() and (out / "dist/node/index.d.ts").is_file(),
            "missing-node-transport")


def java(out):
    sdk = SDK / "java-client"
    include(out, sdk, "build/latent-java-client.jar", "latent-java-client.jar")
    for name in ("OrderDraftRecovery.java", "OrderDraftEdit.java"):
        include(out, sdk, "src/example/java/dev/latent/sdk/examples/" + name, name)
    include(out, ROOT, "packaging/dev/clients/FetchDependencies.java", "FetchDependencies.java")
    pins = []
    for row in json.loads((sdk / "dependencies.lock.json").read_bytes())["artifacts"]:
        if row["platform"] == "any":
            original = sdk / "build/deps" / Path(row["path"]).name
            require(distribution.file_digest(original) == ("sha256:" + row["sha256"], row["size"]),
                    "java-client-runtime-dependency-drift")
            pins.append(f'{row["sha256"]} {row["size"]} {row["path"]}\n')
    require(0 < len(pins) <= 64, "java-client-runtime-count")
    put(out, "runtime.lock", "".join(pins).encode("ascii"))


def dotnet(out, transport):
    sdk = SDK / "dotnet"
    for lib in ("Latent.Sdk", "Latent.Sdk.Transport"):
        include(out, transport, lib + ".dll")
    lock = json.loads((sdk / "Latent.Sdk.Transport/packages.lock.json").read_bytes())
    dependencies = lock["dependencies"]["net8.0"]
    packages = ("Google.Protobuf", "Grpc.Core.Api")
    lock["dependencies"]["net8.0"] = {name: dependencies[name] for name in packages}
    for example, directory in (("OrderDraftRecovery", ""), ("OrderDraftEdit", "edit/")):
        source = sdk / ("Latent.Sdk." + example)
        include(out, source, "Program.cs", directory + "Program.cs")
        project = (source / (source.name + ".csproj")).read_text(encoding="utf-8")
        # Both applications reference the authenticated transport. Keep the
        # recovery entry point read-only and its existing project path stable.
        prefix = "../" if directory else ""
        for lib in ("Latent.Sdk", "Latent.Sdk.Transport"):
            original = f'<ProjectReference Include="../{lib}/{lib}.csproj" />'
            require(project.count(original) == 1, "dotnet-client-project-root")
            project = project.replace(original,
                f'<Reference Include="{lib}"><HintPath>{prefix}{lib}.dll</HintPath></Reference>')
        if not directory:
            project = project.replace("  </ItemGroup>", '    <Compile Remove="edit/**/*.cs" />\n  </ItemGroup>')
        for name in packages:
            pin = dependencies[name]["resolved"]
            project = project.replace("  </ItemGroup>",
                f'    <PackageReference Include="{name}" Version="{pin}" />\n  </ItemGroup>')
        put(out, directory + example + ".csproj", project.encode())
        put(out, directory + "packages.lock.json", encode(lock))


def c(out, product):
    for name in ("liblatent.a", "libnghttp2.a"):
        include(out, product, name)
    collect(out, SDK / "c", "include", "*.h")
    for name in ("examples/order_draft_recovery.c", "examples/order_draft_edit.c", "dependencies.lock.json"):
        include(out, SDK / "c", name)
    for dependency, license_name in (("nanopb", "LICENSE.txt"), ("nghttp2", "COPYING")):
        path, = (product / "deps" / dependency).glob("*/" + license_name)
        include(out, path.parent, path.name, "licenses/" + dependency + ".txt")


def sbom(payload, commit, project, epoch):
    """Describe shipped code, with dependency locks retained beside each library."""
    document = "SPDXRef-DOCUMENT"
    packages, edges = [], []
    def add(name, release, owner=None, declared="NOASSERTION"):
        identifier = "SPDXRef-" + name
        packages.append({"SPDXID": identifier, "name": name, "versionInfo": release,
                         "downloadLocation": "NOASSERTION", "filesAnalyzed": False, "licenseDeclared": declared,
                         "licenseConcluded": "NOASSERTION", "copyrightText": "NOASSERTION"})
        edges.append({"spdxElementId": "SPDXRef-client-" + owner if owner else document,
                      "relationshipType": "DEPENDS_ON" if owner else "DESCRIBES", "relatedSpdxElement": identifier})
    for language in protocol.LANGUAGES:
        add("client-" + language, project["version"], declared=project["license"])
    if (payload / "query-dependencies.json").exists():
        for name, release in json.loads((payload / "query-dependencies.json").read_bytes()).items():
            add("query-" + name, release, "go", "BSD-3-Clause")
    for name in ("nghttp2", "nanopb"):
        lock = json.loads((payload / "clients/c/dependencies.lock.json").read_bytes())[name]
        add(name, lock["version"], "c")
    vendor = tomllib.loads((payload / "clients/rust/crates/vendor/bytes/Cargo.toml").read_text())["package"]
    add("bytes", vendor["version"], "rust", vendor["license"])
    return {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": document,
            "name": "LSF external client artifacts",
            "documentNamespace": "https://github.com/KirilsTurkins/latent-service-fabric/client-sbom/" + commit,
            "creationInfo": {"creators": ["Tool: lsf-developer-clients"],
                             "created": datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
            "documentComment": "Distributed SDKs and shipped third-party code. Application dependencies use the accompanying language locks.",
            "packages": packages, "relationships": edges}


def inventory(payload):
    files = []
    for path in sorted(payload.rglob("*")):
        if path.is_file():
            checksum, size = distribution.file_digest(path)
            files.append({"path": path.relative_to(payload).as_posix(), "sha256": checksum, "size": size,
                          "executable": False})
    return files


def assemble(output, c_build, dotnet_build, commit, epoch):
    payload = output / "payload"
    payload.mkdir(parents=True, mode=0o700)
    project = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]
    version = project["version"]
    distribution.project_notices(ROOT, payload / "licenses")
    include(payload, ROOT, protocol.CONTRACT)
    profile = protocol.contract((payload / protocol.CONTRACT).read_bytes())
    clients = payload / "clients"
    c(clients / "c", c_build)
    dotnet(clients / "dotnet", dotnet_build)
    java(clients / "java")
    go(clients / "go")
    client_query(payload)
    rust(clients / "rust")
    typescript(clients / "typescript")
    put(payload, "sbom.spdx.json", encode(sbom(payload, commit, project, epoch)))
    files = inventory(payload)
    index = {"schemaVersion": "latent.dev.external-clients.v1", "sourceCommit": commit, "version": version,
             "profile": profile, "clients": {lang: digest(encode(protocol.inventory(files, lang)))
                                              for lang in protocol.LANGUAGES}}
    put(payload, protocol.INDEX, encode(index))
    candidate = distribution.assemble(payload, output / "candidate", commit=commit, version=version,
        target="linux-x86_64", epoch=epoch, executables={"bin/lsf-client-query"}, archive_name="latent-external-clients.zip",
        host_abi=TRANSACTION_HOST_ABI)
    for language in protocol.LANGUAGES:
        protocol.select(payload, candidate, digest(encode(index)), language)
    return candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--c-build", type=Path, required=True)
    parser.add_argument("--dotnet-build", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30, text=True).strip()
    require(not git("status", "--porcelain"), "client-source-changes")
    commit = git("rev-parse", "HEAD")
    result = assemble(args.output.absolute(), args.c_build.absolute(), args.dotnet_build.absolute(),
                      commit, int(git("show", "-s", "--format=%ct", "HEAD")))
    require(not git("status", "--porcelain") and git("rev-parse", "HEAD") == commit, "client-source-changes")
    print(encode({"sourceCommit": commit, "archive": result["archive"], "publisherAuthenticated": False}).decode(), end="")


if __name__ == "__main__":
    main()
