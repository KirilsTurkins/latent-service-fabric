"""Generate a private typed client for one exact workspace edge."""
from __future__ import annotations

from dataclasses import replace
import re

from . import compact_access, compact_bindings as bindings, compact_methods, project
from .common import decode, digest, encode, require


def typescript(target, method):
    _, args, result = bindings.parts('typescript', method)
    params = ', '.join(compact_methods.camel(name) + ': ' + bindings.TYPES['typescript'][kind]
                       for name, kind in method.args)
    public = compact_methods.camel(method.name)
    selected = encode(dict(service=target.spec.service, contract=target.surface.contract,
                           function=method.name, route=target.spec.name)).decode().strip()
    # The wire service takes UTF-8 bytes containing typed WIT values, not
    # a component name for dynamic lookup. Quote non-ASCII code units so
    # no host encoding global is needed at runtime.
    checks = {'u32': 'typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 4294967295',
              'string': 'typeof value === "string"', 'bool': 'typeof value === "boolean"'}
    return ("""import { call as invoke } from '../vendor/lsf/sdk/typescript-guest/capabilities/service.js';

export function """ + public + '(' + params + '): ' + result + r""" {
  const request = JSON.stringify([""" + args + r"""]).replace(/[^\x00-\x7F]/g, c =>
    '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
  if (request.length > 65536) throw 'child request is too large';
  const reply = invoke(""" + selected + r""", new Uint8Array(Array.from(request).map(c => c.charCodeAt(0))),
    'application/vnd.latent.wit-values.v1+json', { priority: 0, metadata: [] });
  if (reply.tag === 'platform-failure') throw reply.val.code;
  const bytes = reply.val.payload;
  if (bytes.length > 65536) throw 'child reply is too large';
  const text = decodeURIComponent(Array.from(bytes).map(b => '%' + b.toString(16).padStart(2, '0')).join(''));
  const envelope = JSON.parse(text);
  if (!Array.isArray(envelope) || envelope.length !== 1) throw 'invalid child reply';
  const body = envelope[0];
  if (reply.tag === 'declared-error') {
    if (typeof body.err !== 'string') throw 'invalid child error';
    throw body.err;
  }
  const value = body.ok;
  if (!(""" + checks[method.result] + """)) throw 'invalid child value';
  return value;
}
""").encode()


def link(view, target, member):
    separate = target.spec.language == 'c'
    require(view.spec.language == 'typescript' and (separate or view.pins.bundle == target.pins.bundle)
            and view.spec.tenant == target.spec.tenant and view.pins.runtime == target.pins.runtime
            and view.pins.source == target.pins.source, 'the isolated call requires a single toolkit release and tenant')
    directory = 'provider' if separate else 'callee'
    require(target.surface and len(target.surface.methods) == 1, 'isolate the called operation in its own public API')
    method = target.surface.operation(member.calls.partition('.')[2])
    require(not target.spec.access and not target.libraries, 'this provider must run without additional grants')
    fixture = dict(service=target.spec.service, deployment=target.spec.name, contract=target.surface.contract,
                   project=directory, recipeSha256=target.recipe,
                   timeoutMillis=min(60000, decode(view.files['app/capsule-project.json'])['limits']['wallTimeLimitMillis'],
                                     decode(target.files['app/capsule-project.json'])['limits']['wallTimeLimitMillis']))
    chosen = compact_access.apply(view, {'call': {'effect': 'allow'}}, child=fixture)
    files = chosen.files.copy()
    binding = 'app/src/lsf-local.ts'
    require(binding not in files, 'lsf-local.ts is reserved for the shared service binding')
    files[binding] = typescript(target, method)
    entries = [p for p in files if p.startswith('app/src/') and p.endswith('.ts') and p != binding]
    bound = False
    for name in entries:
        path = '../' * (name.count('/') - 2) or './'
        text = files[name].decode()
        require(not re.search(r"""['"](?:@lsf/service|latent:service/|.*?/capabilities/service\.js)""", text),
                'use the generated local binding for the selected operation')
        use = r"""(\bfrom\s*['"])@lsf/local(['"])"""
        text, changes = re.subn(use, lambda m: m[1] + path + 'lsf-local.js' + m[2], text)
        bound |= bool(changes)
        files[name] = text.encode()
    require(bound, f'{member.name}: import the selected {method.name} binding from @lsf/local')
    files.update({directory + '/' + p: data for p, data in target.files.items()})
    files[directory + '/latent.project.json'] = encode(target.descriptor)
    descriptor = project.validate({**chosen.descriptor, 'inputRoots': [*chosen.descriptor['inputRoots'], directory]})
    return replace(chosen, descriptor=descriptor, files=files,
                   origins={**chosen.origins, 'callee': member.target, 'interface': digest(target.files['app/wit/world.wit'])})
