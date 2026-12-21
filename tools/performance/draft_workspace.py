"""Build the installed Order Draft template with its exact two provider profiles."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import time

from tools import dev_packaged_transaction_operator as operator, dev_packaged_transaction_peer as peer
from tools.dev_workflow import aggregate_operator, build, build_client, compact_effects, compact_model
from tools.dev_workflow import compact_project, compact_revisions, compact_session, compact_store
from tools.dev_workflow import helper, paths, project, state, transaction_profile
from tools.dev_workflow.common import decode, encode, require


@dataclass
class Draft:
    base: Path
    local: Path
    root: Path
    connection: object
    language: str
    measurements: dict

    def call(self, operation, **options):
        return self.connection.call(operation, options, timeout=420)

    def compile(self, source, label):
        descriptor = project.load(source)[0]
        state.atomic(self.local, "trust.json", {"project": str(source), "recipe": project.trust_identity(descriptor)})
        start = time.monotonic_ns()
        result = build_client.run(self.local, self.connection, source, None)
        self.measurements[label] = time.monotonic_ns() - start
        return result

    @property
    def outside(self):
        return self.base / "private"

    @property
    def source(self):
        return self.base / "source"

    def inspect(self, current, action, settings):
        state.atomic(self.outside, "inspect.json", settings)
        result = subprocess.run([current / "bin/latentd", action, "--config", self.outside / "inspect.json"],
                                capture_output=True, timeout=90)
        require(not result.returncode and len(result.stdout) <= 1024**2, "draft-provider-inspection")
        return decode(result.stdout)


@contextmanager
def revision(store, base, language, timings):
    def create(spec, path):
        kit = compact_store.select(store, spec)
        view = compact_project.expand(spec, kit, kit.scaffold(spec))
        with view.private(store) as source:
            shutil.copytree(source, base / path)
        return view

    view = create(compact_model.Spec("order-draft-" + language + "-alice", language, "order-draft", draft="alice"),
                  "source")
    counter = create(compact_model.Spec("clicks", language, "counter"), "counter")
    selected = compact_store.lookup(store, view.spec, view.pins)
    require(selected["backend"] == "linux" and selected["profile"] == "transaction"
            and counter.pins.source == view.pins.source, "matching installed Linux transaction kit required")
    item = {"workspace": compact_store.allocate(), "port": compact_session.port(),
            "selection": selected["receipt"], "revision": True}
    compact_revisions.install(store, selected, item, provision=False, check=lambda: None,
                              allocate_port=compact_session.port)
    try:
        local, connection = compact_session.verify_workspace(store, item, selected)
        root = state.workspace(helper.root_directory(create=False) / "r", item["workspace"])
        draft = Draft(base, local, root, connection, language, timings)
        timings.update(source=view.pins.source, kit=selected["bundle"], runtime=view.pins.runtime)
        try:
            yield draft
        finally:
            draft.call("down")
    finally:
        compact_revisions.remove(store, item)


def add_https(node, outside):
    with socket.socket() as test:
        test.bind(("127.0.0.1", 0))
        origin = {"scheme": "https", "host": "localhost", "port": test.getsockname()[1]}
    endpoint = {"formatVersion": 1, "origin": origin, "operationPath": "/effect", "lookupPrefix": "/receipts/",
                "endpointIncarnation": secrets.token_hex(32), "retentionMillis": 600000,
                "mediaType": "application/octet-stream", "maximumPayloadBytes": 64}
    paths.write_new(outside / "http-credential", secrets.token_hex(32).encode())
    node["providers"]["http"] = {
        "identity": {"id": "http", "tenant": "examples", "service": "runtime-host", "epoch": 1},
        "configuration": {"formatVersion": 1, "publicRoots": False,
                          "extraRoots": [list(paths.read(outside, "tls/ca.der"))],
                          "limits": {"maximumRequestBodyBytes": 32768, "maximumResponseBodyBytes": 32768,
                                     "maximumEncodedResponseBytes": 32768, "maximumHeaderBytes": 8192,
                                     "maximumHeaders": 32, "maximumRedirects": 0},
                          "destinations": [{"origin": origin, "addresses": {"networks": ["127.0.0.1/32"],
                                            "specialAddresses": ["127.0.0.1"]}, "resolution": {"kind": "static",
                                            "addresses": ["127.0.0.1"]}, "allowedRequestHeaders": [],
                                            "redirectDestinations": []}]},
        "credentialDirectory": str(outside), "credentials": [{"reference": "draft-credential",
            "file": "http-credential", "destination": 0, "header": "authorization"}], "deferred": [endpoint]}
    state.atomic(outside, "https.json", endpoint)
    return endpoint


def prepare(draft, archive):
    outside = draft.outside
    paths.new_directory(outside)
    layout, current, _, _ = aggregate_operator.installed(draft.root)
    tools = Path(state.load(draft.root, "tool-selection.json")["directory"])
    desc = project.load(draft.source)[0]
    signer, = (r for r in desc["build"]["tools"] if r["name"] == "test-signer")
    require(paths.digest_file(tools, signer["path"], 268435456)[0] == signer["sha256"], "unexpected signer")
    peer.install(outside, archive)
    profile = operator.initialize(draft.root, layout, current, outside, tools / signer["path"], draft.language)
    node = state.load(layout.node.parent, layout.node.name)
    for binding in node["providers"]["bindings"]:
        binding["consumerService"] = desc["service"]
    endpoint = add_https(node, outside)
    state.atomic(layout.node.parent, layout.node.name, node)

    # Resolve exact endpoint identities before generating the signed companion.
    # A separate, throwaway signed package supplies the inspector's policy.
    draft.compile(draft.base / "counter", "inspectorBuildNs")
    observed, _ = build.accepted(draft.root, state.load(draft.root, "project.json"))
    signed = draft.base / "test-signer"
    subprocess.run([tools / signer["path"], "demo-sign-transaction", signed, observed / "output"],
                   timeout=60, check=True, capture_output=True)
    inputs = {}
    for kind in ("event", "http"):
        scratch = outside / ("inspect-" + kind)
        paths.new_directory(scratch)
        probe = decode(encode(node).replace(str(layout.data).encode(), str(scratch).encode()))
        probe["supplyChain"] = {"mode": "enforced", "policyFile": str(signed / "policy.json")}
        hosts = draft.inspect(current, "inspect-configured-" + kind + "-effects", probe)
        filename = outside / (kind + ".json")
        paths.write_new(filename, encode(hosts))
        inputs[kind] = compact_effects.inspect(filename, draft.source, kind)
    deployment = {"schemaVersion": transaction_profile.DRAFT_PROFILE, "draftId": "alice",
                  "policies": profile["policies"], "httpProfile": inputs["http"][2],
                  "eventProfile": inputs["event"][2]}
    require(profile["idempotencyProfile"] == deployment["eventProfile"], "stale event profile")
    desc = project.validate({**desc, "transactionProfile": deployment})
    app = draft.source / "app"
    for name, raw in transaction_profile.inputs(desc, paths.read(app, "capsule-project.json"),
            paths.read(app, "transaction-binding.json"), draft=paths.read(app, "order-draft-source.json"),
            initializing=True).items():
        if name == "order-draft-source.json":
            (app / name).unlink()
        paths.write_new(app / name, raw)
    state.atomic(draft.source, "latent.project.json", desc)
    result = draft.compile(draft.source, "draftBuildNs")
    draft.measurements["buildKey"] = result["buildKey"]
    draft.call("prepare-test", consent=True, admission="signed-fixture")
    draft.call("install", prepareStateRoots=True)
    return layout, current, endpoint, inputs
