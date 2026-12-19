"""Execute the maintained six-language guide through the installed command."""
from __future__ import annotations

from importlib import resources
from pathlib import Path
import re
import tomllib

from tools.dev_workflow.common import require
from . import invocations

GUIDE = 'application-recipes.mdx'
LANGUAGES = ('rust', 'c', 'typescript', 'go', 'java', 'dotnet')


def guide():
    packed = resources.files('tools.experience').joinpath(GUIDE)
    source = packed if packed.is_file() else Path(__file__).resolve().parents[2] / 'docs/learn' / GUIDE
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
    authored = b'// Quote prices for one order.\n' + source.read_bytes()
    source.write_bytes(authored)
    inspected = app.call(directory, 'api', 'inspect', '--wit')
    require(inspected['origin'] == 'api.wit' and 'Quote prices' in inspected['wit'], 'owned WIT was dropped')
    prior = directory.parent / 'before-quote.wit'
    with prior.open('xb') as output:
        output.write(authored.replace(b'items: u32', b'items: string'))
    compared = app.call(directory, 'api', 'diff', '--against', str(prior))
    require(compared['comparison']['classification'] == 'breaking' and 'quote-example' in compared['consumers'],
            'incompatible argument or affected test missing from comparison')
    invocations.assertions(app.call(directory, 'test', approve=approve), expected)
    app.call(directory, 'api', 'inline', '--apply')
    require(source.read_bytes() == authored, 'inlining overwrote an author contract')
    require(app.call(directory, 'test', approve=approve)['passed'], 'declared application cases failed')
