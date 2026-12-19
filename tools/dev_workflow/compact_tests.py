"""Readable test cases projected to the existing node and portable test engine."""
from __future__ import annotations

from copy import deepcopy
import json
import re

from . import paths, scenarios
from .common import DevError, decode, encode, identifier, require
from .compact_model import CASES, Spec, fields, parse, quoted

SCENARIOS = 'tests/scenarios.json'
SIGNATURES = {
    'greeting': ((str,), str),
    'word-count': ((str,), int),
    'shipping': ((int, bool), int),
    'task-delay': ((str,), str),
}


def payload(value) -> bytes:
    # The scenario engine compares typed payload bytes, not Python objects.
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def literal(value):
    if isinstance(value, dict):
        return '{ ' + ', '.join(f'{quoted(k)} = {literal(v)}' for k, v in value.items()) + ' }'
    if isinstance(value, list):
        return '[' + ', '.join(map(literal, value)) + ']'
    if isinstance(value, str):
        return quoted(value)
    require(type(value) in (bool, int), 'unsupported test value, retain the original scenario')
    return json.dumps(value)


def automatic(case):
    return 'execution' in case and case['id'].endswith(('-runtime-denied', '-after-runtime-denial'))


def render(files: dict[str, bytes], *, explicit=False, fixtures=None) -> bytes:
    document = scenarios.validate(decode(files[SCENARIOS]), 'node')
    def formatted(value, suffix):
        if fixtures is not None and type(value) is str and len(value.encode()) > 1024:
            name = 'tests/data/' + identifier(case['id']) + '-' + suffix + '.txt'
            fixtures[name] = value.encode()
            return {'file': name}
        return value

    rows = []
    for case in document['scenarios']:
        if automatic(case):
            continue
        rows.extend(['[[case]]', 'name = ' + quoted(case['id'])])
        if explicit:
            rows.append('operation = ' + quoted(case['function']))
        args = decode(files[case['input']])
        if len(args) == 1 and isinstance(args[0], str) and len(args[0]) > 512 and len(set(args[0])) == 1:
            rows.extend(['args = ' + literal([args[0][0]]), f'repeat = {len(args[0])}'])
        else:
            if 'function' in case:
                args = [formatted(value, f'arg-{i}') for i, value in enumerate(args)]
            rows.append('args = ' + literal(args))
        expect = case['expect']
        if 'payload' in expect:
            result = decode(files[expect['payload']])
            variant = 'ok' if expect['category'] == 'success' else 'err'
            require(len(result) == 1 and set(result[0]) == {variant}, 'unrecognized test result')
            rows.append(('returns' if variant == 'ok' else 'error') + ' = ' + literal(formatted(result[0][variant], variant)))
        else:
            rows.append('outcome = ' + quoted(expect['category']))
        rows.append('')
    return '\n'.join(rows).encode()


def example(method):
    args, value = method.example()
    return ('[[case]]\nname = ' + quoted(method.name + '-example') + '\noperation = ' + quoted(method.name)
            + '\nargs = ' + literal(args) + '\nreturns = ' + literal(value) + '\n\n').encode()


def check_type(value, expected):
    return type(value) is expected and (expected is not int or 0 <= value < 2**32)


