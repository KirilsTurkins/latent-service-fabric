"""State-only application adapter using the selected transaction ABI.

Only the authenticated aggregate template is translated. User code is a
separate application input. No attempt is made to strip effects from it.
The compiler and deployment owner verify the emitted imports independently.
"""
from __future__ import annotations

from . import compact_languages as language, transaction_profile
from .common import decode, digest, encode, require

TEMPLATE = 'transactional-aggregate'
PROFILE = transaction_profile.COUNTER_PROFILE
RULES = {
    'c': ('src/rules.h', '''#include <stdbool.h>
#include <stdint.h>

static bool accept_update(uint32_t delta, bool reject) {
    return delta > 0 && !reject;
}
'''),
    'rust': ('src/lib.rs', '''pub fn accept_update(delta: u32, reject: bool) -> bool {
    delta > 0 && !reject
}
'''),
    'go': ('src/rules.go', '''package counter

func AcceptUpdate(delta uint32, reject bool) bool {
	return delta > 0 && !reject
}
'''),
    'typescript': ('src/rules.ts', '''export function acceptUpdate(delta: number, reject: boolean): boolean {
  return delta > 0 && !reject;
}
'''),
    'java': ('src/app/Rules.java', '''package app;

public final class Rules {
    public static boolean acceptUpdate(long delta, boolean reject) {
        return delta > 0 && !reject;
    }
}
'''),
    'dotnet': ('src/Rules.cs', '''namespace App;

public static class Rules
{
    public static bool AcceptUpdate(uint delta, bool reject) => delta > 0 && !reject;
}
'''),
}


def starter(spec, files):
    name, code = RULES[spec.language]
    return {**language.native_files(spec, files), spec.source + name[3:]: code.encode()}


def one(code, before, after):
    require(code.count(before) == 1, 'installed transaction adapter changed, restore the pinned version')
    return code.replace(before, after)


def adapter(lang, code):
    """Reuse the maintained command/query lifetimes, scan and overflow handling."""
    if lang == 'c':
        code = one(code, '#include "lsf/intents.h"', '#include "lsf/state.h"\n#include "rules.h"')
        code = one(code, 'WRITE_VALUE, STAGE_EVENT,', 'WRITE_VALUE,')
        code = one(code, ' && frame->intent_call.borrow.access == NULL', '')
        code = one(code, '        else lsf_state_call_retire(', '        lsf_state_call_retire(')
        begin = code.index('            frame->phase = STAGE_EVENT;')
        end = code.index('            if (frame->reject)', begin)
        code = one(code[:begin] + code[end:], 'if (frame->reject)', 'if (!accept_update(frame->delta, frame->reject))')
        skip = ('lsf_intent_call_t intent_call;', 'latent_intents_staging_result_', 'lsf_intent_retire(')
    else:
        changes = {
            'go': ('if request.Reject {', 'if !AcceptUpdate(request.Delta, request.Reject) {'),
            'java': ('if (request.reject())', 'if (!app.Rules.acceptUpdate(request.delta(), request.reject()))'),
            'dotnet': ('if (request.reject)', 'if (!global::App.Rules.AcceptUpdate(request.delta, request.reject))'),
            'typescript': ('if (request.reject)', 'if (!acceptUpdate(request.delta, request.reject))'),
            'rust': ('if request.reject {', 'if !accept_update(request.delta, request.reject) {'),
        }
        code = one(code, *changes[lang])
        if lang == 'rust':
            code = one(code, 'intents::Intent, ', '').replace('payload.clone()', 'payload')
        if lang == 'typescript':
            code = "import { acceptUpdate } from './rules.js';\n" + code
        skip = ('approved-event', 'intents/staging', 'lsf/intents"', '/intents.js', 'discard both.')
    code = ''.join(line for line in code.splitlines(keepends=True) if not any(k in line for k in skip))
    require(all(v not in code for v in ('approved-event', 'STAGE_EVENT', 'Intent', 'lsf_intent', 'intents.')),
            'counter template contains an unexpected effect')
    return code


def project(spec, files, authored, descriptor, owner):
    lang = spec.language
    require(spec.tenant == 'examples' and not spec.api and owner['world'] == 'examples:transactional-aggregate/service@1.0.0',
            'the local counter requires the examples transaction contract')
    require(not dict(spec.limits).get('effectCount') and not dict(spec.limits).get('outboundRequests'),
            'state-only counters cannot request dispatch authority')
    owner['limits'].update(effectCount=0, outboundRequests=0)
    files['app/capsule-project.json'] = encode(owner)
    language.native_view(spec, files, authored)
    sources = {'src/' + k[len(spec.source) + 1:]: v for k, v in authored.items() if k.startswith(spec.source + '/')}
    entry = language.ENTRY[lang]
    rules, _ = RULES[lang]
    require(rules in sources and (entry == rules or entry not in sources) and
            all(n.endswith(language.EXTENSIONS[lang]) for n in sources), 'counter handler missing or shadows the adapter')
    code = adapter(lang, language.source(files['app/' + entry]))
    if lang == 'rust':
        code += '\n' + sources.pop(rules).decode()
    if lang == 'go':
        for name, value in list(sources.items()):
            sources[name] = one(value.decode(), 'package counter\n', 'package export_examples_transactional_aggregate_api\n').encode()
    files['app/' + entry] = code.encode()
    files.update({'app/' + name: raw for name, raw in sources.items()})
    world = 'app/wit/world.wit'
    files[world] = one(files[world].decode(), '    import latent:intents/staging@0.1.0;\n', '').encode()
    namespace = 'counter-' + spec.name
    schema = decode(files['app/state-schema.json'])
    schema['namespace'] = namespace
    if spec.state_schema:
        from .compact_model import parse, fields
        authored_schema = parse(authored[spec.state_schema], spec.state_schema)
        fields(authored_schema, ('version', 'key', 'encoding'), (), name=spec.state_schema)
        require(type(authored_schema['version']) is int and 1 <= authored_schema['version'] <= 65535
                and authored_schema['key'] == schema['key']['bytes']
                and authored_schema['encoding'] == schema['value']['encoding'],
                'schema must describe the counter key and unsigned u64 little-endian value')
        schema['version'] = authored_schema['version']
    files['app/state-schema.json'] = encode(schema)
    companion = decode(files['app/transaction-binding.json'])
    companion.update(namespace=namespace, stateSchema=digest(encode(schema)))
    files['app/transaction-binding.json'] = encode(companion)
    descriptor['transactionProfile'] = profile(lang)
    scenarios = decode(files['tests/scenarios.json'])
    for case in scenarios['scenarios']:
        case['transactionCommand' if 'transactionCommand' in case else 'transactionQuery']['namespace'] = namespace
        if 'transactionCommand' in case:
            case['transactionCommand']['expectedEffectCount'] = 0
    files['tests/scenarios.json'] = encode(scenarios)


def profile(language):
    return {'schemaVersion': PROFILE, 'policies': {'state': 'aggregate-state',
                                                   **transaction_profile.runtime_policies(language)}}
