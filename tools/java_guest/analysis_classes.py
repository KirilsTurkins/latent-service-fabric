"""Short-lived Java compiler for passive, offline method attribution."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from tools.build_observation import file_identity
from tools.java_guest import reachability
from tools.rust_capsule_project import read_file


def classpath(sdk: Path, cache: Path) -> str:
    lock = json.loads(read_file(sdk / "feasibility/dependencies.lock.json"))
    jars = []
    for name in ("teavm-interop", "teavm-core", "teavm-extension-spi"):
        record, = (r for r in lock["artifacts"] if r["path"].startswith(f"org/teavm/{name}/")
                   and r["path"].endswith(".jar"))
        filename = Path(record["path"]).name
        jar, = (cache / "org.teavm" / name).glob(f"*/*/{filename}")
        data = read_file(jar, 32 * 1024 * 1024)
        if (os.pathsep in str(jar) or len(data) != record["size"]
                or hashlib.sha256(data).hexdigest() != record["sha256"]):
            raise ValueError("unverified Java analysis input")
        jars.append(str(jar))
    return os.pathsep.join(jars)


def arguments(sdk: Path, cache: Path, project: Path, target: Path) -> tuple[str, ...] | None:
    sources = sorted(p.relative_to(project).as_posix() for p in (project / "src/main/java").rglob("*.java"))
    # Stay inside the same bounded argv. Larger applications use Gradle.
    if not 1 <= len(sources) <= 232:
        return None
    try:
        jars = classpath(sdk, cache)
    except (OSError, ValueError, KeyError, TypeError):
        return None  # The ordinary Gradle path still owns dependency verification.
    return ("-XX:TieredStopAtLevel=1", "-m", "jdk.compiler/com.sun.tools.javac.Main",
            "--release", "25", "-encoding", "UTF-8", "-proc:none", "-g",
            "-classpath", jars, "-d", str(target), *sources)


def fingerprints(directory: Path) -> dict[str, str]:
    result = {}
    remaining = reachability.MAX_INPUT_BYTES
    for path in directory.rglob("*.class"):
        if len(result) >= reachability.MAX_CLASSES:
            raise ValueError("too many Java analysis classes")
        identity = file_identity(path, "class", min(remaining, reachability.MAX_CLASS))
        remaining -= identity["size"]
        result[path.relative_to(directory).as_posix()] = identity["digest"]
    if not result:
        raise ValueError("missing Java analysis classes")
    return result
