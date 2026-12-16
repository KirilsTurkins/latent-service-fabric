"""Read the costs of actual stopped-node recovery work from a checked campaign."""
from __future__ import annotations

import re

from tools.java_transaction_qualification import recovery
from tools.java_transaction_qualification.inputs import decode, digest, require

# Repeated operations are separate cold processes. A refused stage must not
# enter the successful migration timing or appear to have modified the store.
MIGRATION = """inspect-namespace snapshot inspect-snapshot stage-migration inspect-migration
    complete-migration inspect-namespace inspect-migration snapshot inspect-snapshot resume-migration"""
ACTIONS = {
    "terminal": (MIGRATION + " inspect-restore restore inspect-namespace review resume-restored-migration").split(),
    "migration": MIGRATION.replace("stage-migration", "refused refused stage-migration").split(),
    "pending": """inspect-namespace snapshot resume inspect-restore restore inspect-namespace
        inspect-close-effects close-effects close-effects review inspect-namespace resume""".split(),
}
COUNTERS = {"userMicros", "systemMicros", "inputBlocks", "outputBlocks", "minorFaults", "majorFaults"}


def count(value):
    require(type(value) is int and 0 <= value < 2**64, "invalid-recovery-measurement")
    return value


def wire_count(value):
    # The installed control interface uses decimal text for full-width u64s.
    require(isinstance(value, str) and re.fullmatch("0|[1-9][0-9]{0,19}", value),
            "invalid-wire-recovery-count")
    return count(int(value))


def sample(expected, files):
    process = decode(files["-process.json"])
    interval = process["recoveryInterval"]
    waited = interval["waitedChildren"]
    require(process["reaped"] is True and count(process["exitStatus"]) == 0
            and process["stdout"]["digest"] == digest(files[".stdout"])
            and count(process["stdout"]["bytes"]) == len(files[".stdout"])
            and count(interval["wallNs"]) > 0 and waited.keys() == COUNTERS, "incomplete-recovery-process")
    value = recovery.report(files[".stdout"])
    retired = value["retirement"]
    require(retired and retired["clean"] and retired["physicallyRetired"] and value["catalogsRetired"]
            and retired["liveWorkers"] == retired["acceptedJobs"] == 0 and count(retired["threadsJoined"]) > 0,
            "unfinished-recovery-process")
    action = decode(files[".input"])["request"]["action"]
    result = value["result"]
    refused = expected == "refused"
    require(action == ("stage-migration" if refused else expected)
            and value["operationSucceeded"] is not refused, "recovery-schedule-changed")
    row = {"action": action, "succeeded": not refused, "wallNs": interval["wallNs"],
           "waitedChildren": {key: count(waited[key]) for key in sorted(COUNTERS)},
           "threadsJoined": retired["threadsJoined"]}
    if refused:
        return row
    require(result["action"] == action and result.get("resourcePhysicallyRetired", True) is True,
            "recovery-outcome-mismatch")
    if action == "inspect-namespace":
        row["storeBytes"] = count(result["storeCapacity"]["observedFileBytes"])
    if action in ("snapshot", "inspect-snapshot", "restore"):
        archive = result["snapshotDigest"]
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", archive), "recovery-archive-identity")
        row["snapshotDigest"] = archive
        if action == "restore":
            require(result["pausedForReconciliation"] is True, "restore-must-be-paused")
            row["importedRows"] = wire_count(result["importedRows"])
        else:
            row.update(archiveBytes=wire_count(result["fileBytes"]), rows=count(result["manifest"]["rows"]),
                       logicalBytes=count(result["manifest"]["logical_bytes"]))
    return row


class Intervals:
    """Consume only verified bytes, without reopening files or exporting request contents."""
    def __init__(self):
        self.files = {}

    def observe(self, name, raw):
        match = re.fullmatch(r"native-recovery-([0-9]{2})(\.input|\.stdout|-process\.json)", name)
        if match:
            ordinal = int(match[1])
            require(1 <= ordinal <= 16, "recovery-process-count")
            self.files.setdefault(ordinal, {})[match[2]] = raw

    def summary(self, name):
        schedule = ACTIONS[name]
        # Previous campaigns did not time these calls. Never substitute zero.
        timed = {i for i, item in self.files.items() if "recoveryInterval" in decode(item["-process.json"])}
        if not timed:
            return None
        require(self.files.keys() == timed == set(range(1, len(schedule) + 1)), "incomplete-recovery-schedule")
        rows = [sample(action, self.files[i]) for i, action in enumerate(schedule, 1)]
        original = None
        for row in rows:
            if row["action"] == "snapshot":
                original = row
            elif row["action"] in ("restore", "inspect-snapshot"):
                require(row["snapshotDigest"] == original["snapshotDigest"], "recovery-snapshot-changed")
                if row["action"] == "inspect-snapshot":
                    require(all(row[k] == original[k] for k in ("archiveBytes", "rows", "logicalBytes")),
                            "inconsistent-archive-measurements")
        return {"scope": "stopped-node-process-including-launch-and-retirement", "actions": rows}
