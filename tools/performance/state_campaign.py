"""Paired, restart-checked measurements on a signed installed counter."""
from __future__ import annotations

from pathlib import Path
import tempfile

from . import campaign, counter
from .plan import assignment, file_id, fingerprint, LOAD, ROOT, signature
from .score import require, UNITS
from .state import STATE, SEARCH, MIXED_RATE, Trial

METRICS = ("unique_commits_per_second", "fresh_query_p99_us")


def measured(data, side, row, sample, value):
    product = data[side]
    matched = row["fixed" if sample["mode"] == "commands" else "mixed"]
    window = sample if sample["mode"] == "commands" else sample["by_operation"]["query"]
    return {"value": value, "profile": product["profile"], "commit": product["commit"],
            "plan": data["plan"], "machine": fingerprint(data["host"]),
            "workload": sample["workload"], "limits": fingerprint([STATE, MIXED_RATE, SEARCH]),
            "product": fingerprint(product), "driver": fingerprint([data["driver"], data["fixture"]]),
            "resolution": .001, "valid": True, "offers": sample["offers"],
            "status": row["commands"]["status"],
            "window": {"offers": window["offers"], "useful": window["outcomes"]["success"],
                       "us": window["all_offers_us"]},
            "cpu_ns_per_result": matched["server"]["cpu_ns"] / matched["useful"],
            "peak_charged_bytes": matched["server"]["peak_charged_bytes"]}


def checked(sample, mode, count, rate):
    require(sample["mode"] == mode and sample["offers"] == count and sample["scheduled_per_second"] == rate
            and sample["stable"] and not sample["limits"] and sample["useful"] == sample["outcomes"]["success"]
            and sample["useful"] / count >= LOAD["minimum_useful_fraction"]
            and sum(sample["outcomes"].values()) == count and not set(sample["outcomes"]) - {"success", "conflict"}
            and sample["sender_lag_us"]["p99"] <= LOAD["max_sender_p99_us"]
            and sample["elapsed_ns"] == (10**9 // rate) * count + sample["drain_ns"]
            and sample["goodput"] == sample["useful"] * 10**9 / sample["elapsed_ns"]
            and sample["file_bytes"] <= STATE["maximum_file_bytes"], "invalid counter window")
    audit = sample["audit"]
    writes = sample["by_operation"]["update"]["outcomes"]["success"] + STATE["warmup"]
    require(writes == sample["namespace"]["commandCount"] == audit["lookups"] == sum(audit["values"])
            and audit["fresh_checks"] == STATE["entities"] == len(audit["values"])
            and sample["namespace"]["generation"] == 2 * writes + 1 and not sample["namespace"]["pendingEffectCount"]
            and writes + audit["absent"] == STATE["warmup"] + (count if mode == "commands" else count // 4),
            "counter history mismatch")


def observations(data):
    require(data["mode"] == "state" and data["complete"] and data["plan"] == signature(), "incomplete state run")
    groups = {}
    for trial in data["trials"]:
        pair, side = trial["pair"], trial["side"]
        search = trial["commands"]
        rate = search["stable_rate"]
        require(search["status"] == "bracketed", "unbounded command capacity")
        tests = {t["scheduled_per_second"]: t for t in search["trials"]}
        require(len(tests) == len(search["trials"]), "duplicate rate probe")
        step = max(1, int(rate * LOAD["rate_step_fraction"]))
        require(tests[rate]["stable"] and tests[rate - step]["stable"]
                and any(rate < r <= rate + step and "sender-lag" not in t["limits"] for r, t in tests.items())
                and not any(r > rate and t["stable"] for r, t in tests.items()), "unstable rate boundary")
        commands, mixed = search["verified"], trial["mixed"]
        checked(commands, "commands", STATE["command_window"], rate)
        checked(mixed, "mixed", STATE["mix_window"], MIXED_RATE)
        fixed = trial["fixed"]
        require(fixed["mode"] == "commands" and fixed["workload"] == commands["workload"]
                and fixed["offers"] == fixed["useful"] == STATE["command_window"]
                and fixed["scheduled_per_second"] == MIXED_RATE and fixed["stable"] and not fixed["limits"],
                "incomplete resource control")
        query = mixed["by_operation"]["query"]
        require(query["offers"] == STATE["mix_window"] * 3 // 4, "wrong read fraction")
        for case, metric, sample, value in (
                ("counter", METRICS[0], commands, commands["goodput"]),
                ("mixed", METRICS[1], mixed, query["all_offers_us"]["p99"])):
            arms = groups.setdefault((case, metric, pair), {})
            require(len(arms) < 2 and side == assignment(pair)[len(arms)], "wrong arm order")
            arms[side] = measured(data, side, trial, sample, value)
    return [{"case": case, "host": "linux", "metric": metric, "unit": UNITS[metric], "pair": index,
             "order": list(assignment(index)), **sides} for (case, metric, index), sides in groups.items()]


def trials(args, inputs):
    home = args.output.parent
    host, cpus, client = campaign.environment(home, True)
    driver = args.driver.with_name("optimization-state")
    helper = ROOT / "tools/native-fixture/target/release/latent-native-vm-fixture"
    control = args.reference / "target/release/latent"
    with tempfile.TemporaryDirectory(dir=home) as dirname:
        folder = Path(dirname)
        package = counter.build(folder / "build", ROOT / "target/release/examples/capsule_contracts")
        release = args.installation.resolve(strict=True)
        inputs.update(host=host, trials=[], fixture={"component": file_id(package / "component.wasm"),
            "helper": file_id(helper), "installer": file_id(release / "bin/latentd"),
            "mixed_rate": MIXED_RATE, "search": SEARCH})
        for pair in campaign.repeated_pairs(args, inputs):
            # The signed test input has a one-hour lifetime. Give each
            # complete pair its own signature over the same package and
            # publication before starting any timers in either arm.
            with tempfile.TemporaryDirectory(dir=folder) as scope:
                source = counter.setup(Path(scope), release, package, helper)
                for side in assignment(pair):
                    from . import product
                    binary = product.directory(args, side) / "latentd"
                    trial = Trial(source, folder, binary, control, driver, cpus=cpus, client_cpus=client,
                                  engine=product.configuration(inputs[side]))
                    if side not in inputs.get("diagnostics", {}):
                        inputs.setdefault("diagnostics", {})[side] = {
                            "recovery": trial.recovery(), "contention": [trial.contention(n) for n in (3, 7)],
                            "hot": trial.sample("hot", 320, 120),
                            "read_only": trial.sample("read-only", 512, 100, audit=True)}
                    commands = trial.commands()
                    mixed = trial.mixed()
                    fixed = trial.sample("commands", STATE["command_window"], MIXED_RATE)
                    inputs["trials"].append({"pair": pair, "side": side, "commands": commands, "mixed": mixed,
                                             "fixed": fixed})
                    campaign.checkpoint(args.output, inputs)
                    print(pair, side, commands["status"], commands["stable_rate"], mixed["limits"],
                          mixed["by_operation"]["query"]["all_offers_us"]["p99"], flush=True)
