"""Closed application, authority and physical-reclamation acceptance cases."""
from __future__ import annotations

import json
import time

from tools.phase2_operator_process import require, read_json
from tools.rust_capsule_node import (assert_value, call, deploy, finish_call, grant_http,
                                    provider_idle, sample, start_call)

TUTORIAL_CASES = {
    "greeting": ("greet", [(["Ada"], [{"ok": "Hello, Ada!"}], 0),
        ([" Grüße "], [{"ok": "Hello, Grüße!"}], 0), ([" "], [{"err": "Please enter a name."}], 3)]),
    "word-count": ("count", [(["one\t two\nthree"], [{"ok": 3}], 0),
        (["Grüße aus Berlin"], [{"ok": 3}], 0), (["x" * 4097], [{"err": "Use text of at most 4096 bytes."}], 3)]),
    "shipping": ("quote", [([2, False], [{"ok": 650}], 0), ([100, True], [{"ok": 8700}], 0),
        ([0, True], [{"err": "Choose between 1 and 100 items."}], 3)]),
}

# This infinite loop proves request-fuel exhaustion. Keep its request below
# the package ceiling so a busy runner's one-second wall deadline does not
# win before the intended fuel limit; all other recovery calls keep their budget.
RUST_FAULT_FUEL = 1_000_000


def go_greeting_boundaries(client, target, result):
    """Match the remaining helper table rows without changing cross-language counts."""
    limit = '\u00e9' * 50
    cases = [('', 'err', 'Please enter a name.'), ('\t\u2003\n', 'err', 'Please enter a name.'),
             ('\u2003' + limit + '\t', 'ok', 'Hello, ' + limit + '!'),
             (limit + 'a', 'err', 'Use a name of at most 100 bytes.')]
    result['goGreetingBoundaries'] = []
    for ordinal, (argument, arm, value) in enumerate(cases):
        row = call(client, target, 'greeting', 'greet', [argument], f'go-greeting-edge-{ordinal}')
        assert_value(client, row, [{arm: value}], 0 if arm == 'ok' else 3)
        result['goGreetingBoundaries'].append(row)


def tutorials(client, targets, result):
    for template, (function, cases) in TUTORIAL_CASES.items():
        for ordinal, (arguments, expected, code) in enumerate(cases):
            row = call(client, targets[template], template, function, arguments, f"authoring-{template}-{ordinal}")
            result["invocations"].append(row)
            assert_value(client, row, expected, code)
        # A byte-identical request must use a fresh activation even when the
        # shared compiled image is warm; record cold and warm timings separately.
        first = cases[0]
        row = call(client, targets[template], template, function, first[0], f"authoring-{template}-warm")
        result["invocations"].append(row)
        assert_value(client, row, first[1])
    if result.get("language") == "go":
        go_greeting_boundaries(client, targets["greeting"], result)


def faults(client, target, probe, result, population, *, language="rust"):
    rust_baselines = []
    for ordinal, which in enumerate((0, 1, 0, 2, 0, 3, 0)):
        selected = target
        baseline_revision = None
        if language == "rust" and which == 3:
            ceiling = target["budget"]["cpuFuel"]
            require(type(ceiling) is int and ceiling > 0, "authoring-fuel-budget")
            selected = {**target, "budget": {**target["budget"], "cpuFuel": min(ceiling, RUST_FAULT_FUEL)}}
            require(len(rust_baselines) == 3, "authoring-fuel-baseline")
            for baseline in rust_baselines:
                data = baseline["response"]["data"]
                revision = data.get("resolvedRevision")
                fuel = data["consumption"]["cpuFuel"]
                require(baseline["processReaped"] is True and type(revision) is dict
                        and all(type(revision.get(key)) is str and revision[key]
                                for key in ("publicationId", "releaseDigest", "revisionId"))
                        and (type(fuel) is int or type(fuel) is str and fuel.isascii() and fuel.isdecimal())
                        and 0 < int(fuel) <= selected["budget"]["cpuFuel"] // 100,
                        "authoring-fuel-baseline")
                if baseline_revision is None:
                    baseline_revision = revision
                require(revision == baseline_revision, "authoring-fuel-baseline")
        row = call(client, selected, "recovery", "run", [which], f"authoring-fault-{ordinal}")
        result["invocations"].append(row)
        if which == 0:
            assert_value(client, row, [1])
            if language == "rust" and ordinal < 5:
                rust_baselines.append(row)
        else:
            require(row["exitCode"] == 4 and row["response"]["category"] == "platform-failure"
                    and row["response"]["outcomeKnown"], "authoring-fault-not-observed")
            code = row["response"]["error"]["code"]
            # A Java managed-heap OutOfMemoryError is an uncaught language
            # exception, not a host ResourceLimiter rejection. Test both.
            expected = "guest-trap" if which == 1 or language == "java" and which == 2 else "resource-exhausted"
            require(code == expected, "authoring-fault-classification")
            if language == "rust" and which == 3:
                details = row["response"]["error"].get("details")
                require(row["processReaped"] and row["response"]["data"]["terminalState"] == "resource_exhausted"
                        and row["response"]["data"].get("resolvedRevision") == baseline_revision
                        and type(details) is list
                        and {"kind": "activation.fuel-exhausted", "fields": {"dimension": "cpu-fuel"}} in details
                        and int(row["response"]["data"]["consumption"]["cpuFuel"]) == selected["budget"]["cpuFuel"],
                        "authoring-fuel-exhaustion-evidence")
        require(int(row["response"]["data"]["consumption"]["peakMemoryBytes"]) <= target["budget"]["memoryBytes"],
                "authoring-guest-memory-bound")
        result["samples"].append(sample(client, probe, "after-fault-" + str(which), population))
    if language == "java":
        row = call(client, target, "recovery", "run", [0], "authoring-host-memory", memory=4 * 1024 * 1024)
        result["invocations"].append(row)
        require(row["exitCode"] == 4 and row["response"]["category"] == "platform-failure"
                and row["response"]["outcomeKnown"] and row["response"]["error"]["code"] == "resource-exhausted",
                "authoring-aggregate-memory-exhaustion")
        require(int(row["response"]["data"]["consumption"]["peakMemoryBytes"]) <= 4 * 1024 * 1024,
                "authoring-aggregate-memory-bound")
        result["samples"].append(sample(client, probe, "after-host-memory", population))
        row = call(client, target, "recovery", "run", [0], "authoring-after-host-memory")
        result["invocations"].append(row)
        assert_value(client, row, [1])
        result["samples"].append(sample(client, probe, "after-host-memory-fresh", population))


