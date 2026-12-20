"""Execute the maintained six-language guide through the installed command."""
from __future__ import annotations

from importlib import resources
from pathlib import Path
import re
import tomllib

from tools.dev_workflow.common import require
from . import invocations

GUIDE = 'application-recipes.mdx'
ACCESS = 'application-access.md'
LANGUAGES = ('rust', 'c', 'typescript', 'go', 'java', 'dotnet')


def guide(name=GUIDE):
    packed = resources.files('tools.experience').joinpath(name)
    section = 'learn' if name == GUIDE else 'how-to'
    source = packed if packed.is_file() else Path(__file__).resolve().parents[2] / 'docs' / section / name
    return source.read_text(encoding='utf-8')


def example(language):
    text = guide()
    key = 'csharp' if language == 'dotnet' else language
    require(language in LANGUAGES, 'unknown walkthrough')
    pattern = r'Open `(src/[A-Za-z0-9_/.]+)`\.\n\n```' + key + r'\n(.+?)^```$'
    ((name, body),) = re.findall(pattern, text, re.S | re.M)
    require('..' not in name and not name.startswith('/'), 'invalid guide path')
    (cases,) = re.findall(r'^```toml\n(.+?)^```$', text, re.S | re.M)
    selected = tomllib.loads(cases)['case']
    require(selected == [
        {'name': 'quote-example', 'operation': 'quote', 'args': [42], 'returns': 126},
        {'name': 'large-order', 'operation': 'quote', 'args': [1001], 'error': 'At most 1000 items'}],
        'quote example changed')
    return name, body.encode(), cases.encode()


def implement(directory, language):
    name, body, examples = example(language)
    require((directory / name).is_file(), 'documented handler is missing')
    test = directory / 'tests/cases.toml'
    text = test.read_bytes()
    marker = b'[[case]]\nname = "quote-example"'
    require(text.count(marker) == 1, 'scaffold and guide no longer agree')
    (directory / name).write_bytes(body)
    test.write_bytes(text.split(marker)[0] + examples)
    return {name, 'lsf.toml', 'tests/cases.toml'}


def inspect_authored(app, directory, resolved):
    # The export omits the SDK's imports. A language that needs them
    # reconstructs the resolved world. Comments belong to the author's file.
    source = directory / 'api.wit'
    original = source.read_bytes()
    require(original.count(b'items: u32') == 1, 'quote argument missing from export')
    authored = b'// Quote prices for one order.\n' + original.replace(b'items: u32', b'quantity: u32')
    source.write_bytes(authored)
    inspected = app.call(directory, 'api', 'inspect', '--wit')
    require(inspected['origin'] == 'api.wit' and 'quantity: u32' in inspected['wit']
            and inspected['runtimeImports'] == resolved['runtimeImports']
            and source.read_bytes() == authored, 'authored interface or locked imports changed')
    return authored


def quote(app, directory, language, history, approve):
    change = ['api', 'add', 'quote', '--arg', 'items:u32', '--returns', 'u32']
    app.call(directory, *change)
    history.capture('api-preview')
    app.call(directory, *change, '--apply')
    actual = app.call(directory, 'api', 'inspect', '--exact')
    require('quote' in str(actual), 'new exported function missing')
    changed = implement(directory, language)
    expected = ['echo-example', 'quote-example', 'large-order']
    if language in ('go', 'java', 'dotnet'):
        expected.extend(['greeting-runtime-denied', 'greeting-after-runtime-denial'])
    history.cases = len(expected)
    history.commit('application-interface', changed)
    invocations.assertions(app.call(directory, 'test', approve=approve), expected)
    invocations.reply(app.call(directory, 'run', '--operation', 'quote', '42', approve=approve), 126)
    history.capture('guide-reply')
    app.call(directory, 'api', 'export', 'api.wit', '--use', '--apply')
    require((directory / 'api.wit').is_file(), 'explicit WIT missing')
    source = directory / 'api.wit'
    authored = inspect_authored(app, directory, actual)
    prior = directory.parent / 'before-quote.wit'
    with prior.open('xb') as output:
        output.write(authored.replace(b'quantity: u32', b'quantity: string'))
    compared = app.call(directory, 'api', 'diff', '--against', str(prior))
    require(compared['comparison']['classification'] == 'breaking' and 'quote-example' in compared['consumers'],
            'incompatible argument or affected test missing from comparison')
    invocations.assertions(app.call(directory, 'test', approve=approve), expected)
    app.call(directory, 'api', 'inline', '--apply')
    require(source.read_bytes() == authored, 'inlining overwrote an author contract')
    require(app.call(directory, 'test', approve=approve)['passed'], 'declared application cases failed')


def scoped_inputs():
    section = guide(ACCESS).split('## Try a scoped outbound request\n', 1)[1].split('\n## ', 1)[0]
    [(kind1, manifest), (kind2, handler), (kind3, cases)] = re.findall(
        r'^\x60{3}(ts|toml)\n(.+?)^\x60{3}$', section, re.S | re.M)
    require((kind1, kind2, kind3) == ('toml', 'ts', 'toml') and
            tomllib.loads(manifest)['resource'][0]['path'] == 'public/rate.txt', 'price card guide changed')
    return manifest.encode(), handler.encode(), cases.encode()


def scoped_request(app, work, approve):
    """Take the same static price card, explicit grant and failing path as the guide."""
    directory = work / 'rates'
    app.call(work, 'new', 'rates', '--lang', 'typescript')
    manifest, handler, cases = scoped_inputs()
    with (directory / 'lsf.toml').open('ab') as out:
        out.write(b'\n' + manifest)
    (directory / 'src/main.ts').write_bytes(handler)
    (directory / 'tests/cases.toml').write_bytes(cases)
    (directory / 'assets').mkdir()
    asset = directory / 'assets/rate.txt'
    missing = app.call(directory, 'inspect', expect=2)
    require('assets/rate.txt' in missing['code'], 'missing asset was not identified')
    asset.write_bytes(b'USD 25\n')
    lock = (directory / 'lsf.lock').read_bytes()

    def status():
        row, = app.call(directory, 'access', 'status')['access']
        require(row['name'] == 'http' and row['scope'] == 'GET rates /usd', 'grant wider than the request')
        return row['status']

    require(status() == 'missing', 'the checkout arrived with HTTP privileges')
    binding = ['access', 'bind', '--allow', 'http', '--http-port', '18757']
    app.call(directory, *binding)
    require(status() == 'missing', 'a preview granted access')
    app.call(directory, *binding, '--apply')
    app.call(directory, 'review')
    observed = app.call(directory, 'test', approve=(*approve, 'access'))
    invocations.assertions(observed, ['usd', 'other', 'fresh'])
    require(status() == 'granted', 'no effective access for this build')
    app.call(directory, 'access', 'revoke', 'http', '--apply')
    blocked = app.call(directory, 'test', expect=2)
    require('required access' in blocked['code'] and status() == 'missing', 'revoked fixture reused')
    require((directory / 'lsf.lock').read_bytes() == lock, 'fixture changes rewrote the project lock')
    return {'allowed': 2, 'denied': 1, 'revoked': True}
