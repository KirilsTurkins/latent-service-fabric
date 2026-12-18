"""Select public provider fixtures by the same manifest digest for every step."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import urllib.error
import urllib.request

# The caller, source builder and child runners must agree on the image name.
# Only these public repositories are eligible. No registry address is supplied
# by the environment, and release images are outside this selection.
REFERENCES = {
    "GO": "docker.io/library/golang@sha256:55395706e9703db746cc507abfc4eb2aea75918f8a8024e4848e2cb81004f5ad",
    "VAULT": "hashicorp/vault@sha256:783103ba38c5e3edcaa9bbbcb0ff80fc93c690361f03fd487e89227da6c3efa9",
    "NATS": "nats@sha256:065e8355c20a5575b3c77224be1855e8103fd148b68fba05130b9b8ddfa40ccc",
}
ACCEPT = ", ".join(("application/vnd.oci.image.index.v1+json",
                    "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json"))


def cached_name(key: str) -> str:
    name = REFERENCES[key].removeprefix("docker.io/")
    return "mirror.gcr.io/" + (name if "/" in name else "library/" + name)


def image(key: str) -> str:
    original = REFERENCES[key]
    if os.getenv("LSF_CI_CACHED_" + key) == original.rsplit(":", 1)[1]:
        return cached_name(key)
    return original


def available(key: str) -> bool:
    # Docker's direct pulls can ignore a configured mirror for a digest.
    # Choose the endpoint before the supervised build. Never retry a failed
    # authentication or a failed verification as a different image.
    name, digest = cached_name(key).removeprefix("mirror.gcr.io/").split("@")
    request = urllib.request.Request(f"https://mirror.gcr.io/v2/{name}/manifests/{digest}",
                                     headers={"Accept": ACCEPT})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = response.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as error:
        if error.code == 404 or error.code == 429 or 500 <= error.code < 600:
            return False
        raise
    except (TimeoutError, urllib.error.URLError):
        return False
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{key} cache manifest digest mismatch")
    return True


def select() -> None:
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or os.getenv("RUNNER_OS") != "Linux":
        raise RuntimeError("expected a GitHub-hosted Linux provider job")
    with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as output:
        for key, original in REFERENCES.items():
            present = available(key)
            value = original.rsplit(":", 1)[1] if present else ""
            print(f"LSF_CI_CACHED_{key}={value}", file=output)
            print(f"{key} provider fixture:", cached_name(key) if present else original)


if __name__ == "__main__":
    select()
