"""Render independent Angular publications with the same component on one node."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time

from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import read_json, require, write_json
from tools.phase2_operator_scenario import connect, stop
from tools import phase3_web_scenario as web
from tools.run_angular_t1_workflow import QualificationClient
from . import installed
from .plan import file_id
from .windows import distribution

# The normal Angular qualification still uses its single-tenant policy and
# rejects the foreign origin. Only this disposable node admits both.
SCOPES = ((web.TENANT, "workflow-operator", "alice.angular.test", "Alice&lt;unsafe&gt;"),
          ("foreign", "foreign-operator", "foreign.angular.test", "Foreign"))


def install(client, path, record, profile, scope):
    tenant, operator, host, _ = scope
    client.config = profile
    signed = web.publish(client, path, "angular", tenant=tenant, operator=operator)
    publication = signed["publication"]["id"]
    web.prepare(client, publication, 1)
    route = "angular-" + tenant
    deployment = web.deploy(client, record, publication, "deploy-" + tenant, name=route, tenant=tenant)
    rendered = web.invoke(client, record, publication, "check-" + tenant, route=route, operator=operator)
    web.trigger(client, record, publication, deployment, rendered["revision"], host, tenant=tenant, route=route)
    return publication


def check_page(html, record, publications, index):
    require("ngh=" in html and SCOPES[index][3] in html and SCOPES[1 - index][3] not in html
            and publications[1 - index] not in html and "lsf-private-server-fixture-234" not in html,
            "wrong renderer state")
    web.selected_client_asset(record, publications[index], html)


def alternate(client, node, record, publications):
    def render(index):
        start = time.monotonic_ns()
        body, _ = web.http_response(client, node, SCOPES[index][2])
        elapsed = time.monotonic_ns() - start
        check_page(body.decode("utf-8"), record, publications, index)
        return elapsed, len(body)

    first = [render(index) for index in (0, 1)]
    serial = [[], []]
    paired = [[], []]
    sizes = [[size] for _, size in first]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for iteration in range(12):
            order = (0, 1) if iteration % 2 == 0 else (1, 0)
            for index in order:
                elapsed, size = render(index)
                serial[index].append(elapsed)
                sizes[index].append(size)
            concurrent = [(index, pool.submit(render, index)) for index in order]
            for index, observed in concurrent:
                elapsed, size = observed.result()
                paired[index].append(elapsed)
                sizes[index].append(size)
    return [{"tenant": scope[0], "publication": publications[index], "responses": len(sizes[index]),
             "first_http_us": first[index][0] / 1000, "html_bytes": sum(sizes[index]),
             "sequential_us": distribution(serial[index]), "concurrent_us": distribution(paired[index])}
            for index, scope in enumerate(SCOPES)]


def compare(args):
    _, records = web.fixture_metadata(args.fixture)
    record = records["angular"]
    with owned_cancellation() as cancellation, tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        root = Path(temp)
        for directory in ("client", "node"):
            (root / directory).mkdir(mode=0o700)
        policy = read_json(args.fixture / "policy.json")
        require(policy["tenants"] == [{"tenant": web.TENANT, "publishers": ["angular-publisher"]}],
                "expected the signed Angular test fixture")
        policy["tenants"].insert(0, {"tenant": "foreign", "publishers": ["angular-publisher"]})
        write_json(root / "policy.json", policy)
        client = QualificationClient(args.bin / "latent", root / "client", cancellation, time.monotonic() + 720)
        config, _ = web.configure_angular_node(client, root / "node", root, args.bin / "latent-aot-compiler")
        node = connect(client, args.bin / "latentd", root / "node", config, web.TENANT, 1, startup_timeout=90)
        try:
            operator = web.client_profile(client, 1)
            profiles = (client.config, web.foreign_profile(client, operator))
            publications = [install(client, args.fixture, record, profile, scope)
                            for profile, scope in zip(profiles, SCOPES)]
            require(publications[0] != publications[1], "publication identity was shared")
            for index, profile in enumerate(profiles):
                client.config = profile
                hidden = client.call("web", "get", "--publication", publications[1 - index], codes=(4, 6))
                require(hidden["category"] != "success", "foreign selection")
            client.config = profiles[0]
            results = alternate(client, node, record, publications)
            after = web.idle_inventory(client)
            stop(client, node)
        finally:
            client.node = None
            node.close()
    return dict(binary=file_id(args.bin / "latentd"), component=record["componentDigest"],
                scopes=results, after=after, shutdown=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("fixture", "bin", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    require(all(path.is_absolute() for path in vars(args).values()), "supply absolute paths")
    installed.write(args.output, compare(args))


if __name__ == "__main__":
    main()
