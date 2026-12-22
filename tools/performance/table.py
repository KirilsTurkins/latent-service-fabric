"""Render the existing paired decision without recomputing or rounding its tests."""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from .plan import RATES

METRICS = {
    "warm_p99_us": ("Warm p99", "ms", 1000),
    "useful_per_second": ("Capacity", "/s", 1),
    "first_response_us": ("First call", "ms", 1000),
    "unique_commits_per_second": ("Commits", "/s", 1),
    "fresh_query_p99_us": ("Fresh read p99", "ms", 1000),
    "unchanged_ms": ("Unchanged", "s", 1000),
    "edit_ms": ("Edit", "s", 1000),
}
NAMES = {"dotnet": "C#", "c": "C", "rust": "Rust", "java": "Java", "go": "Go", "typescript": "TypeScript",
         "echo": "Echo", "http": "HTTP", "transform": "Transform", "counter": "Counter", "mixed": "Mixed"}
SIDES = ("reference", "candidate")


def ratio(result):
    low, high = result["sensitivity"]
    return f"{result['ratio']:.3f} [{low:.3f}, {high:.3f}]"


def arm_pair(render):
    return " → ".join(render(side) for side in SIDES)


def context(arms, key):
    if all("window" in arm for arm in arms):
        totals = f"{sum(a['window']['useful'] for a in arms)}/{sum(a['window']['offers'] for a in arms)}"
        quantiles = "/".join(f"{median(a['window']['us'][q] for a in arms) / 1000:.2f}"
                             for q in ("p50", "p95", "p99"))
        return totals, quantiles
    if key in ("first_response_us", "unchanged_ms", "edit_ms"):
        first = "—"
        if key == "unchanged_ms" and all(arm.get("initial_ms") for arm in arms):
            first = f"first {median(arm['initial_ms'] for arm in arms) / 1000:.2f} s"
        return f"{len(arms)}/{len(arms)}", first
    return "—", "—"


def render(data, result):
    index = defaultdict(list)
    for row in data["rows"]:
        index[row["host"], row["metric"], row["case"]].append(row)
    lines = [f"**{result['decision']}** · `{result['candidate']}` · {result['pairs']} pairs per case",
             "", "Values run from beta.1 to candidate. Ratios divide candidate by beta.1.",
             "Brackets show sensitivity to leaving out one pair. Lower is better for time, higher for rates.",
             "CPU and peak memory use matched work. Capacity rows reuse the fixed-load cost control.", ""]
    rows = []
    for group in result["metrics"]:
        key, host = group["metric"], group["host"]
        title, unit, scale = METRICS[key]
        system = "Linux" if host == "linux" else "WSL2"
        direction = "≥" if key in RATES else "≤"
        lines.append(f"- {system} {title} · {ratio(group)} · target {direction} {group['target']:.2f} · "
                     f"**{group['status']}**")
        for case, values in group["cases"].items():
            pairs = index[host, key, case]
            samples = {side: [r[side] for r in pairs] for side in SIDES}
            extra = {side: context(samples[side], key) for side in SIDES}
            primary = arm_pair(lambda side: f"{values[side] / scale:.3f}")
            cpu = arm_pair(lambda side: f"{median(a['cpu_ns_per_result'] for a in samples[side]) / 1e6:.3f}")
            peak = arm_pair(lambda side: f"{median(a['peak_charged_bytes'] for a in samples[side]) / 2**20:.1f}")
            details = [arm_pair(lambda side: extra[side][i]) if extra["reference"][i] != "—" else "—"
                       for i in range(2)]
            cells = (f"{system} {NAMES[case]}", title, primary + " " + unit, ratio(values["value"]),
                     *details, cpu, peak)
            rows.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "| Case | Measure | Medians | Ratio | Useful | p50/p95/p99 ms or first run | CPU ms/result | Peak MiB |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |", *rows])
    return "\n".join(lines)