def project_case(spec: Spec, files: dict[str, bytes], index: int, authored: dict, base: dict,
                 surface=None, sources=None) -> dict:
    fields(authored, ('name', 'args'), ('operation', 'returns', 'error', 'outcome', 'repeat'), name='case')
    case = deepcopy(base)
    case['id'] = identifier(authored['name'])
    args = authored['args']
    require(isinstance(args, list), 'args must be an array')
    if 'repeat' in authored:
        copies = authored['repeat']
        require(type(copies) is int and 1 <= copies <= 16384 and len(args) == 1
                and type(args[0]) is str and len(args[0]) == 1, 'repeat needs a single character and a bounded count')
        args = [args[0] * copies]
    if spec.profile == 'transaction':
        # The operation, mutation scope, expected versions and effect counts belong
        # to the authenticated case. A test file can never turn a read into a write.
        require(set(authored) == {'name', 'args', 'outcome'} and case['id'] == base['id']
                and authored['outcome'] == base['expect']['category'], 'transaction test must retain its scope')
        require(args == decode(files[case['input']]) and payload(args) == payload(decode(files[case['input']])),
                'change a transaction fixture through its operation profile')
        key = 'transactionQuery' if 'transactionQuery' in case else 'transactionCommand'
        case[key]['route'] = spec.name
        if spec.template == 'order-draft' and spec.draft:
            # Keep the application, entity-scoped installation and all six clients in the same scope.
            case[key]['entity'] = spec.draft
    else:
        default = surface.methods[0].name if surface and len(surface.methods) == 1 else case['function']
        function = authored.get('operation', default)
        if surface:
            require('operation' in authored or len(surface.methods) == 1, 'select operation for each case')
            method = surface.operation(function)
            case.update(contract=surface.contract, function=function)
            params, result = method.types
        else:
            require(function == case['function'], 'unknown operation, see lsf inspect')
            params, result = SIGNATURES[spec.template]
        args = [fixture(a, sources, spec) for a in args]
        require(len(params) == len(args) and all(check_type(v, t) for v, t in zip(args, params)),
                'arguments must match ' + case['function'] + '(' + ', '.join(t.__name__ for t in params) + ')')
        require(len(authored.keys() & {'returns', 'error'}) == 1 and 'outcome' not in authored,
                'choose either returns or error')
        good = 'returns' in authored
        value = fixture(authored['returns' if good else 'error'], sources)
        require(check_type(value, result if good else str), 'unexpected result type or value outside the WIT range')
        case['input'] = f'tests/{index}-input.json'
        case['expect'] = {'category': 'success' if good else 'declared-error',
                          'payload': f'tests/{index}-expected.json'}
        files[case['input']] = payload(args)
        files[case['expect']['payload']] = payload([{'ok' if good else 'err': value}])
    return case


def fixture(value, sources, spec=None):
    if not isinstance(value, dict):
        return value
    if spec and set(value) == {'http'}:
        require(any(need.name == 'http' and need.value()['destination'] == value['http']
                    for need in spec.access), 'choose a declared HTTP test destination')
        return 'lsf+fixture://' + value['http']
    fields(value, ('file',), name='fixture')
    name = paths.relative(value['file'])
    require(name.startswith('tests/data/') and sources and name in sources and len(sources[name]) <= 1048576,
            'use a UTF-8 file of up to 1 MiB under tests/data/')
    try:
        return sources[name].decode('utf-8')
    except UnicodeError:
        raise DevError('fixture is not UTF-8') from None


def expand(spec: Spec, files: dict[str, bytes], raw: bytes, surface=None, sources=None) -> list:
    doc = parse(raw, CASES)
    fields(doc, ('case',), name=CASES)
    rows = doc['case']
    require(isinstance(rows, list) and 0 < len(rows) <= 64, f'{CASES}: expected 1 to 64 [[case]] tables')
    plan = decode(files[SCENARIOS])
    original = plan['scenarios']
    ordinary = [case for case in original if not automatic(case)]
    inherited = [case for case in original if automatic(case)]
    if spec.profile == 'transaction':
        require(len(rows) == len(ordinary), f'{CASES}: keep each transaction scenario and its consent scope')
    else:
        for case in ordinary:
            files.pop(case['input'], None)
            files.pop(case['expect']['payload'], None)
    tests, seen = [], set()
    offsets = [i + 1 for i, line in enumerate(raw.decode().splitlines()) if re.match(r'\s*\[\[\s*case\s*\]\]', line)]
    for i, row in enumerate(rows):
        try:
            base = ordinary[i] if i < len(ordinary) else ordinary[0]
            case = project_case(spec, files, i, row, base, surface, sources)
            require(case['id'] not in seen and not automatic(case), 'duplicate or reserved test name')
            seen.add(case['id'])
            tests.append(case)
        except DevError as exc:
            line = offsets[i] if i < len(offsets) else 1
            raise DevError(f'{CASES}:{line}: {exc.code}') from None
    if inherited:
        success = next((case for case in tests if case['expect']['category'] == 'success'), None)
        require(success is not None, f'{CASES}: include a success case for the runtime recovery check')
        for case in inherited:
            case.update(input=success['input'], function=success['function'], contract=success['contract'])
            if case['id'].endswith('-after-runtime-denial'):
                case['expect'] = deepcopy(success['expect'])
    tests.extend(inherited)
    for case in tests:
        case['service'] = spec.service
    plan['scenarios'] = tests
    files[SCENARIOS] = encode(scenarios.validate(plan, 'node'))
    return tests


