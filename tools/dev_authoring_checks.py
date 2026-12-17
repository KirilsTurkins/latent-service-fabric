"""Exercise opt-in authoring commands against fresh projects and real installed compilers."""
from __future__ import annotations

from pathlib import Path
import tempfile

from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.dev_workflow import snapshot
from tools.dev_workflow.common import require


def installed(payload: Path, language: str, *args, status=0) -> bytes:
    payload = payload.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="lsf-installed-authoring-") as directory:
        root = Path(directory)
        env = build_environment(root)
        env.update(HOME=directory, USERPROFILE=directory)
        argv = [str(payload / "sdk/bin/python"), "-I", "-B",
                str(payload / "recipe/tools" / (language + "_capsule.py")), *map(str, args)]
        result = run_bounded_result(argv, root, env, 720, 5 * 1024 * 1024)
        output = result.stdout + result.stderr
        if result.returncode != status:
            raise ValueError(f"{language} {args[0]} returned {result.returncode}, expected {status}\n"
                             + output[-2048:].decode(errors="replace").replace(directory, "<temporary>"))
        return output


def identity(author, descriptor):
    return snapshot.observe(author, descriptor["inputRoots"], tuple(descriptor["exclude"]))[0]["identity"]


def host_units(payload, author, descriptor, name):
    language = descriptor["language"]
    before = identity(author, descriptor)
    if language == "rust":
        output = installed(payload, language, "host-test", author)
        require(b"Rust host unit tests" in output and b"test result: ok. 1 passed" in output,
                "installed-rust-host-tutorial-tests")
        if name == "shipping":
            path = author / "app/src/lib.rs"
            original = path.read_bytes()
            row = original[:original.index(b"Ok(650)")].count(b"\n") + 1
            selector = ("host-test", author / "app", "--filter", "quotes_standard")
            try:
                path.write_bytes(original.replace(b"Ok(650)", b"Ok(651)", 1))
                failure = installed(payload, language, *selector, status=101)
                require(f"src/lib.rs:{row}:".encode() in failure and b"Ok(651)" in failure,
                        "rust-host-assertion-source-and-code")
            finally:
                path.write_bytes(original)
            success = installed(payload, language, *selector)
            require(b"tests::quotes_standard" in success and b"1 passed" in success,
                    "rust-host-filtered-assertion-repair")
    elif language == "go" and name == "greeting":
        output = installed(payload, language, "host-test", author, "--installed-go")
        require(b"Go host unit tests" in output and output.count(b"--- PASS: TestGreet/") == 7,
                "installed-go-host-helper-tests")
    require(identity(author, descriptor) == before, "host-tests-modified-captured-inputs")
