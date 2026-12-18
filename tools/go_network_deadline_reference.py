"""Exact Go timeout function with explicit clock and provider stand-ins.

This bounded reference is not a live provider, component or signed execution.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re

from tools.owned_test_process import ProcessFailure, run_owned
from tools.test_run import redact

TESTS = 'tools/tests/fixtures/go_network/deadline-test.go.txt'
MATERIALS = ('crates/latent-streams/src/config.rs', 'crates/latent-streams/src/provider.rs',
             'crates/latent-streams/src/connection.rs', 'sdk/go-guest/capabilities/network.go.in',
             'tools/go_guest/network_context.py')
OLD_SHA = '0a35e175a43532dcfb779665cc479f131d964f2e1d92b7e9ce3a09adef81a608'
CASES = ('TestLongDeadlineEntersProviderWithAcceptedArgument',
         'TestNoDeadlineAndExpiredDeadline', 'TestCeilingAndProviderMaximum',
         'TestProviderModelRetainsNarrowerOriginalDeadline')
OPTION = b'''package wit

type Option[T any] struct { Value T; Present bool }
func None[T any]() Option[T] { return Option[T]{} }
func Some[T any](value T) Option[T] { return Option[T]{Value: value, Present: true} }
'''
CLOCK = b'''package faketime

type Duration = int64
type Time struct { Remaining Duration; Empty bool }
const Millisecond = 1000000
func (value Time) IsZero() bool { return value.Empty }
func Until(value Time) Duration { return value.Remaining }
'''


def method(raw: bytes) -> bytes:
    if not isinstance(raw, bytes) or len(raw) > 65536 or b'\r' in raw:
        raise ValueError('go-network-deadline-source-bound')
    rows = re.findall(rb'(?ms)^func lsfStreamTimeout\(deadline time.Time\) \(lsfWit.Option\[uint32\], error\) \{\n.*?^\}', raw)
    if len(rows) != 1:
        raise ValueError('go-network-deadline-method-shape')
    return rows[0]


def projected(raw: bytes) -> bytes:
    return (b'package streamdeadline\n'
            b'import (time "example.invalid/streamdeadline/faketime"; '
            b'lsfWit "example.invalid/streamdeadline/wit"; lsfOS "os"; "errors")\n'
            b'func lsfStreamUnsupported() error { return errors.New("unsupported") }\n'
            + method(raw) + b'\n')


def observed(raw: bytes, old: bool) -> list[str]:
    if not isinstance(raw, bytes) or len(raw) > 1024 * 1024:
        raise ValueError('go-network-deadline-output-bound')
    passed, failed, packages, messages = [], [], [], []
    for line in raw.splitlines():
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError('go-network-deadline-duplicate-field')
                value[key] = item
            return value
        row = json.loads(line, object_pairs_hook=unique)
        if not isinstance(row, dict) or row.get('Package') != 'example.invalid/streamdeadline':
            raise ValueError('go-network-deadline-package')
        action, case = row.get('Action'), row.get('Test')
        if action not in {'start', 'run', 'output', 'pass', 'fail'} or case is not None and case not in CASES:
            raise ValueError('go-network-deadline-unknown-or-skipped')
        if action in {'pass', 'fail'}:
            if case is None:
                packages.append(action)
            else:
                (passed if action == 'pass' else failed).append(case)
        if action == 'output':
            messages.append(row.get('Output', ''))
    if old:
        if (passed or failed != [CASES[0]] or packages != ['fail']
                or not any('provider-timeout-argument-rejected: value=11000' in value for value in messages)):
            raise ValueError('go-network-deadline-old-counterexample-required')
        return failed
    if passed != list(CASES) or failed or packages != ['pass']:
        raise ValueError('go-network-deadline-all-controls-required')
    return passed


def pending_deadline_contract(connection: bytes) -> None:
    """Check the selected pending-operation deadline split, not unrelated Rust text.

    These source controls complement the live provider tests; they do not prove
    physical timing. Read/write deadlines still narrow the original lifetime.
    TCP and TLS readiness both use independent observation windows. A zero
    timeout selects immediate readiness only on Linux.
    """
    rows = re.findall(rb'(?ms)^    fn pending\([^\n]*\n.*?^    \}', connection)
    if len(rows) != 1:
        raise ValueError('go-network-deadline-pending-shape')
    pending = b' '.join(rows[0].split())
    required = (
        b'if timeout.is_some_and(|value| value > 10_000 || (value == 0 && direction != 2)) { '
        b'return Err(error(StreamErrorCode::InvalidInput)); }',
        b'let idle_deadline = state.last_progress + self.idle; '
        b'if now >= self.deadline.min(idle_deadline) { '
        b'return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write)); }',
        b'let mut deadline = if direction < 2 { self.deadline } else { self.deadline.min(idle_deadline) };',
        b'if timeout == Some(0) && !cfg!(target_os = "linux") { '
        b'return Err(error(StreamErrorCode::InvalidInput)); }',
        b'let observation = direction == 2;',
        b'let requested = timeout.map(|value| now + Duration::from_millis(u64::from(value))); '
        b'if !observation { if let Some(requested) = requested { '
        b'deadline = deadline.min(requested); } } '
        b'if now >= deadline { '
        b'return Err(error(StreamErrorCode::Timeout).uncertain(state.attempted_write)); }',
        b'deadline, observation_deadline: if observation { requested } else { None }, '
        b'observation_immediate: observation && timeout == Some(0),',
    )
    if any(pending.count(marker) != 1 for marker in required):
        raise ValueError('go-network-deadline-pending-drift')
    # The exception must not move to Go's read or write operation. Checking the
    # actual caller bindings also prevents a direction renumbering from passing.
    def method_body(name):
        pattern = rb'(?ms)^    fn ' + name + rb'(?:<[^\n()]+>)?\([^\n]*\n.*?^    \}'
        matches = re.findall(pattern, connection)
        if len(matches) != 1:
            raise ValueError('go-network-deadline-pending-directions')
        return matches[0]

    callers = (b'read', b'write_from', b'ready')
    if re.search(rb'(?m)^    fn (?:read_with|write_with)<', connection):
        # Both blocking entry points must pass the caller's timeout and disable
        # would-block handling before the shared v1/v2 code acquires Pending.
        for method, forwarded in (
                (b'read', b'self.read_with(maximum, timeout, std::convert::identity, None)'),
                (b'write_from', b'self.write_with(maximum, timeout, produce, std::convert::identity, None)')):
            body = method_body(method).split(b'{', 1)[-1].rsplit(b'}', 1)[0].strip()
            if body != forwarded:
                raise ValueError('go-network-deadline-pending-directions')
        callers = (b'read_with', b'write_with', b'ready')

    for direction, method in enumerate(callers):
        body = method_body(method)
        marker = f'let pending = self.connection.pending({direction}, timeout)?;'.encode()
        if body.count(marker) != 1 or body.count(b'self.connection.pending(') != 1:
            raise ValueError('go-network-deadline-pending-directions')


def contract(template: bytes, materials: dict[str, bytes]) -> None:
    """Fail closed if the selected provider or unchanged context port drifts."""
    if set(materials) != set(MATERIALS) or any(not isinstance(v, bytes) or len(v) > 1024 * 1024 for v in materials.values()):
        raise ValueError('go-network-deadline-materials')
    config = materials[MATERIALS[0]]
    provider = materials[MATERIALS[1]]
    connection = materials[MATERIALS[2]]
    facade = materials[MATERIALS[3]]
    context = materials[MATERIALS[4]]
    required = ((config, b'self.limits.absolute_timeout_millis > 10_000'),
                (provider, b'let original = session.deadline()?;'),
                (provider, b'self.inner.config.limits.absolute_timeout_millis'),
                (provider, b'if timeout == 0 || timeout > 10_000'),
                (provider, b'deadline = deadline.min(now + Duration::from_millis(u64::from(timeout)));'),
                (connection, b'deadline: deadline.min(validity),'),
                # Only duplex transfers follow positive progress. Keep one
                # accepted operation across idle wakeups and recheck at return.
                (connection, b'let deadline = pending.deadline.min(call_deadline);'),
                (connection, b'let operation = wait_current(self.call.io(), deadline, future);'),
                (connection, b'tokio::pin!(operation);'),
                (connection, b'let idle = state.last_progress + self.idle;'),
                (connection, b'if Instant::now() >= idle {'),
                (connection, b'let idle = self.current_idle_deadline()?;'),
                (connection, b'tokio::time::sleep_until(idle.into()), if idle < deadline'),
                (connection, b'result = &mut operation => {'),
                (connection, b'self.current_idle_deadline()?;\n                    return Ok(value);'),
                (connection, b'observation_deadline: if observation { requested } else { None }'),
                (connection, b'let lifetime = pending.deadline.min(call_deadline).min(connection.call.io().deadline());'),
                (connection, b'let result = if pending.observation_immediate {'),
                (connection, b'pending.socket.ready_now(selected).inspect_err('),
                (connection, b'pending.observation_deadline.filter(|value| *value < lifetime)'),
                (connection, b'if Instant::now() >= observation {'),
                (connection, b'() = tokio::time::sleep_until(observation.into()) => {'),
                (connection, b'value = connection.wait(&pending, call_deadline, pending.socket.ready(selected)) => {'),
                (facade, b'r := raw.ConnectContext(ctx, request)'),
                (context, b'witAsync.SubtaskWaitContext(ctx, uint32('))
    if any(source.count(marker) != 1 for source, marker in required):
        raise ValueError('go-network-deadline-provider-or-context-drift')
    try:
        pending_deadline_contract(connection)
    except ValueError as failure:
        # Keep the contract's public refusal category and the scoped cause.
        raise ValueError('go-network-deadline-provider-or-context-drift') from failure
    dial = re.findall(rb'(?ms)^func lsfStreamDial\(ctx context.Context, d \*Dialer, network, address string\) \(Conn, error\) \{\n.*?^\}', template)
    if (len(dial) != 1 or b'if err := ctx.Err(); err != nil' not in dial[0]
            or b'lsfNetwork.ConnectContext(ctx,' not in dial[0]):
        raise ValueError('go-network-deadline-dial-context-drift')


def qualify(output: Path, compiler: Path, environment: dict, old: bytes,
            current: bytes, tests: bytes) -> dict:
    old_hash = hashlib.sha256(method(old)).hexdigest()
    if old_hash != OLD_SHA:
        raise ValueError('go-network-deadline-counterexample-preimage')
    if not isinstance(tests, bytes) or len(tests) > 65536:
        raise ValueError('go-network-deadline-fixture-bound')
    results = {}
    for name, source in (('deadline-old', old), ('deadline-current', current)):
        module = output / name
        module.mkdir()
        (module / 'go.mod').write_bytes(b'module example.invalid/streamdeadline\n\ngo 1.27.5\n')
        (module / 'deadline.go').write_bytes(projected(source))
        (module / 'deadline_test.go').write_bytes(tests)
        (module / 'wit').mkdir()
        (module / 'wit/option.go').write_bytes(OPTION)
        (module / 'faketime').mkdir()
        (module / 'faketime/time.go').write_bytes(CLOCK)
        args = [str(compiler), 'test', '-json', '-timeout=10s', '-count=1']
        if name == 'deadline-old':
            args += ['-run', '^' + CASES[0] + '$']
        args.append('.')
        def retain(result):
            if result is not None:
                (output / (name + '.stdout.log')).write_bytes(result.output)
                (output / (name + '.stderr.log')).write_bytes(redact(result.stderr.decode('utf-8', 'replace')).encode())
        try:
            result = run_owned(args, cwd=module, env=environment, timeout=120,
                               maximum=1024 * 1024, separate_stderr=True)
        except ProcessFailure as failure:
            retain(failure.result)
            raise
        retain(result)
        if result.returncode != (1 if name == 'deadline-old' else 0):
            raise ValueError('go-network-deadline-unexpected-command-outcome:' + name)
        results[name] = observed(result.output, name == 'deadline-old')
    return {'schemaVersion': 'latent.go.network-deadline.reference.v1', 'status': 'passed',
            'oldMethodSha256': old_hash, 'currentMethodSha256': hashlib.sha256(method(current)).hexdigest(),
            'fixtureSha256': hashlib.sha256(tests).hexdigest(), 'outcomes': results,
            'evidenceKind': 'exact-method-with-clock-and-provider-doubles',
            'signedGuestExecuted': False, 'liveProviderExecuted': False,
            'exactWallClockDeadlineGuaranteed': False}
