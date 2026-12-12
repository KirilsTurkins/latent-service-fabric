"""Build the optional owned-thread std against the compiler in the delivered SDK."""
from pathlib import Path
import tempfile

from tools import rust_standard_logging_inputs as standard
from tools.rust_capsule_project import checked_path, read_file, read_json

DIRECTORY = 'sdk/rust-thread-runtime'


def recipe():
    from tools import rust_standard_sysroot_build as sysroot
    return {'tools/dev_rust_thread_runtime.py', *standard.source_build_inputs(standard.THREAD),
            *sysroot.recipe(threads=True, timers=True), *sysroot.recipe(single_root=True)}


def copy_member(prepared, destination):
    from tools.rust_standard_sysroot_build import MAX_ARTIFACT_BYTES
    # Retain exactly the authenticated link inputs. Build logs, temporary
    # compiler paths and unrelated outputs stay outside the distribution.
    directory = destination / prepared.directory.relative_to(prepared.path)
    directory.mkdir(mode=0o700, parents=True)
    (destination / 'std-sysroot-build.json').write_bytes(prepared.raw)
    for name in prepared.libraries:
        (directory / name).write_bytes(read_file(prepared.directory / name, MAX_ARTIFACT_BYTES))


def prepare(payload: Path, archive: Path) -> None:
    from tools.rust_standard_sysroot_build import build
    compiler = checked_path(payload / 'sdk/rust/bin/rustc')
    destination = payload / DIRECTORY
    with tempfile.TemporaryDirectory(prefix='lsf-thread-runtime-') as name:
        work = Path(name) / 'prepared'
        build(archive, work, compiler.parent, threads=True, timers=True)
        worker = standard.Prepared(work, compiler, standard.THREAD)
        direct = worker.single_root_member()
        copy_member(worker, destination)
        copy_member(direct, destination / 'direct-async')
        delivered = standard.Prepared(destination, compiler, standard.THREAD)
        if (delivered.raw != worker.raw or delivered.single_root_member().raw != direct.raw):
            raise ValueError('rust-thread-distribution-changed')


def compiler_options(payload: Path, project: Path) -> dict:
    from tools.guest_dependency_inputs import application_root
    app = application_root(project, 'rust')
    profile = standard.selection(read_json(app / 'capsule-project.json'))
    if profile != standard.THREAD:
        return {}
    # The normal compiler checks both receipts and hashes the shipped
    # compiler distribution before reading or linking application inputs.
    return {'standard_runtime': checked_path(payload / DIRECTORY)}
