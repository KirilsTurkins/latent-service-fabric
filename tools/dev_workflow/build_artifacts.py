"""Package compiled bytes with the installed operator, preserving exact identities."""
from pathlib import Path
import time

from . import paths, process, transaction_binding
from .common import MAX_DOCUMENT, decode, digest, encode, require, sha


def invoke(cli: Path, source: Path, arguments: list[str], deadline: float, check) -> dict:
    remaining = deadline - time.monotonic()
    require(remaining > 0, "build-deadline-exceeded")
    result = process.run([str(cli), "--output", "json", *arguments], source,
                         timeout=remaining, check=check)
    require(result.returncode == 0, "built-artifact-validation-or-packaging-failed")
    value = decode(result.stdout)
    require(value.get("schemaVersion") == "latent.cli.result.v1" and value.get("category") == "success"
            and value.get("outcomeKnown") is True and isinstance(value.get("data"), dict), "packager-response-invalid")
    return value["data"]


def identities(source: Path, artifacts: dict) -> dict:
    return {name: paths.digest_file(source, file, 64 * 1024 * 1024)[0]
            for name, file in artifacts.items() if name != "packageRoot"}


def inventory(root: Path, manifest: Path):
    """Match the signer inventory for observed standalone guest recipes."""
    recipe = decode(paths.read(root, manifest.relative_to(root).as_posix()))
    observation = decode(paths.read(root, 'build-observation.json'))
    lock = decode(paths.read(root, 'wit-lock.json'))
    wit = {item['sourcePath']: item for item in lock['packages']}
    require(len(wit) == len(lock['packages']), 'ambiguous-wit-package')
    entries = []
    for layer in recipe['layers']:
        if layer['role'] not in ('component', 'asset'):
            continue
        name = paths.relative(layer['path'])
        checksum, size = paths.digest_file(root, paths.relative(layer['source']), 64 * 1024 * 1024)
        entry = {'kind': layer['role'], 'name': name, 'path': name, 'digest': checksum, 'size': size,
                 'digestScope': 'output-bytes', 'origin': 'package-input'}
        if name in wit:
            row = wit.pop(name)
            identifier, version = row['id'].rsplit('@', 1)
            require(row['digest'] == checksum and layer['role'] == 'asset', 'different-wit-for-package')
            entry.update(kind='wit-package', name=identifier, version=version, digestScope='wit-source')
        entries.append(entry)
    require(not wit, 'incomplete-wit-inventory')
    data = {'formatVersion': 1, 'packageKind': recipe['kind'], 'packageName': recipe['name'],
            'packageVersion': recipe['version'], 'dependencyCompleteness': 'declared-inputs-incomplete',
            'sourceSnapshotDigest': sha(observation['source']['snapshotDigest']), 'entries': entries}
    paths.write_new(root / 'controller-sbom.json', encode(data))
    return root / 'controller-sbom.json'


def package(cli: Path, source: Path, artifacts: dict, deadline: float, check, *, cached: bool) -> dict:
    component = paths.read(source, artifacts["component"], 64 * 1024 * 1024)
    require(component[:8] == b"\0asm\x0d\0\x01\0", "build-output-is-not-component-model")
    capsule = decode(paths.read(source, artifacts["capsule"], MAX_DOCUMENT))
    component_digest = digest(component)
    del component
    require(capsule.get("component", {}).get("digest") == component_digest, "built-component-digest-mismatch")
    transaction_binding.check_package(source, artifacts, capsule)
    profile = ["--phase4"] if "transactionBinding" in artifacts else []
    invoke(cli, source, [*profile, "validate", "capsule", str(source / artifacts["capsule"])], deadline, check)
    destination = source / artifacts["packageRoot"]
    if not cached:
        require(not destination.exists(), "compiler-must-not-assemble-package")
        manifest = source / artifacts["packageSource"]
        sbom = (['--sbom-inputs', str(inventory(manifest.parent, manifest))]
                if (manifest.parent / 'build-observation.json').exists() and (manifest.parent / 'wit-lock.json').exists()
                else [])
        invoke(cli, source, [*profile, "package", "build", "--source", str(manifest), "--input-root", str(manifest.parent),
                            *sbom, "--output-dir", str(destination)], deadline, check)
    result = invoke(cli, source, [*profile, "package", "inspect", str(destination)], deadline, check)
    sha(result.get("packageDigest"))
    require(result.get("componentDigest") == component_digest and result.get("trustEvaluated") is False
            and result.get("executionAuthorized") is False, "assembled-package-identity-mismatch")
    return result


def verify_receipt(source: Path, descriptor: dict, receipt: dict) -> None:
    require(identities(source, descriptor["artifacts"]) == receipt["artifacts"], "built-artifact-modified-before-use")
