"""Private TLS recipients for the installed draft experiment."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from pathlib import Path
import selectors
import subprocess
import sys
import time

from tools import dev_packaged_transaction_peer as peer
from tools.dev_workflow import paths
from tools.dev_workflow.common import decode, require

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def recipients(outside, endpoint, *, disconnect=False, delayed_post=False):
    """Stop the HTTPS sink and the original broker even on a failed assertion."""
    sink = outside / "sink"
    paths.new_directory(sink)
    if disconnect:
        paths.write_new(sink / "mode", b"accept-disconnect")
    with peer.running(outside) as broker:
        require(broker.request("$JS.API.STREAM.INFO.DURABLE", {})["state"]["messages"] == 0,
                "disposable draft stream required")
        process = subprocess.Popen([
            sys.executable, "-I", "-B", "-c",
            'import sys,runpy;sys.path.insert(0,sys.argv.pop(1));'
            'runpy.run_module("tools.java_transaction_qualification.current_recipient",run_name="__main__")',
            ROOT, "--session", "1", "--profile", "order-draft", "--root", sink, "--credential-file",
            outside / "http-credential", "--tls", outside / "tls", "--declaration", outside / "https.json",
            *(["--delayed-post"] if delayed_post else []), "--deadline", str(time.monotonic() + 500)], cwd=sink, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                require(selector.select(timeout=15), "draft receiver failed to start")
                ready = decode(process.stdout.readline(4096))
            require(ready["port"] == endpoint["origin"]["port"], "wrong draft receiver")
            yield broker, sink
        finally:
            process.terminate()
            try:
                require(process.wait(timeout=10) == 0, "draft receiver failed")
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
            finally:
                process.stdout.close()


def observed(broker, sink, qualification, effects, disconnected):
    record, = sink.glob("lsf-effect-*.json")
    original = decode(record.read_bytes())
    summary = decode(paths.read(sink, "current-recipient-observation.json"))
    require(summary["posts"] == summary["retainedRecords"] == 1 and summary["duplicatePosts"] == 0,
            "duplicate HTTP send")
    require(original["idempotencyKey"].startswith("lsf-effect-"), "invalid HTTPS effect identity")
    http = original["idempotencyKey"].removeprefix("lsf-effect-")
    require(len(effects) == len(set(effects)) == 2 and http in effects, "wrong draft outbox")
    event, = set(effects) - {http}
    accepted = peer.accepted(broker, qualification, event)
    require(accepted["effectId"] == event and accepted["sequence"] == 1, "wrong JetStream effect")
    stored = broker.request("$JS.API.STREAM.MSG.GET.DURABLE", {"seq": 1})["message"]
    payload = base64.b64decode(stored["data"], validate=True)
    require(payload == base64.b64decode(original["payloadBase64"], validate=True) == b"draft-change-v1:alice",
            "wrong Order Draft effect payload")
    require(summary["lostRepliesAfterAcceptance"] == int(disconnected)
            and summary["mutations"] == 1, "unexpected recipient acceptance")
    if disconnected:
        require(summary["gets"] > summary["profileProbes"], "an ambiguous POST requires recipient lookup")
    return {"posts": summary["posts"], "lookups": summary["gets"], "duplicates": summary["duplicatePosts"],
            "events": accepted["sequence"], "disconnected": disconnected}
