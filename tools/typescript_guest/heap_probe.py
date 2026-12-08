"""Build a private profiling SDK from the production engine and its allocator."""
from pathlib import Path
import shutil
import tempfile

from tools.rust_capsule_project import ROOT, digest, fresh, read_file, write_json
from tools.typescript_guest import build, project

PROBE = 'sdk/typescript-guest/probes/heap'
NATIVE = 'sdk/typescript-guest/activation/native_import_globals.cpp'
FRONTEND = 'tools/typescript_guest/componentize.mjs'


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('typescript-heap-probe-source-shape')
    return source.replace(before, after, 1)


def stage(output: Path) -> Path:
    """Keep the original SDK, engine and compiler envelope available to normal projects."""
    output = fresh(output)
    root = fresh(output / 'sdk-source')
    # Native compilation and authoring are executed in a new interpreter rooted
    # here. Only this SDK copy accepts the measured engine's source identities.
    shutil.copytree(ROOT / 'tools', root / 'tools',
                    ignore=shutil.ignore_patterns('__pycache__', 'node_modules', 'tests', 'ci'))
    for relative in ('sdk/typescript-guest', 'wit'):
        shutil.copytree(ROOT / relative, root / relative, ignore=shutil.ignore_patterns('node_modules', '__pycache__'))
    files = project.authoring_inputs(ROOT)
    for name in build.RECIPE:
        files.setdefault(name, read_file(ROOT / name))
    for name, data in files.items():
        path = root / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    original_native = read_file(ROOT / NATIVE)
    observer = read_file(ROOT / PROBE / 'measure.cpp')
    function = b'     !JS_DefineFunction(cx,bridge,"backingFreeCount",backingFreeCount,0,0) ||'
    native = replace_once(original_native, function,
                          b'     !JS_DefineFunction(cx,bridge,"measureHeap",measure_engine_heap,0,0) ||\n' + function)
    (root / NATIVE).write_bytes(observer + b'\n' + native)
    original_frontend = read_file(ROOT / FRONTEND)
    anchor = b'      generatedBindings = applicationRealmImportPromises(generatedBindings);'
    injection = b"""
      const capture = 'const __lsfImports = contentGlobal.__lsfAsyncImportBridge;';
      if (generatedBindings.split(capture).length !== 2) throw Error('heap-probe-private-bridge');
      generatedBindings = generatedBindings.replace(capture, capture +
        " Object.defineProperty(contentGlobal, '__lsfMeasureEngineHeap', {value: __lsfImports.measureHeap});");
"""
    (root / FRONTEND).write_bytes(replace_once(original_frontend, anchor, anchor + injection))
    write_json(output / 'profiling-source.json', {
        'profile': 'typescript-spidermonkey-heap-observation-v1',
        'originalNative': digest(original_native), 'profilingNative': digest(read_file(root / NATIVE)),
        'originalFrontend': digest(original_frontend), 'profilingFrontend': digest(read_file(root / FRONTEND)),
        'nativeObserver': digest(observer), 'application': digest(read_file(ROOT / PROBE / 'main.ts')),
    })
    return root


def sample(value, memory_budget):
    fields = ('gcUsedBytes', 'gcUnusedBytes', 'gcAdminBytes', 'gcDecommittedBytes', 'gcChunkBytes',
              'nurseryCapacityBytes', 'engineMallocBytes', 'engineNonHeapBytes', 'linearBytes',
              'cStackCapacityBytes', 'cStackFrameDepthBytes')
    if (set(value) != set(fields) or any(type(value[f]) is not int or value[f] < 0 for f in fields)
            or not 0 < value['gcUsedBytes'] <= value['linearBytes'] <= memory_budget
            or not 0 < value['cStackFrameDepthBytes'] <= value['cStackCapacityBytes'] <= value['linearBytes']
            or not 0 < value['engineMallocBytes'] <= value['linearBytes']):
        raise ValueError('typescript-heap-probe-invalid-physical-measurement')
    return value


def compare_capture(before, held):
    # The allocator distributes JS objects and their data across different
    # upstream categories. GC chunks and the surrounding linear allocation overlap.
    keys = ('gcUsedBytes', 'engineMallocBytes', 'engineNonHeapBytes')
    growth = sum(held[key] - before[key] for key in keys)
    if growth < 4 * 1024 * 1024:
        raise ValueError('typescript-heap-probe-missing-reachable-buffer')
    return growth


def build_component(installation, engine, splicer, native, output):
    import json
    from tools.qualify_typescript_fetch_component import project as fetch_project
    with tempfile.TemporaryDirectory(prefix='lsf-engine-heap-project-') as name:
        app = fetch_project(Path(name) / 'application')
        wit = read_file(ROOT / 'sdk/typescript-guest/probes/fetch-runtime/world.wit')
        (app / 'wit/world.wit').write_bytes(wit)
        source = read_file(ROOT / PROBE / 'main.ts')
        (app / 'src/main.ts').write_bytes(source)
        lock = app / 'sdk-lock.json'
        value = json.loads(read_file(lock))
        value['template'].update(sourceDigest=digest(source), witDigest=digest(wit))
        lock.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
        return build.build(app, output, native / 'capsule_contracts', native / 'package',
            'https://github.com/KirilsTurkins/latent-service-fabric', tools=installation,
            runtime_engine=engine / 'engine.wasm', runtime_engine_receipt=engine / 'engine-input.json',
            runtime_splicer=splicer / 'splicer', runtime_splicer_receipt=splicer / 'splicer-input.json')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Build the closed heap measurement application with its profiling SDK.')
    for key in ('tools', 'engine', 'splicer', 'native', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    opt = parser.parse_args()
    build_component(opt.tools, opt.engine, opt.splicer, opt.native, opt.output)