def mode(control, selected):
    temporary = control / "mode.pending"
    temporary.write_text(selected, encoding="ascii")
    temporary.replace(control / "mode")


def rendezvous(client, control, name):
    deadline = min(client.deadline, time.monotonic() + 3)
    while not (control / name).exists():
        client.cancellation.check()
        client.node.drain()
        require(time.monotonic() < deadline, "authoring-provider-rendezvous")
        time.sleep(0.005)
    require((control / name).read_bytes() == b"observed\n", "authoring-provider-marker")


def http_cases(client, node, fixture, target, publication, port, control, probe, result, population):
    target = grant_http(client, node, fixture, publication, target, port)
    allowed = f"http://localhost:{port}/allowed"
    denied = f"http://localhost:{port}/denied"
    for ordinal, url in enumerate((allowed, denied, allowed)):
        row = call(client, target, "http-status", "check", [url], f"authoring-http-{ordinal}")
        result["invocations"].append(row)
        assert_value(client, row, [{"err": {"case": "permission-denied"}}] if ordinal == 1 else [{"ok": 201}],
                     3 if ordinal == 1 else 0)
        result["providerIdle"].append(provider_idle(client))
    # NativeAOT can spend over 100 ms dispatching a warm call. Its one-second
    # test deadline stays below the peer's three-second physical-close limit.
    deadline_millis = min(target["budget"]["wallTimeLimitMillis"], 1000 if result["language"] == "dotnet" else 100)
    for kind in ("deadline", "cancel", "disconnect"):
        selected = "hold-" + kind
        mode(control, selected)
        process = start_call(client, target, "http-status", "check", [allowed], "authoring-" + kind,
                             wall=deadline_millis if kind == "deadline" else None)
        try:
            rendezvous(client, control, "started-" + selected)
            if kind != "deadline":
                result["samples"].append(sample(client, probe, "active-" + kind, population, active=True))
            if kind == "cancel":
                result["cancellation"] = client.call("activation", "cancel", "authoring-cancel", "--reason", "Rust authoring acceptance")
                require(result["cancellation"]["outcomeKnown"] and result["cancellation"]["data"]["disposition"] == "accepted",
                        "authoring-cancel-not-accepted")
            if kind == "disconnect":
                process.close()
            else:
                row = finish_call(client, process)
                result["invocations"].append(row)
                require(row["exitCode"] == 4 and row["response"]["error"]["code"] ==
                        ("deadline-exceeded" if kind == "deadline" else "cancelled"), "authoring-interruption-kind")
            rendezvous(client, control, "closed-" + selected)
            result["samples"].append(sample(client, probe, "after-" + kind, population))
            result["providerIdle"].append(provider_idle(client))
        finally:
            process.close()
        mode(control, "reply")
        row = call(client, target, "http-status", "check", [allowed], "authoring-after-" + kind)
        result["invocations"].append(row)
        assert_value(client, row, [{"ok": 201}])
    return target


def population(client, fixture, targets, publications, probe, result):
    names = [target["name"] for target in targets.values()]
    previous = 0
    for count in (0, 4, 12):
        for ordinal in range(previous, count):
            name = f"dormant-{ordinal:02}"
            deploy(client, fixture / "my-greeting/deployment.json", publications["greeting"], name=name)
            names.append(name)
        previous = count
        for _ in range(3):
            result["samples"].append(sample(client, probe, "dormant", len(names)))
    rows = [row["os"]["metrics"] for row in result["samples"] if row["phase"] == "dormant"]
    require(all(row["processes"] == 1 and row["listeners"] == 1 and row["udpSockets"] == 0 for row in rows),
            "authoring-dormant-process-or-listener")
    # Warming of the node's shared bounded pool is not per-service residency.
    # Compare the two added populations, after the first deployment/control work.
    require(max(row["threads"] for row in rows[-3:]) <= max(row["threads"] for row in rows[-6:-3]),
            "authoring-dormant-thread-growth")
    result["dormantCounts"] = [5, 9, 17]
    return names


def stop_peer(peer):
    peer.stop()
    lines = bytes(peer.buffers[0]).splitlines()
    require(len(lines) == 1, "authoring-peer-shutdown")
    counts = json.loads(lines[0])
    require(set(counts) == {"requests", "authorized", "unexpected", "holds", "closedHolds"}
            and all(type(value) is int and 0 <= value <= 32 for value in counts.values())
            and counts["requests"] == counts["authorized"] and counts["unexpected"] == 0
            and counts["holds"] == counts["closedHolds"] == 3, "authoring-peer-reclamation")
    require(peer.closed and peer.owner.finished and peer.owner.process.returncode == 0, "authoring-peer-not-reaped")
    return counts
