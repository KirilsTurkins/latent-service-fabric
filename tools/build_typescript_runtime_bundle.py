"""Package the source-built import engine and its matching splicer for the offline SDK."""
from pathlib import Path
import argparse
import json
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.rust_capsule_project import read_file
from tools.typescript_guest import runtime_bundle as bundle, runtime_profile
from tools.typescript_guest.import_profile import splicer_files

NOTICES = ('ComponentizeJS-LICENSE', 'Firefox-LICENSE', 'StarlingMonkey-LICENSE')


def assemble(engine: Path, splicer: Path, output: Path) -> None:
    if output.exists() or output.is_symlink() or engine.is_symlink() or splicer.is_symlink():
        raise ValueError('typescript-bundle-requires-real-inputs-and-fresh-output')
    files = {'engine.wasm': read_file(engine / 'engine.wasm', 64 * 1024**2),
             'engine-input.json': read_file(engine / 'engine-input.json', 65536),
             'splicer-input.json': read_file(splicer / 'splicer-input.json', 65536)}
    for origin in (engine, splicer):
        if (origin / 'licenses').is_symlink():
            raise ValueError('typescript-bundle-original-notices-required')
    for name in NOTICES:
        raw = read_file(engine / 'licenses' / name)
        if not raw.strip():
            raise ValueError('typescript-bundle-original-notices-required')
        files['licenses/' + name] = raw
    if files['licenses/ComponentizeJS-LICENSE'] != read_file(splicer / 'licenses/ComponentizeJS-LICENSE'):
        raise ValueError('typescript-bundle-componentize-notice-mismatch')
    for name, raw in splicer_files(splicer / 'splicer').items():
        files['splicer/' + name] = raw
    manifest = {'schemaVersion': bundle.SCHEMA, 'profile': runtime_profile.IMPORT_PROFILE,
                'qualification': 'unknown', 'apiSupport': 'not-evaluated',
                'files': [{'path': name, 'digest': runtime_profile.digest(raw), 'size': len(raw)}
                          for name, raw in sorted(files.items())]}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / 'runtime'
        files[bundle.MANIFEST] = (json.dumps(manifest, sort_keys=True) + '\n').encode()
        for name, raw in files.items():
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(raw)
        bundle.validate(staged)
        staged.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', type=Path, required=True)
    parser.add_argument('--splicer', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assemble(args.engine, args.splicer, args.output)
