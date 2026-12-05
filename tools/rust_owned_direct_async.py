"""Recognize closed direct-async contracts that use the owned Rust sysroot without logical workers."""
from tools.dev_workflow.common import decode, require
from tools.guest_compatibility_build import interface_names
from tools.rust_capsule_project import read_file
from tools.rust_thread_object_graph import Reader, sections
from tools.rust_single_root_std import MARKER, OPERATIONS

# These canonical ABI intrinsics supply only the callback and waitable machinery
# of the pinned bindings. A reached platform entry must take its qualified route.
CANONICAL = {('$root', name) for name in ('[context-get-0]', '[context-set-0]', '[waitable-set-new]',
    '[waitable-set-drop]', '[waitable-set-poll]', '[waitable-join]')} | {('[export]$root', '[task-cancel]')}


def exported_functions(surface, contracts):
    if surface['imports'] or not surface['exports']:
        return None
    exports = set(surface['exports'])
    functions = {}
    for contract in contracts['contracts']:
        for interface in contract['interfaces']:
            name = interface['id']
            if name in exports:
                entries = interface['functions']
                if not entries or not all(item['asynchronous'] is True for item in entries):
                    return None
                functions[name] = {item['name'] for item in entries}
    return functions if set(functions) == exports else None


class WorkerRequired(ValueError):
    def __init__(self, operations):
        super().__init__('rust-owned-direct-async-requires-worker')
        self.operations = sorted(operation.replace('_', '-') for operation in operations)


def verify_core(module, exports):
    raw = read_file(module, 2 * 1024 * 1024)
    returns = {('[export]' + interface, '[task-return]' + name)
               for interface, functions in exports.items() for name in functions}
    allowed = CANONICAL | returns
    imports = [data for tag, data in sections(raw) if tag == 2]
    require(len(imports) == 1, 'rust-owned-direct-async-core-import-section')
    reader = Reader(imports[0])
    count = reader.number()
    require(0 < count <= 256, 'rust-owned-direct-async-core-import-count')
    actual = set()
    reached = set()
    guards = {'tls_destructor'} | {operation for group in OPERATIONS.values() for _, operation in group}
    for _ in range(count):
        name = (reader.name(), reader.name())
        guarded = name[0] == MARKER and name[1] in guards
        require(reader.byte() == 0 and (guarded or name in allowed), 'rust-owned-direct-async-unqualified-core-import')
        if guarded:
            reached.add(name[1])
        reader.number()  # The normal WebAssembly validator checks the referenced function type.
        actual.add(name)
    require(reader.p == len(reader.raw), 'rust-owned-direct-async-core-import-section')
    if reached:
        raise WorkerRequired(reached)
    require(returns <= actual, 'rust-owned-direct-async-task-return')


def verify_component(commands, wasm, component, expected):
    graph = decode(commands.run('rust-owned-direct-async-wit', wasm, 'component', 'wit', component, '--json'),
                   4 * 1024 * 1024)
    resolved = interface_names(graph)
    world, = graph['worlds']
    require(not world['imports'] and set(resolved['exports']) == set(expected),
            'rust-owned-direct-async-emitted-interface')
    for item in world['exports'].values():
        interface = graph['interfaces'][item['interface']['id']]
        package = graph['packages'][interface['package']]['name']
        group, _, version = package.partition('@')
        name = f"{group}/{interface['name']}" + (f'@{version}' if version else '')
        functions = interface['functions']
        require(set(functions) == expected[name] and
                all(value['kind'] == 'async-freestanding' for value in functions.values()),
                'rust-owned-direct-async-emitted-function')
