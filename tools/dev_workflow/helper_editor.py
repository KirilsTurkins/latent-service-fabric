"""Select binding generators from the exact authenticated compiler. No application deployment."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

from . import (build, captured_inputs, editor_recipe, editor_wire, helper_library, paths,
               process, project, snapshot, state, tool_install, tool_inventory)
from .common import decode, digest, encode, members, require, sha


def generate(root, tools, descriptor, source, record, scratch):
    language = descriptor['language']
    require(language in ('c', 'typescript', 'java', 'dotnet', 'go'), 'unsupported-editor-recipe')
    require(tool_inventory.check(tools, descriptor, 'linux-x86_64'), 'wrong-editor-toolkit')
    work, data = scratch / 'source', scratch / 'data'
    paths.new_directory(data)
    content = {item['path']: paths.read(source, item['path']) for item in record['files']}
    separate = 'capturedInputs' in record
    snapshot.materialize(work, record, content, commit=not separate)
    if separate:
        captured_inputs.copy(source, work, record['capturedInputs'])
        snapshot.commit(work, record)
    if 'latent.project.json' not in content:
        paths.write_new(work / 'latent.project.json', encode(descriptor))
    require(project.load(work)[0] == descriptor, 'editor-project-changed')
    entry = scratch / 'generate.py'
    paths.write_new(entry, editor_recipe.SOURCE.encode())
    env = process.environment(scratch)
    env.update(TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch))
    arguments = [tools / 'sdk/bin/python', '-I', '-B', '-c', helper_library.OFFLINE, entry,
                 tools, scratch, work, data, language]
    result = process.run(list(map(str, arguments)), scratch, env=env, maximum=2 * 1024**2, timeout=480)
    require(result.returncode != 107, 'offline-editor-generation-requires-libseccomp')
    require(result.returncode == 0, 'editor-generation-failed-check-the-pinned-sdk-and-libraries')
    return editor_wire.pack(language, data)


def serve(root, arguments):
    destination = root / 'pending-editor.lsf'
    if 'part' in arguments or 'discard' in arguments:
        return helper_library.read_transfer(root, destination, arguments)
    members(arguments, {'source', 'recipe', 'manifest'})
    saved = state.load(root, 'project.json')
    descriptor = project.validate(saved['descriptor'])
    require(sha(arguments['recipe']) == project.trust_identity(descriptor) == saved['trust']
            and sha(arguments['source']) == saved['snapshot'], 'editor-inputs-changed')
    source = root / 'snapshots' / saved['snapshot'][7:]
    require(str(source) == saved['source'], 'editor-snapshot-location-changed')
    record = decode(paths.read(source, 'snapshot.json'))
    snapshot.validate(record)
    require(record['identity'] == saved['snapshot'], 'editor-snapshot-changed')
    build.unchanged(source, descriptor, record)
    selected, identity = tool_install.inspect(root)
    require(sha(arguments['manifest']) == identity, 'editor-compiler-changed')
    with tempfile.TemporaryDirectory(dir=root, prefix='editor-') as name:
        work = Path(name)
        raw = generate(root, Path(selected['directory']), descriptor, source, record, work)
        require(tool_install.inspect(root) == (selected, identity), 'editor-toolkit-changed')
        result = work / 'prepared.lsf'
        paths.write_new(result, raw)
        with result.open('rb') as stream:
            transfer = helper_library.transfer_identity(stream.fileno())
        os.replace(result, destination)
    return {'size': len(raw), 'key': digest(raw), 'transfer': transfer}
