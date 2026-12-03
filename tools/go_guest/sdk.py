"""Install ergonomic wrappers over exact freshly generated WIT identities.

Only imported current capabilities get a wrapper. Package aliases come from
the generator's actual wasmimport declarations, never guessed version naming.
No WIT resource constructor or raw host handle is exported by the SDK facade.
"""
from __future__ import annotations
from pathlib import Path
import re

CAPABILITIES = {
    "http": ("latent:http/client@0.2.0", set()),
    "streaming": ("latent:http/streaming@0.3.0", {"Upload", "Body", "Chunk", "Response"}),
    "blob": ("latent:blob/blob@0.2.0", {"BlobHandle", "Chunk"}),
    "secrets": ("latent:secrets/reader@0.1.0", {"SecretValue"}),
    "events": ("latent:events/publisher@0.2.0", set()),
    "service": ("latent:service/invoke@0.1.0", set()),
    "random": ("latent:random/random@0.1.0", set()),
    "metrics": ("latent:telemetry/custom@0.1.0", set()),
    "state": ("latent:state/key-value@0.2.0", {"Transaction", "QueryView", "Page"}),
    "intents": ("latent:intents/staging@0.1.0", {"Transaction"}),
}

# These facades require a separately selected managed compiler port. Keep the
# ordinary generated SDK catalogue and its existing default path unchanged.
MANAGED_CAPABILITIES = {
    "network": ("latent:network/streams@0.1.0", {"Connection", "Chunk"}),
}


def export_declarations(text: str) -> str:
    """Keep the pinned export package's canonical types when replacing stubs.

    Componentize-go places business records and enums beside the empty export
    implementations. Removing that entire file also removes their real WIT
    owners. Only exact generated panic functions are replaced; generated type
    declarations remain intact, with imports used by those declarations.
    """
    stub = re.compile(r'(?m)^func [A-Z][A-Za-z0-9_]*\([^\n]*\)[^\n{]* \{\n'
                      r'\tpanic\("not implemented"\)\n\}\n')
    count = text.count('panic("not implemented")')
    if count == 0 or len(list(stub.finditer(text))) != count:
        raise ValueError("generated-Go-export-stub-drift")
    result = stub.sub("", text)
    blocks = list(re.finditer(r'(?ms)^import \(\n(.*?)^\)\n', result))
    if len(blocks) > 1:
        raise ValueError("generated-Go-export-import-drift")
    if blocks:
        block = blocks[0]
        declarations = result[:block.start()] + result[block.end():]
        imports = []
        for line in block[1].splitlines():
            match = re.fullmatch(r'\s*(?:([A-Za-z][A-Za-z0-9_]*)\s+)?"([^"\n]+)"\s*', line)
            if match is None:
                raise ValueError("generated-Go-export-import-drift")
            alias = match[1] or match[2].rsplit("/", 1)[-1]
            if re.search(r"\b" + re.escape(alias) + r"\.", declarations):
                imports.append(line)
        replacement = "import (\n" + "\n".join(imports) + "\n)\n" if imports else ""
        result = result[:block.start()] + replacement + result[block.end():]
    return result


def explicit_resource_owners(text: str) -> str:
    """Remove only the pinned generator's GC drops, never an explicit Drop.

    The SDK owns lifetime through Close/consume and final activation cleanup.
    A Go cleanup callback must not issue nondeterministic host effects or spawn
    a resource cleanup goroutine. Exact constructors make generator drift fail
    closed instead of applying a broad source substitution.
    """
    constructor = re.compile(
        r"(?m)^func (?P<name>[A-Z][A-Za-z0-9_]*)FromOwnHandle\(handleValue int32\) \*(?P=name) \{\n"
        r"\thandle := witRuntime.MakeHandle\(handleValue\)\n"
        r"\tvalue := &(?P=name)\{handle\}\n"
        r"(?P<cleanup>\truntime.AddCleanup\(value, func\(_ int\) \{\n"
        r"\t\thandleValue := handle.TakeOrNil\(\)\n"
        r"\t\tif handleValue != 0 \{\n"
        r"\t\t\tresourceDrop(?P=name)\(handleValue\)\n"
        r"\t\t\}\n\t\}, 0\)\n)"
        r"\treturn value\n\}")
    expected = len(re.findall(r"(?m)^func [A-Z][A-Za-z0-9_]*FromOwnHandle\(", text))
    if len(list(constructor.finditer(text))) != expected:
        raise ValueError("generated-Go-resource-owner-drift")
    result = constructor.sub(lambda match: match[0].replace(match["cleanup"], ""), text)
    if "runtime.AddCleanup" in result or "runtime.SetFinalizer" in result:
        raise ValueError("unreviewed-Go-generated-cleanup")
    if "runtime." not in result:
        result = result.replace('\t"runtime"\n', "")
    return result


