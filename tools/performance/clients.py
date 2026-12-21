"""Run one bounded public-API schedule in each of the six external SDKs."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import statistics
import tempfile
import time

from tools.owned_test_process import run_owned_async
from tools.phase4_client_metrics import sample
from . import client_build, counter, installed
from .plan import file_id, PLAN

METHODS = ("echo", "command", "lookup", "query")


def observations(output):
    rows = output.splitlines()
    if len(rows) != 9:
        raise ValueError("missing external measurements")
    timings = []
    for line, width in zip(rows, [4] * 8 + [1], strict=True):
        fields = line.split()
        if len(fields) != width or any(not re.fullmatch(rb"[1-9][0-9]{0,10}", raw)
                                        or int(raw) > 60_000_000_000 for raw in fields):
            raise ValueError("invalid external timing")
        timings.append([int(field) for field in fields])
    return {"firstNs": dict(zip(METHODS, timings[0], strict=True)),
            "repeatedNs": {name: statistics.median(values) for name, values in
                           zip(METHODS, zip(*timings[1:-1], strict=True), strict=True)},
            "twoConcurrentEchoNs": timings[-1][0], "useful": 34}


async def run_client(server, language, command):
    fixture = server.fixture
    host, port = fixture.settings["bind"].split(":")
    if host != "127.0.0.1" or not 1 <= int(port) <= 65535:
        raise ValueError("require a private loopback test node")
    token = installed.read(fixture.source / "transaction-caller.json")["profiles"][0]["token"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", token):
        raise ValueError("invalid fixture credential")
    # Forward opaque bytes without persisting payloads or credentials. Count TCP
    # connections as well as both directions including all HTTP/2 control frames.
    io = {"connections": 0, "toServer": 0, "fromServer": 0}

    async def forward(source, target, key):
        while data := await source.read(16384):
            io[key] += len(data)
            if io[key] > 4 * 1024**2:
                raise ValueError("unexpected external traffic")
            target.write(data)
            await target.drain()
        if target.can_write_eof() and not target.is_closing():
            target.write_eof()

    async def relay(reader, writer):
        try:
            peer, target = await asyncio.open_connection(host, int(port))
            try:
                async with asyncio.TaskGroup() as transfers:
                    transfers.create_task(forward(reader, target, "toServer"))
                    transfers.create_task(forward(peer, writer, "fromServer"))
            finally:
                target.close()
                await target.wait_closed()
        finally:
            writer.close()
            await writer.wait_closed()

    env = {k: v for k, v in os.environ.items() if k in
           ("PATH", "JAVA_HOME", "DOTNET_ROOT", "DOTNET_ROOT_X64", "LANG", "LD_LIBRARY_PATH")}
    env.update(HOME=str(fixture.path), DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1",
               DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="true")
    async with asyncio.timeout(90), asyncio.TaskGroup() as tasks:
        def accept(reader, writer):
            io["connections"] += 1
            if io["connections"] > 34:
                writer.close()
                return
            if io["connections"] == 1:
                io["launchToConnectNs"] = time.monotonic_ns() - started
            tasks.create_task(relay(reader, writer))

        started = time.monotonic_ns()
        async with await asyncio.start_server(accept, host, 0, backlog=4, limit=65536) as listener:
            address = f"{host}:{listener.sockets[0].getsockname()[1]}"
            argv = [*map(str, command), address, fixture.deployed["publication"]]
            started = time.monotonic_ns()
            result = await run_owned_async(argv, cwd=fixture.path, env=env, maximum=16384, separate_stderr=True,
                                           stdin_bytes=(token + "\n").encode(), timeout=80)
    if (result.returncode or not result.cleaned or not 0 < io["connections"] <= 34
            or not io["toServer"] or not io["fromServer"]):
        raise ValueError(f"{language} client failed, exit {result.returncode}, "
                         f"{len(result.output.splitlines())} complete output lines")
    return {**sample(language, result), **observations(result.output), **io}


def exercise(release, workspace, source, commands):
    report = {}
    failed = []
    for language, command in commands.items():
        print(f"Running {language} client", flush=True)
        with tempfile.TemporaryDirectory(dir=workspace) as work:
            fixture = installed.clone(source, Path(work), state=True)
            with installed.serve(release / "bin/latentd", release / "bin/latent", fixture,
                                 enforce=False, cpus=None, client_cpus=None) as server:
                counter.prepare(server)
                counter.prepare(server, installed.read(source / "echo.json"))
                try:
                    row = asyncio.run(run_client(server, language, command))
                except (ValueError, TimeoutError, ExceptionGroup) as error:
                    # Each language owns a fresh store. Still check cleanup and
                    # report all failed clients together without printing stderr.
                    failed.append(language)
                    print(f"{language} measurement failed ({type(error).__name__})", flush=True)
                    row = None
                inventory = installed.call(server.control, fixture,
                                           ["node", "get", fixture.settings["nodeId"]])["inventory"]
                if int(inventory["quotas"]["usage"]["activeActivations"]) or any(
                        int(c["active"]) or int(c["queueDepth"]) or int(c["quarantined"])
                        for c in inventory["cellCapacity"]):
                    raise ValueError("external client work still active")
        if row is not None:
            print(json.dumps(row, sort_keys=True), flush=True)
            report[language] = row
    if failed:
        raise ValueError("external client measurements failed for " + ", ".join(failed))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("clients", "release", "signer", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    release = args.release.resolve(strict=True)
    commands = client_build.build(args.clients.resolve(strict=True))
    if set(commands) != set(PLAN["guests"]):
        raise ValueError("incomplete SDK roster")
    # Hosted runner artifact directories inherit ACLs. The protected node
    # requires mode-only ancestry. Keep its credentials and writable store
    # under a fresh directory on Linux's sticky temporary root instead.
    with tempfile.TemporaryDirectory(prefix="latent-client-", dir="/tmp") as temp:
        work = Path(temp)
        source = counter.setup(work, release, release / "examples/counter",
                               args.signer.resolve(strict=True), with_echo=True)
        rows = exercise(release, work, source, commands)
        data = {"node": file_id(release / "bin/latentd"), "signer": file_id(args.signer),
                "scope": "installed-sdk-diagnostic", "rows": rows}
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(data, file, sort_keys=True)


if __name__ == "__main__":
    main()