def locations(raw: bytes):
    document = parse(raw, CASES)
    rows = document.get('case', [])
    headers = [i for i, line in enumerate(raw.decode().splitlines(), 1) if re.match(r'\s*\[\[\s*case\s*\]\]', line)]
    return {case['name']: line for case, line in zip(rows, headers)}


def readable(raw, limit=384):
    try:
        # Keep terminal control characters and newlines escaped. Do not reflect
        # arbitrary platform messages, stack traces or the process environment.
        text = json.dumps(decode(raw, 1048576), ensure_ascii=False, separators=(', ', ': '))
        return text[:limit] + ('...' if len(text) > limit else '')
    except (DevError, TypeError, ValueError):
        return '(unreadable result)'


def observed(root, saved, arguments, run):
    """Use the original invocation's private observer. Never repeat a mismatched call."""
    from . import state
    from .common import HOST_ABI
    mode = arguments.pop('compareValues')
    require(mode in ('errors', 'raw') and saved['descriptor']['hostAbi'] == HOST_ABI
            and set(arguments) == {'environment', 'selection'}, 'stateless application tests required')
    profile = state.load(root, 'test-profile.json')
    fixtures = profile.get('fixtures') or {}
    require(not set(fixtures) - {'runtimeClocks', 'activationRuntime', 'random'},
            'fixture values are private, use the standard scenario report')
    return capture_results(lambda capture: run(root, arguments, diagnostic_observer=capture), mode)


def capture_results(run, mode):
    """Retain a bounded value from this call only, after the execution host confirms cleanup."""
    import base64
    values = {}

    def capture(case_id, result, reaped):
        category = result.get('category')
        if not reaped or category not in ('success', 'declared-error') or len(values) >= 64:
            return
        data = result.get('data') or {}
        value = data if category == 'success' else data.get('declaredError') or {}
        payload = value.get('payload') or {}
        try:
            raw = base64.b64decode(payload.get('data', ''), validate=True)
        except (ValueError, TypeError):
            return
        if not raw or len(raw) > 1048576:
            return
        values[case_id] = {'actual': readable(raw), 'bytes': len(raw)}
        if mode == 'raw' and len(raw) <= 8192:
            values[case_id]['typed'] = decode(raw, 8192)

    result = run(capture)
    for row in result['results']:
        if row['id'] in values and (row['status'] != 'passed' or mode == 'raw'):
            row['observed'] = values[row['id']]
    return result


def explain(view, report):
    cases = {case['id']: case for case in view.cases}
    for row in report['results']:
        case = cases[row['id']]
        row['origin'] = 'runtime' if automatic(case) else CASES
        if row['id'] in view.locations:
            row['line'] = view.locations[row['id']]
        if row['status'] not in ('passed', 'pass'):
            expected = case['expect']
            raw = view.files.get(expected.get('payload'))
            row['expected'] = readable(raw) if raw else expected.get('platformCode', expected['category'])
            row['actual'] = (row.get('observed') or {}).get('actual') or row.get('category') or row.get('reason')
            mode = '--portable ' if report.get('environment') == 'portable' else ''
            row['reproduce'] = 'lsf test ' + mode + row['id']
    return report