def install(sdk: Path, module: Path, *, http_context: bool = False, network_context: bool = False) -> bool:
    output = module / "lsf"
    output.mkdir()
    (output / "ownership").mkdir()
    (output / "ownership/owner.go").write_bytes((sdk / "ownership/owner.go").read_bytes())
    sources = [(p, p.read_text()) for p in sorted(module.glob("*/wit_bindings.go"))]
    installed = {}
    for name, (identity, excluded) in (CAPABILITIES | MANAGED_CAPABILITIES).items():
        matches = [(path, text) for path, text in sources
                   if re.search(r"(?m)^//go:wasmimport " + re.escape(identity) + r" ", text)]
        if not matches:
            continue
        if len(matches) != 1:
            raise ValueError("ambiguous-Go-SDK-capability-identity:" + identity)
        source, text = matches[0]
        stable_constants = {}
        if name == 'network':
            if not network_context:
                raise ValueError('go-network-requires-selected-context')
            from tools.go_guest.network_context import enum_names, generated_source
            stable_constants = enum_names(text)
            text = generated_source(text)
        if name == 'streaming' and http_context:
            from tools.go_guest.http_context import generated_source
            text = generated_source(text)
        text = explicit_resource_owners(text)
        source.write_text(text, encoding="utf-8")
        package = re.search(r"(?m)^package ([a-zA-Z0-9_]+)$", text)
        if package is None or package[1] != source.parent.name:
            raise ValueError("unrecognized-generated-Go-package")
        types = re.findall(r"(?m)^type ([A-Z][A-Za-z0-9_]*) ", text)
        constants = re.findall(r"(?m)^\s+([A-Z][A-Za-z0-9_]*)\s+uint8\s*=\s*\d+\s*$", text)
        aliases = [f"type {item} = raw.{item}" for item in types if item not in excluded]
        bindings = {item: item for item in constants}
        bindings.update(stable_constants)
        aliases += [f"const {name} = raw.{raw_name}" for name, raw_name in bindings.items()]
        directory = output / name
        directory.mkdir()
        raw = package[1]
        installed[name] = raw
        (directory / "types.go").write_text(
            f'// Generated aliases from {identity}; no resource constructors.\npackage {name}\n\n'
            f'import raw "wit_component/{raw}"\n\n' + "\n".join(aliases) + "\n", encoding="utf-8")
        (directory / "api.go").write_text(
            (sdk / "capabilities" / (name + ".go.in")).read_text().replace("@raw@", raw), encoding="utf-8")
        if name == 'streaming' and http_context:
            (directory / 'context.go').write_text(
                (sdk / 'capabilities/streaming-context.go.in').read_text().replace('@raw@', raw), encoding='utf-8')
        if name == 'network':
            (directory / 'owner.go').write_bytes((sdk / 'capabilities/network-owner.go.in').read_bytes())
    if "intents" in installed:
        if "state" not in installed:
            raise ValueError("intent staging requires the canonical imported state owner")
        (output / "state/intent.go").write_text((sdk / "capabilities/state-intent.go.in").read_text()
            .replace("@intents@", installed["intents"]), encoding="utf-8")
    return http_context and 'streaming' in installed
