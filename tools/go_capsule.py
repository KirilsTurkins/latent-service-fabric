#!/usr/bin/env python3
"""Create and build editable Go Component Model capsule projects."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import guest_authoring_frontend
from tools.go_capsule_project import ROOT, AUTHORING_TEMPLATES, create
from tools.go_capsule_build import build


def offline_options(args, go):
    if not args.offline_sdk:
        return {}
    from tools.go_application_dependencies import InstalledDownloads
    from tools import dev_managed_tools, go_dependency_authoring
    from tools.dev_workflow import tool_inventory
    from tools.dev_workflow.common import decode, require
    recipe = Path(dev_managed_tools.__file__).absolute().parents[1]
    _, _, (_, _, descriptor) = go_dependency_authoring.seal(args.project)
    require(recipe.name == 'recipe' and descriptor is not None and go is not None and
            tool_inventory.check(recipe.parent, decode(descriptor), 'linux-x86_64'),
            'go-offline-requires-installed-project-and-compiler')
    return {'reviewed_downloads': InstalledDownloads(go, recipe.parent / 'sdk')}


def resolver_arguments(command) -> None:
    resolver = command.add_mutually_exclusive_group()
    resolver.add_argument('--go', type=Path, help='Exact pinned native Go executable')
    resolver.add_argument('--installed-go', action='store_true',
                          help='Use this installed recipe\'s verified Go resolver for a frontend project')


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    host = commands.add_parser("host-test", help="Run the trusted greeting helper's Go host unit tests offline")
    host.add_argument("project", type=Path)
    resolver_arguments(host)
    new = commands.add_parser("new", help="Create an independent Go project")
    new.add_argument("directory", type=Path)
    new.add_argument("--template", choices=AUTHORING_TEMPLATES, default="greeting")
    new.add_argument("--name")
    new.add_argument("--standard-net", action="store_true", help="Declare standard TCP and select a compatible activation runtime")
    from tools.go_guest.activation import PROFILES
    new.add_argument('--runtime-profile', choices=('go-component-async-v1', *sorted(PROFILES)),
                     help='Explicit runtime candidate; activation profiles create async exports and declared runtime imports')
    new.add_argument('--event-profile', help='Exact observed event idempotency profile for the transaction template; grants no authority')
    for operation in ('add', 'update', 'remove'):
        edit = commands.add_parser(operation, help='Edit only the application native Go declaration')
        edit.add_argument('project', type=Path)
        edit.add_argument('identity', help='Native Go module path')
        resolver_arguments(edit)
        if operation != 'remove':
            edit.add_argument('--version', required=True, help='Exact native module version, including v prefix')
            edit.add_argument('--path', type=Path, help='Explicit local replacement for this exact requirement')
    lock = commands.add_parser('lock', help='Explicitly select native go.mod/go.sum in an owned fetch stage')
    lock.add_argument('project', type=Path)
    resolver_arguments(lock)
    lock.add_argument('--tag', action='append', default=[])
    lock.add_argument('--proxy-config', type=Path)
    lock.add_argument('--offline-sdk', action='store_true', help='Use only the authenticated installed Go cache')
    lock.add_argument('--keep-direct', action='store_true', help='Retain new direct declarations before first import')
    resolve_ = commands.add_parser("resolve", help="Explicitly fetch and capture a locked native module graph")
    resolve_.add_argument("project", type=Path)
    resolve_.add_argument("--candidate", type=Path, required=True)
    resolver_arguments(resolve_)
    resolve_.add_argument("--tag", action="append", default=[])
    resolve_.add_argument("--proxy-config", type=Path)
    resolve_.add_argument('--offline-sdk', action='store_true', help='Use only the authenticated installed Go cache')
    review = commands.add_parser("review-lock", help="Accept an exact reviewed immutable Go module closure")
    review.add_argument("project", type=Path)
    review.add_argument("--candidate", type=Path, required=True)
    review.add_argument("--expect", required=True, help="Exact sha256:<64 hex> of reviewed candidate bytes")
    status = commands.add_parser("dependencies", help="Verify captured Go inputs offline")
    status.add_argument("project", type=Path)
    generator = commands.add_parser('generator-request', help='Capture an exact request for an explicitly selected source generator')
    generator.add_argument('project', type=Path)
    generator.add_argument('--candidate', type=Path, required=True)
    generator.add_argument('--tool', type=Path, required=True)
    generator.add_argument('--tool-version', required=True)
    generator.add_argument('--inputs', type=Path, required=True)
    generator.add_argument('--arg', action='append', default=[])
    generator.add_argument('--destination', default='src/generated')
    generator.add_argument('--timeout', type=float, default=60)
    generator.add_argument('--maximum-output-bytes', type=int, default=1024 * 1024)
    execute_generator = commands.add_parser('generate', help='Execute an exact approved request and capture its new source files')
    execute_generator.add_argument('project', type=Path)
    execute_generator.add_argument('--candidate', type=Path, required=True)
    execute_generator.add_argument('--expect', required=True, help='Exact sha256:<64 hex> request identity approved for execution')
    for operation in ("test", "watch"):
        command = commands.add_parser(operation, help="Delegate reviewed inputs to the maintained frontend")
        command.add_argument("project", type=Path)
        command.add_argument("--workspace", required=True)
        command.add_argument("--state-root", type=Path)
        command.add_argument("--select", action="append", default=[])
        command.add_argument("--frontend", type=Path)
        command.add_argument("--frontend-sha256")
        command.add_argument("--frontend-timeout", type=int, default=600)
        command.add_argument("--measure-runtime", action="store_true", help="measure selected signed tests on an isolated node")
        if operation == "test":
            guest_authoring_frontend.add_test_arguments(command)
        else:
            command.add_argument("--tool-root")
    compile_ = commands.add_parser("build", help="Compile, validate and package captured Go sources")
    compile_.add_argument("project", type=Path)
    compile_.add_argument("--output", type=Path, required=True)
    compile_.add_argument("--repository", required=True, help="Public operator-asserted source label")
    compile_.add_argument("--contracts-tool", type=Path, default=ROOT / "target/debug/examples/capsule_contracts")
    compile_.add_argument("--packager", type=Path, default=ROOT / "target/debug/examples/package")
    compile_.add_argument("--sdk-module-proxy", type=Path, help="Local Go module proxy for the lock-pinned SDK dependency")
    return parser


def main(argv: list[str] | None = None) -> int:
    command_line = parser()
    args = command_line.parse_args(argv)
    authoring = args.command in {'add', 'update', 'remove', 'lock', 'resolve', 'review-lock', 'dependencies', 'test', 'watch', 'generator-request', 'generate'}
    try:
        if args.command == 'host-test':
            from tools.go_native_authoring import host_test
            return host_test(args.project, args.go, args.installed_go)
        if authoring:
            from tools import go_dependency_authoring as dependencies
            from tools.build_snapshot import canonical
            from tools.dev_workflow import paths
            if args.command in {'test', 'watch'}:
                options = guest_authoring_frontend.frontend_options(command_line, args)
                from tools.guest_dependency_inputs import layout
                owner, _app, _descriptor = layout(args.project, 'go')
                delegated = dependencies.frontend(owner, args.command, workspace=args.workspace,
                    state_root=args.state_root, tool_root=getattr(args, 'tool_root', None),
                    selections=tuple(args.select), environment=getattr(args, 'environment', 'node'))
                delegated.extend(options)
                outcome = guest_authoring_frontend.execute(owner, args.command, delegated,
                    frontend=args.frontend, expected=args.frontend_sha256, timeout_seconds=args.frontend_timeout)
                guest_authoring_frontend.emit(outcome)
                try:
                    dependencies.record(owner, {**outcome.evidence, 'stage': 'go-dependency-' + args.command,
                        'compilerExecution': 'maintained-frontend'})
                except (ValueError, OSError):
                    print('Go dependency frontend receipt unavailable; inspect workspace status.', file=sys.stderr)
                return outcome.exit_code
            if args.command in {'add', 'update', 'remove', 'lock'}:
                from tools import go_native_authoring as native
                with native.resolver(args.project, args.go, args.installed_go) as go:
                    if args.command == 'lock':
                        result = native.create_lock(args.project, go=go, proxy_config=args.proxy_config, tags=args.tag,
                            **({'keep_direct': True} if args.keep_direct else {}),
                            **offline_options(args, go))
                    else:
                        result = native.edit(args.project, args.command, identity=args.identity, go=go,
                                             version=getattr(args, 'version', None), local=getattr(args, 'path', None))
            elif args.command in {'generator-request', 'generate'}:
                from tools import go_generator_authoring as generator
                result = (generator.request(args.project, args.candidate, tool=args.tool,
                            arguments=args.arg, inputs=args.inputs, destination=args.destination,
                            tool_version=args.tool_version, timeout_seconds=args.timeout,
                            maximum_output_bytes=args.maximum_output_bytes)
                          if args.command == 'generator-request'
                          else generator.run(args.project, args.candidate, args.expect))
            elif args.command == 'resolve':
                import os
                from tools.application_dependency_store import DependencyError
                from tools.go_application_dependencies import resolve
                candidate = dependencies.candidate_location(args.project, args.candidate)
                if any(os.path.lexists(candidate.with_name(candidate.name + suffix)) for suffix in ('.receipt.json', '.failed.json')):
                    raise DependencyError('go-dependency-candidate-use-fresh-attempt')
                from tools import go_native_authoring as native
                with native.resolver(args.project, args.go, args.installed_go) as go:
                    lock = resolve(args.project, candidate, go=go, selected={'tags': args.tag},
                                   proxy_config=args.proxy_config, **offline_options(args, go))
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
            result = (create(args.directory, args.template, args.name, runtime_profile=args.runtime_profile,
                             standard_net=args.standard_net,
                             **({'event_profile': args.event_profile} if args.event_profile is not None else {})) if args.command == "new" else
                      build(args.project, args.output, args.contracts_tool, args.packager, args.repository,
                            sdk_module_proxy=args.sdk_module_proxy))
        print(result)
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
        if authoring:
            from tools import go_dependency_authoring as dependencies
            from tools.build_snapshot import canonical
            from tools.dev_workflow import paths
            result = dependencies.failure(args.command, error)
            if (result['reason'].startswith(('go-module-resolver-', 'go-installed-resolver-'))
                    or getattr(args, 'installed_go', False) and result['reason'].startswith(
                        ('guest-tool-', 'managed-tool-', 'go-authoring-invalid-or-unavailable-input'))):
                from tools import go_native_authoring as native
                try:
                    result.update(native.resolver_guidance(args.project))
                except (ValueError, KeyError, TypeError, OSError):
                    result['hint'] = 'Check the project SDK lock and use the matching verified installation.'
            try:
                dependencies.record(args.project, result)
                if args.command == 'resolve' and result['reason'] not in {
                        'dependency-candidate-exists', 'go-dependency-candidate-use-fresh-attempt',
                        'go-candidate-cannot-overwrite-reviewed-input', 'go-candidate-inside-captured-source'}:
                    import os
                    candidate = dependencies.candidate_location(args.project, args.candidate)
                    failed = candidate.with_name(candidate.name + '.failed.json')
                    if not os.path.lexists(failed):
                        paths.write_new(failed, canonical(result) + b'\n')
            except (ValueError, OSError):
                pass
            print(canonical(result).decode(), file=sys.stderr)
            return 1
        print(f"Go capsule authoring failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
