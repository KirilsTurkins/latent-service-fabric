"""Application-role commands and queries against a signed Order Draft."""
from __future__ import annotations

import base64
import time

from tools import dev_packaged_transaction_operator as ops
from tools.dev_workflow import helper, paths, state, transaction_profile
from tools.dev_workflow.client import successful
from tools.dev_workflow.common import decode, encode, require


def application(draft):
    cli, _ = helper.client(draft.root)
    return transaction_profile.application_client(draft.root, cli, original=ops.USER)[0]


def scenario(draft, name, *, permit=False, withheld=False):
    start = time.monotonic_ns()
    outcome = draft.call("test", environment="node", selection=["order-draft-" + name],
                         allowTransactionCommands=permit)
    row, = outcome["results"]
    if withheld:
        require(row["status"] == "unsupported" and "transactional-command" in row["missing"]
                and not row.get("transactionCommand") and not row.get("activationId")
                and not row.get("category"), "command ran without operator opt-in")
    else:
        require(outcome["passed"] and row["status"] == "passed", "draft application scenario failed")
    draft.measurements[name + "ScenarioNs"] = time.monotonic_ns() - start
    return row


class Client:
    def __init__(self, draft, admission):
        self.cli = application(draft)
        self.publication = admission["publication"]
        cases = decode(paths.read(draft.source, "tests/scenarios.json"))["scenarios"]
        query, command, _ = cases
        scope = command["transactionCommand"]
        self.identity = ["--namespace", scope["namespace"], "--incarnation", scope["incarnation"],
                         "--entity", scope["entity"]]
        self.target = ["--service", command["service"], "--contract", command["contract"],
                       "--route", scope["route"], "--input", "-", "--rpc-timeout-ms", "12000", *self.identity]
        self.query_input = paths.read(draft.source, query["input"])
        self.edit_input = paths.read(draft.source, command["input"])
        self.budget = draft.outside / "edit-budget.json"
        self.expected = draft.outside / "expected.json"
        self.primary = scope["expectedVersions"][0]["key"]
        self.read_budget = draft.outside / "query-budget.json"
        budget = state.load(draft.root, "test-budget.json")
        state.atomic(draft.outside, self.budget.name, budget)
        state.atomic(draft.outside, self.read_budget.name, {**budget, "stateWriteBytes": 0, "effectCount": 0})
        state.atomic(draft.outside, self.expected.name, scope["expectedVersions"])

    def edit(self, key, *, units=9, revision=0, version=None):
        body = decode(self.edit_input)
        body[0]["units"] = units
        body[0]["expected-revision"] = str(revision)
        expected = self.expected
        if version is not None:
            expected = expected.with_name("primary.json")
            state.atomic(expected.parent, expected.name, [
                {"key": self.primary, "version": base64.b64encode(version).decode("ascii")}])
        return self.cli.call("transaction", "invoke", "--function", "edit", "--client-key", key,
                             *self.target, "--budget", self.budget, "--expected-versions", expected,
                             stdin=encode(body))

    def read(self, minimum):
        data = successful(self.cli.call("transaction", "query", "--function", "query", *self.target,
                          "--minimum-view-version", minimum, "--budget", self.read_budget, stdin=self.query_input))
        require(data["source"]["publicationId"] == self.publication, "wrong query publication")
        result = data["invocation"]["result"]
        require(result["kind"] == "success", "failed Order Draft query")
        return data["view"], decode(base64.b64decode(result["value"]["payload"]["data"], validate=True))

    def original(self, method, key, *options):
        return successful(self.cli.call("transaction", method, *self.identity, "--authorization-publication",
                          self.publication, "--operation", "edit", "--client-key", key, *options))

    def lookup(self, key):
        item = self.original("lookup", key)["command"]
        require(item["key"]["clientKey"] == key and item["source"]["publicationId"] == self.publication
                and item["metadataDurable"] and item["attemptId"] == "1", "mismatched original command")
        return item

    def drain(self, command):
        key = command["key"]["clientKey"]
        ids = command["commit"]["effectIds"]
        require(len(set(ids)) == len(ids) == 2, "wrong draft effect count")
        deadline = time.monotonic() + 35
        samples = []
        while time.monotonic() < deadline:
            effects = [self.original("effect", key, "--effect-id", effect)["effect"] for effect in ids]
            require(all(item["commandId"] == command["commandId"] for item in effects), "wrong effect owner")
            samples.append([item.get("disposition") for item in effects])
            if all(item == "EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED" for item in samples[-1]):
                return effects, samples
            time.sleep(0.08)
        raise ValueError(f"unsettled draft effects {samples[-1:]}")
