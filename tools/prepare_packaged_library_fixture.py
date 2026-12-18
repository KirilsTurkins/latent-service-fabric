"""Prepare an outside-library greeting project from an initialized packaged SDK template."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'packaged-library-workflows'
LANGUAGES = ('c', 'typescript', 'java', 'dotnet')


def prepare(language, template, upstream, output):
    template = template.resolve(strict=True)
    upstream = upstream.resolve(strict=True)
    output = output.resolve()
    if template == output or template in output.parents or output.exists():
        raise ValueError('the output must be new and outside the template')

    fixture = FIXTURES / language
    project = json.loads((template / 'latent.project.json').read_bytes())
    selection = json.loads((fixture / 'fixture.json').read_bytes())
    if project['language'] != language or project['service'] != 'examples/my-greeting':
        raise ValueError('use the initialized greeting template for the selected language')
    material = {}
    for original, identity in selection['files'].items():
        source = (upstream / original).read_bytes()
        if hashlib.sha256(source).hexdigest() != identity['sha256']:
            raise ValueError(f'upstream source digest differs for {original}')
        material[identity['target']] = source

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staging = Path(temp) / 'project'
        staging.mkdir()
        shutil.copyfile(template / 'latent.project.json', staging / 'latent.project.json')
        if (template / '.gitignore').is_file():
            shutil.copyfile(template / '.gitignore', staging / '.gitignore')
        for directory in ('app', 'tests'):
            shutil.copytree(template / directory, staging / directory)
        entry = staging / 'app/src' / selection['entry']
        if not entry.is_file():
            raise ValueError('the template entry point differs from the qualified project')
        entry.write_bytes((fixture / entry.name).read_bytes())
        for relative, source in material.items():
            path = staging / 'app/src' / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as target:
                target.write(source)
        for relative, payload in selection['payloads'].items():
            data = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            (staging / relative).write_bytes(data)
        shutil.copyfile(fixture / 'scenarios.json', staging / 'tests/scenarios.json')
        staging.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', required=True, choices=LANGUAGES)
    parser.add_argument('--template', type=Path, required=True, help='freshly initialized greeting project')
    parser.add_argument('--upstream', type=Path, required=True, help='source tree of the recorded upstream revision')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.language, args.template, args.upstream, args.output)


if __name__ == '__main__':
    main()
