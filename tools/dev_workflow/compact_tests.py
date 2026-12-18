"""Readable test cases projected to the existing node and portable test engine."""
from __future__ import annotations

from copy import deepcopy
import json
import re

from . import scenarios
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


def render(files: dict[str, bytes]) -> bytes:
    document = scenarios.validate(decode(files[SCENARIOS]), 'node')
    rows = []
    for case in document['scenarios']:
        if automatic(case):
            continue
        rows.extend(['[[case]]', 'name = ' + quoted(case['id'])])
        args = decode(files[case['input']])
        if len(args) == 1 and isinstance(args[0], str) and len(args[0]) > 512 and len(set(args[0])) == 1:
            rows.extend(['args = ' + literal([args[0][0]]), f'repeat = {len(args[0])}'])
        else:
            rows.append('args = ' + literal(args))
        expect = case['expect']
        if 'payload' in expect:
            result = decode(files[expect['payload']])
            variant = 'ok' if expect['category'] == 'success' else 'err'
            require(len(result) == 1 and set(result[0]) == {variant}, 'unrecognized test result')
            rows.append(('returns' if variant == 'ok' else 'error') + ' = ' + literal(result[0][variant]))
        else:
            rows.append('outcome = ' + quoted(expect['category']))
        rows.append('')
    return '\n'.join(rows).encode()


def check_type(value, expected):
    return type(value) is expected and (expected is not int or 0 <= value < 2**32)


def project_case(spec: Spec, files: dict[str, bytes], index: int, authored: dict, base: dict) -> dict:
    fields(authored, ('name', 'args'), ('returns', 'error', 'outcome', 'repeat'), name='case')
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
    else:
        params, result = SIGNATURES[spec.template]
        require(len(params) == len(args) and all(check_type(v, t) for v, t in zip(args, params)),
                'arguments must match ' + case['function'] + '(' + ', '.join(t.__name__ for t in params) + ')')
        require(len(authored.keys() & {'returns', 'error'}) == 1 and 'outcome' not in authored,
                'choose either returns or error')
        good = 'returns' in authored
        value = authored['returns' if good else 'error']
        require(check_type(value, result if good else str), 'unexpected result type or value outside the WIT range')
        case['input'] = f'tests/{index}-input.json'
        case['expect'] = {'category': 'success' if good else 'declared-error',
                          'payload': f'tests/{index}-expected.json'}
        files[case['input']] = payload(args)
        files[case['expect']['payload']] = payload([{'ok' if good else 'err': value}])
    return case


def expand(spec: Spec, files: dict[str, bytes], raw: bytes) -> list:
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
            case = project_case(spec, files, i, row, base)
            require(case['id'] not in seen and not automatic(case), 'duplicate or reserved test name')
            seen.add(case['id'])
            tests.append(case)
        except DevError as exc:
            line = offsets[i] if i < len(offsets) else 1
            raise DevError(f'{CASES}:{line}: {exc.code}') from None
    tests.extend(inherited)
    for case in tests:
        case['service'] = spec.service
    plan['scenarios'] = tests
    files[SCENARIOS] = encode(scenarios.validate(plan, 'node'))
    return tests
