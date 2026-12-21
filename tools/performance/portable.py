"""First authenticated call on a stopped, signed developer greeting installation."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

from . import campaign, installed, machine, product as runtime
from .plan import PLAN, RPC, assignment, fingerprint, signature
from .score import require
from tools import run_optimization_benchmarks as harness

METRICS = ("first_response_us",)
GUESTS = PLAN["portable_guests"]


def greeting(language):
    if language not in GUESTS:
        raise ValueError("unplanned guest")
    return {**RPC["echo"], "tenant": "examples", "services": ["examples/hello-" + language],
            "contract": "examples:greeting/api@1.0.0", "function": "greet", "payload": ["World"],
            "budget_millis": 5000, "cpu_fuel": 2_000_000_000, "warmup_attempts": 0, "measured_attempts": 1}


def empty(inventory):
    cache = inventory["cacheSummary"]
    return (cache["available"] and not inventory["cacheEntries"]
            and int(cache["maximumConcurrentPreparations"]) == 1
            and all(int(cache[k]) == 0 for k in ("entries", "hits", "misses", "preparing", "compiledImageBytes")))


def invoke(server, client, plan, index):
    fixture = server.fixture
    directory = fixture.path / f"call-{index}"
    identity = f"greeting-{index}"
    token = installed.read(fixture.path / "operator.json")["profiles"][0]["token"]
    before = machine.sample(server.owner, server.group)
    harness.batch({"id": "greeting", "client_plan": plan}, identity, "lsf", "http://" + fixture.settings["bind"],
                  server.owner, client, directory, fixture.path, credential=token)
    usage = machine.delta(before, machine.sample(server.owner, server.group))
    attempt = json.loads((directory / "client/attempts.jsonl").read_bytes())
    ready = json.loads((directory / "client/readiness.json").read_bytes())
    require(attempt["semantic_match"] and attempt["outcome"] == "success" and attempt["rpc_received"]
            and attempt["activation_id"] == identity + "-measured-0"
            and attempt["service"] == plan["services"][0]
            and attempt["response"]["release_digest"] == fixture.deployed["componentDigest"],
            "incorrect first response")
    latency = int(attempt["completed_nanos"]) - int(attempt["dispatch_nanos"])
    require(0 < latency <= plan["budget_millis"] * 10**6 and int(attempt["overshoot_nanos"]) == 0,
            "late or missing reply")
    return {"latency_ns": latency, "connect_ns": int(ready["connect_nanos"]), "server": usage}


def sample(folder, source, node, control, client, language, cpus, client_cpus, *, diagnostic=None, engine=None):
    plan = greeting(language)
    fixture = installed.clone(source, folder)
    require(fixture.settings["engine"] == {"javaGuest": language == "java"}
            and len(fixture.settings["cells"]) == 1 and fixture.settings["cells"][0]["capacity"] == 1,
            "use the stopped greeting's standard cell and portable engine")
    runtime.select(fixture, engine)
    with installed.serve(node, control, fixture, enforce=True, cpus=cpus, client_cpus=client_cpus,
                         diagnostic=diagnostic) as server:
        return pair(server, client, plan, language, 0)


def pair(server, client, plan, language, index):
    fixture = server.fixture
    require(empty(server.inventory), "nonempty application cache")
    cold = invoke(server, client, plan, index)
    warm = invoke(server, client, plan, index + 1)
    deployment = fixture.deployed
    status = installed.call(server.control, fixture, ["release", "lifecycle",
                            "--publication", deployment["publication"]])["status"]
    require(status["eligibility"] == "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE"
            and status["record"]["componentDigest"] == deployment["componentDigest"],
            "ineligible release")
    inventory = installed.call(server.control, fixture, ["node", "get", fixture.settings["nodeId"]])["inventory"]
    cache = inventory["cacheSummary"]
    require(int(cache["misses"]) == 1 and int(cache["entries"]) == 1 and int(cache["hits"]) >= 1
            and int(cache["preparing"]) == 0 and not int(inventory["quotas"]["usage"]["activeActivations"])
            and all(not (row["active"] or row["queueDepth"] or row["quarantined"])
                    for row in inventory["cellCapacity"]), "unexpected compilation or incomplete drain")
    return {"language": language, "startup_ns": server.startup_ns, "first": cold, "prepared": warm,
            "cache": cache, "workload": fingerprint([fixture.identity, plan]),
            "component": deployment["componentDigest"]}


def trials(args, inputs):
    home = args.output.parent
    host, cpus, client = campaign.environment(home, True)
    inputs.update(host=host, trials=[])
    control = args.reference / "target/release/latent"
    for pair in range(args.pairs):
        for language in GUESTS:
            source = getattr(args, language).absolute()
            for side in assignment(pair):
                binary = runtime.directory(args, side) / "latentd"
                with tempfile.TemporaryDirectory(dir=home) as dirname:
                    row = sample(Path(dirname), source, binary, control, args.driver, language, cpus, client,
                                 engine=runtime.configuration(inputs[side]))
                inputs["trials"].append({"pair": pair, "side": side, **row})
                campaign.checkpoint(args.output, inputs)
                print(language, pair, side, row["first"]["latency_ns"] / 1000, "us", flush=True)


def observations(data):
    require(data["mode"] == "portable" and data["complete"] and data["plan"] == signature(), "incomplete run")
    groups = {}
    for trial in data["trials"]:
        pair, side, case = trial["pair"], trial["side"], trial["language"]
        arms = groups.setdefault((case, pair), {})
        require(len(arms) < 2 and side == assignment(pair)[len(arms)], "wrong arm order")
        product, result = data[side], trial["first"]
        arms[side] = {"value": result["latency_ns"] / 1000, "profile": product["profile"],
                      "commit": product["commit"], "plan": data["plan"], "machine": fingerprint(data["host"]),
                      "workload": trial["workload"], "limits": fingerprint([PLAN["portable"], greeting(case)]),
                      "product": fingerprint(product), "driver": fingerprint(data["driver"]),
                      "resolution": .001, "valid": True, "cpu_ns_per_result": result["server"]["cpu_ns"],
                      "peak_charged_bytes": result["server"]["peak_charged_bytes"]}
    return [{"case": case, "host": "linux", "metric": METRICS[0], "unit": "us", "pair": index,
             "order": list(assignment(index)), **sides} for (case, index), sides in groups.items()]
