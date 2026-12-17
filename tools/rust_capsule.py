#!/usr/bin/env python3
"""Create and build standalone Rust capsules with the existing pinned guest SDK."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import guest_authoring_frontend
from tools import rust_capsule_project as project
from tools.rust_capsule_build import build


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    host = commands.add_parser("host-test", help="Run trusted host unit tests offline using the installed Rust SDK")
    host.add_argument("project", type=Path)
    host.add_argument("--filter", help="Run host library tests whose names contain this substring")
    new = commands.add_parser("new", help="Create a new independent Cargo project")
    new.add_argument("directory", type=Path)
    new.add_argument("--template", choices=project.AUTHORING_TEMPLATES, default="greeting")
    new.add_argument("--name")
    from tools import rust_standard_logging_inputs as standard
    new.add_argument('--runtime-profile', choices=sorted({standard.DEFAULT, *standard.WASI_SOCKETS, *standard.PREPARED}),
                     help='Select the standard runtime. The owned-thread profile retains linked compiler diagnostics.')
    new.add_argument('--event-profile', help='Exact observed event idempotency profile for the transaction template; grants no authority')
    wasi_socket = commands.add_parser('prepare-wasi-socket', help='Build the pinned Rust WASI socket provider from its locked Cargo inputs')
    wasi_socket.add_argument('directory', type=Path)
    wasi_socket.add_argument('--runtime-profile', choices=sorted(standard.WASI_SOCKETS), default=standard.WASI_TCP)
    wasi_socket.add_argument('--fetch', action='store_true', help='Fetch the exact Cargo.lock inputs before the offline build')
    for tool in ('cargo', 'rustc', 'wasm-tools', 'composer', 'cargo-home'):
        wasi_socket.add_argument('--' + tool, required=True, type=Path)
    for operation in ('add', 'update', 'remove', 'lock'):
        native = commands.add_parser(operation, help='Explicit native Cargo declaration/lock authoring in a controlled fetch stage')
        native.add_argument('project', type=Path)
        native.add_argument('--cargo', type=Path)
        native.add_argument('--offline-sdk', action='store_true',
                            help='Resolve only local crates and the installed SDK registry, without network access')
        native.add_argument('--registry-config', type=Path)
        if operation != 'lock':
            native.add_argument('identity', help='Native Cargo dependency name')
            native.add_argument('--section', choices=('dependencies', 'dev-dependencies', 'build-dependencies'), default='dependencies')
            native.add_argument('--target', help='Explicit native target triple or cfg expression')
        if operation in {'add', 'update'}:
            native.add_argument('--version', required=True, help='Exact version; a local package must declare the same version')
            native.add_argument('--path', type=Path)
            native.add_argument('--registry')
            native.add_argument('--git', help='Explicit HTTPS Git URL; excludes --path/--registry and requires --rev')
            native.add_argument('--rev', help='Exact lowercase 40-hex Git commit; selected package must match --version')
            native.add_argument('--feature', action='append', default=[])
            native.add_argument('--no-default-features', action='store_true')
            native.add_argument('--optional', action='store_true')
    resolve_ = commands.add_parser("resolve", help="Capture the locked native Cargo graph and vendor closure")
    resolve_.add_argument("project", type=Path)
    resolve_.add_argument("--candidate", type=Path, required=True)
    resolve_.add_argument("--cargo", type=Path)
    resolve_.add_argument('--offline-sdk', action='store_true',
                          help='Capture from local crates and the installed SDK registry only')
    resolve_.add_argument("--registry-config", type=Path, help="Explicit HTTPS private registry aliases; credentials stay in resolver environment")
    resolve_.add_argument("--features", action="append", default=[])
    resolve_.add_argument("--all-features", action="store_true")
    resolve_.add_argument("--no-default-features", action="store_true")
    review = commands.add_parser("review-lock", help="Verify and accept an explicitly reviewed Cargo capture")
    review.add_argument("project", type=Path)
    review.add_argument("--candidate", type=Path, required=True)
    review.add_argument("--expect", required=True, help="Exact sha256:<64 hex> of the reviewed candidate bytes")
    status = commands.add_parser("dependencies", help="Verify the reviewed closure offline without running application hooks")
    status.add_argument("project", type=Path)
    for operation in ("test", "watch"):
        command = commands.add_parser(operation, help="Run the maintained latent-dev command for a reviewed Rust project")
        command.add_argument("project", type=Path)
        command.add_argument("--workspace", required=True)
        command.add_argument("--state-root", type=Path)
        command.add_argument("--select", action="append", default=[])
        command.add_argument("--frontend", type=Path, help="Absolute executable from the authenticated standalone frontend installation")
        command.add_argument("--frontend-sha256", help="Exact reviewed sha256:<64 hex> of the selected executable")
        command.add_argument("--frontend-timeout", type=int, default=600, help="Wrapper lifetime, 1..3600 seconds; original remote budgets are preserved")
        command.add_argument("--measure-runtime", action="store_true", help="measure selected signed tests on an isolated node")
        if operation == "test":
            guest_authoring_frontend.add_test_arguments(command)
        else:
            command.add_argument("--tool-root")
            from tools.dev_workflow.executable_approval import option
            option(command)
    compile_ = commands.add_parser("build", help="Compile, validate and package actual project sources")
    compile_.add_argument("project", type=Path)
    compile_.add_argument("--output", type=Path, required=True, help="Fresh directory; failed attempts are retained")
    compile_.add_argument("--repository", required=True, help="Public source label asserted by the builder; not authenticated")
    compile_.add_argument("--contracts-tool", type=Path, default=project.ROOT / "target/debug/examples/capsule_contracts")
    packaging = compile_.add_mutually_exclusive_group()
    packaging.add_argument("--packager", type=Path, default=project.ROOT / "target/debug/examples/package")
    packaging.add_argument("--package-inputs-only", action="store_true", help="Emit checked bytes for a separately invoked packager")
    compile_.add_argument("--rust-bin", type=Path, help="Directory containing the pinned cargo and rustc executables")
    compile_.add_argument("--offline", action="store_true", help="Use already-cached pinned Cargo dependencies only")
    compile_.add_argument("--executable-approval", help="Exact captured build-script/proc-macro compiler/profile approval digest")
    compile_.add_argument('--wasi-sdk', type=Path, help='WASI SDK 29 for C objects and archives in captured WASIp2 crates')
    compile_.add_argument('--standard-runtime', type=Path, help='Prepared standard runtime sysroot or WASI socket provider for the selected project profile')
    compile_.add_argument('--http-runtime', type=Path, help='Exact prepared WASI HTTP backend; requires captured clients and explicit HTTP, activation and monotonic source declarations')
    return parser


def main(argv: list[str] | None = None) -> int:
    command_line = parser()
    args = command_line.parse_args(argv)
    authoring = args.command in {"add", "update", "remove", "lock", "resolve", "review-lock", "dependencies", "test", "watch"}
    try:
        if args.command == "host-test":
            from tools.rust_host_tests import run
            return run(args.project, args.filter)
        if args.command == "new":
            result = project.create(args.directory, args.template, args.name, runtime_profile=args.runtime_profile,
                                    **({'event_profile': args.event_profile} if args.event_profile is not None else {}))
        elif args.command == 'prepare-wasi-socket':
            from tools.rust_wasi_socket import prepare
            prepare(args.directory, cargo=args.cargo, rustc=args.rustc, wasm=args.wasm_tools,
                    wac=args.composer, cargo_home=args.cargo_home, fetch=args.fetch, profile=args.runtime_profile)
            result = args.directory
        elif authoring:
            from tools import rust_dependency_authoring as dependencies
            from tools.build_snapshot import canonical
            from tools.dev_workflow import paths
            if args.command in {"test", "watch"}:
                options = guest_authoring_frontend.frontend_options(command_line, args)
                from tools.guest_dependency_inputs import layout
                owner, _app, _descriptor = layout(args.project, 'rust')
                delegated = dependencies.frontend(owner, args.command, workspace=args.workspace,
                    state_root=args.state_root, tool_root=getattr(args, 'tool_root', None),
                    selections=tuple(args.select), environment=getattr(args, 'environment', 'node'),
                    **({'executable_approval': args.executable_approval}
                       if getattr(args, 'executable_approval', None) is not None else {}))
                delegated.extend(options)
                outcome = guest_authoring_frontend.execute(owner, args.command, delegated,
                    frontend=args.frontend, expected=args.frontend_sha256, timeout_seconds=args.frontend_timeout)
                guest_authoring_frontend.emit(outcome)
                try:
                    dependencies.record(owner, {**outcome.evidence, 'stage': 'cargo-dependency-' + args.command,
                        'compilerExecution': 'maintained-frontend'})
                except (ValueError, OSError):
                    print('Rust dependency frontend receipt unavailable; inspect workspace status.', file=sys.stderr)
                return outcome.exit_code
            if args.command in {'add', 'update', 'remove', 'lock'}:
                from tools import cargo_native_authoring
                result = cargo_native_authoring.author(args.project, args.command, cargo=args.cargo,
                    **({'offline_sdk': True} if args.offline_sdk else {}),
                    registry_config=args.registry_config, identity=getattr(args, 'identity', None),
                    version=getattr(args, 'version', None), local=getattr(args, 'path', None),
                    section=getattr(args, 'section', 'dependencies'), target=getattr(args, 'target', None),
                    features=getattr(args, 'feature', []), no_default_features=getattr(args, 'no_default_features', False),
                    optional=getattr(args, 'optional', False), registry=getattr(args, 'registry', None),
                    **({'git': args.git, 'revision': args.rev}
                       if getattr(args, 'git', None) is not None or getattr(args, 'rev', None) is not None else {}))
            elif args.command == 'resolve':
                import os
                from tools.application_dependency_store import DependencyError
                from tools.rust_application_dependencies import resolve
                candidate = dependencies.candidate_location(args.project, args.candidate)
                if any(os.path.lexists(candidate.with_name(candidate.name + suffix)) for suffix in ('.receipt.json', '.failed.json')):
                    raise DependencyError('cargo-dependency-candidate-use-fresh-attempt')
                lock = resolve(args.project, candidate, cargo=args.cargo, registry_config=args.registry_config,
                    **({'offline_sdk': True} if args.offline_sdk else {}),
                    selection={'features': args.features, 'allFeatures': args.all_features,
                               'noDefaultFeatures': args.no_default_features})
                result = dependencies.resolved(args.project, candidate, lock)
                paths.write_new(candidate.with_name(candidate.name + '.receipt.json'), canonical(result) + b'\n')
            elif args.command == 'review-lock':
                result = dependencies.review(args.project, args.candidate, args.expect)
            else:
                result = dependencies.status(args.project)
            receipt = dependencies.record(args.project, result)
            print(canonical({**result, 'receipt': str(receipt)}).decode())
            return 0
        else:
            result = build(args.project, args.output, args.contracts_tool, None if args.package_inputs_only else args.packager,
                           args.repository, offline=args.offline, rust_bin=args.rust_bin, executable_approval=args.executable_approval,
                           standard_runtime=args.standard_runtime, http_runtime=args.http_runtime, wasi_sdk=args.wasi_sdk)
        print(result)
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
        if authoring:
            from tools import rust_dependency_authoring as dependencies
            from tools.build_snapshot import canonical
            from tools.dev_workflow import paths
            result = dependencies.failure(args.command, error)
            try:
                dependencies.record(args.project, result)
                if args.command == 'resolve' and result['reason'] not in {
                        'dependency-candidate-exists', 'cargo-dependency-candidate-use-fresh-attempt',
                        'cargo-candidate-cannot-overwrite-reviewed-input', 'cargo-candidate-inside-captured-source'}:
                    import os
                    candidate = dependencies.candidate_location(args.project, args.candidate)
                    failed = candidate.with_name(candidate.name + '.failed.json')
                    if not os.path.lexists(failed):
                        paths.write_new(failed, canonical(result) + b'\n')
            except (ValueError, OSError):
                pass  # An unavailable local receipt never authorizes replay.
            print(canonical(result).decode(), file=sys.stderr)
            return 1
        print(f"Rust capsule authoring failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
