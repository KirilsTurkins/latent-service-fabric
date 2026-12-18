#!/usr/bin/env python3
"""Use the public Docker Hub cache on fresh GitHub-hosted Linux jobs only.

The daemon keeps the original repository/digest name for both docker pull and
the default builder. A cache miss goes to Docker Hub. Never rewrite a release
recipe or turn off content verification to recover from a registry outage.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

CACHE = "https://mirror.gcr.io"
CONFIG = "/etc/docker/daemon.json"
SUDO = ("sudo", "-n")


def with_cache(data: bytes) -> bytes | None:
    config = json.loads(data)
    if not isinstance(config, dict):
        raise ValueError("invalid Docker daemon configuration")
    mirrors = config.setdefault("registry-mirrors", [])
    if not isinstance(mirrors, list) or not all(isinstance(item, str) for item in mirrors):
        raise ValueError("invalid Docker registry mirrors")
    if any(item.rstrip("/") == CACHE for item in mirrors):
        return None
    mirrors.append(CACHE)
    return (json.dumps(config, allow_nan=False, indent=2) + "\n").encode()


def command(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True, timeout=60).stdout


def configure() -> None:
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.getenv("RUNNER_OS") != "Linux" or os.getenv("DOCKER_HOST") or os.getenv("DOCKER_CONTEXT")):
        raise RuntimeError("expected an isolated GitHub-hosted Linux runner with the default Docker daemon")
    endpoint = command("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}").strip()
    if endpoint != b"unix:///var/run/docker.sock" or command("docker", "ps", "--quiet").strip():
        raise RuntimeError("expected an idle local Docker daemon")
    if Path(CONFIG).is_symlink():
        raise RuntimeError("unexpected Docker configuration symlink")
    original = command(*SUDO, "/usr/bin/cat", CONFIG) if Path(CONFIG).exists() else b"{}"
    updated = with_cache(original)
    if updated is not None:
        command(*SUDO, "/usr/bin/tee", CONFIG, data=updated)
        command(*SUDO, "/usr/bin/systemctl", "restart", "docker")
    mirrors = json.loads(command("docker", "info", "--format", "{{json .RegistryConfig.Mirrors}}"))
    if not any(item.rstrip("/") == CACHE for item in mirrors or ()):
        raise RuntimeError("Docker Hub cache configuration did not take effect")
    print("Docker Hub cache available for digest-pinned images on this runner")


if __name__ == "__main__":
    configure()
