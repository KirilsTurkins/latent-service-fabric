"""Build the optional owned std profiles against the compiler in the delivered SDK."""
from pathlib import Path
import tempfile
import tomllib

from tools import rust_standard_logging_inputs as standard
from tools.rust_capsule_project import WORKER_BINDGEN, WORKER_RUSTIX, checked_path, read_file, read_json

DIRECTORY = 'sdk/rust-thread-runtime'
TCP_DIRECTORY = 'sdk/rust-tcp-runtime'
FACILITIES = (standard.CLOSED, standard.PROFILE, standard.ENTROPY, standard.LOGGING_ENTROPY)
FACILITY_DIRECTORY = 'sdk/rust-standard-runtimes'


def fetch_worker_registry(cargo, run):
    """Fetch the optional executor graph once when building the compiler bundle."""
    from tools import rust_standard_thread_profile as profile
    from tools import rust_standard_timer_profile as timer
    lock = Path(__file__).with_name('rust_worker_registry.lock').read_bytes()
    packages = tomllib.loads(lock.decode())['package']
    executors = [(row['version'], row.get('checksum')) for row in packages if row['name'] == profile.EXECUTOR]
    if executors != [(profile.EXECUTOR_VERSION, profile.EXECUTOR_ARCHIVE_SHA256)]:
        raise ValueError('worker-registry-executor-identity')
    timers = [(row['version'], row.get('checksum')) for row in packages if row['name'] == timer.PACKAGE]
    if timers != [(timer.VERSION, timer.ARCHIVE_SHA256)]:
        raise ValueError('worker-registry-timer-identity')
    with tempfile.TemporaryDirectory(prefix='lsf-worker-dependencies-') as name:
        root = Path(name)
        manifest = root / 'Cargo.toml'
        manifest.write_text(
            '[package]\nname = "lsf-rust-worker-inputs"\nversion = "0.0.0"\nedition = "2021"\npublish = false\n'
            '[lib]\npath = "lib.rs"\n[dependencies]\n'
            f'{profile.EXECUTOR} = {{ version = "={profile.EXECUTOR_VERSION}", features = ["thread-pool"] }}\n'
            f'{timer.PACKAGE} = "={timer.VERSION}"\nwit-bindgen = "={WORKER_BINDGEN}"\n'
            f'rustix = "={WORKER_RUSTIX}"\n',
            encoding='utf-8')
        (root / 'lib.rs').touch()
        (root / 'Cargo.lock').write_bytes(lock)
        run('worker-dependencies', cargo, 'fetch', '--locked', '--manifest-path', manifest)
    return packages


def recipe():
    from tools import rust_standard_sysroot_build as sysroot
    return {'tools/dev_rust_thread_runtime.py', *standard.source_build_inputs(standard.THREAD),
            *sysroot.recipe(threads=True), *sysroot.recipe(threads=True, timers=True),
            *sysroot.recipe(single_root=True), *standard.source_build_inputs(standard.TCP),
            *sysroot.recipe(tcp=True)}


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
    compiler = checked_path(payload / 'sdk/rust/bin/rustc')
    destination = payload / DIRECTORY
    prepare_member(compiler, archive, destination, timers=False)
    prepare_member(compiler, archive, destination / 'timers', timers=True)
    prepare_standard(compiler, archive, payload / TCP_DIRECTORY, standard.TCP)
    for profile in FACILITIES:
        prepare_standard(compiler, archive, payload / FACILITY_DIRECTORY / profile, profile)


def prepare_standard(compiler: Path, archive: Path, destination: Path, profile: str) -> None:
    """TCP variants share a PAL. Each log and entropy combination has its own imports."""
    from tools.rust_standard_sysroot_build import build
    with tempfile.TemporaryDirectory(prefix='lsf-standard-runtime-') as name:
        work = Path(name) / 'prepared'
        build(archive, work, compiler.parent, tcp=standard.has_tcp(profile),
              logging=standard.has_logging(profile), entropy=standard.has_entropy(profile))
        member = standard.Prepared(work, compiler, profile)
        copy_member(member, destination)
        if standard.Prepared(destination, compiler, profile).raw != member.raw:
            raise ValueError('rust-standard-distribution-changed')


def prepare_member(compiler: Path, archive: Path, destination: Path, *, timers: bool) -> None:
    from tools.rust_standard_sysroot_build import build
    with tempfile.TemporaryDirectory(prefix='lsf-thread-runtime-') as name:
        work = Path(name) / 'prepared'
        build(archive, work, compiler.parent, threads=True, timers=timers)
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
    if profile in FACILITIES:
        root = checked_path(payload / FACILITY_DIRECTORY / profile)
        if not (root / 'std-sysroot-build.json').is_file():
            raise ValueError('rust-standard-runtime-not-installed')
        return {'standard_runtime': root}
    if profile in standard.PREPARED and standard.has_tcp(profile):
        root = checked_path(payload / TCP_DIRECTORY)
        if not (root / 'std-sysroot-build.json').is_file():
            raise ValueError('rust-tcp-runtime-not-installed')
        return {'standard_runtime': root}
    if profile != standard.THREAD:
        return {}
    # The normal compiler checks both receipts and hashes the shipped
    # compiler distribution before reading or linking application inputs.
    root = checked_path(payload / DIRECTORY)
    return {'standard_runtime': root, 'timer_runtime': checked_path(root / 'timers')}
