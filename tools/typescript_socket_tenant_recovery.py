"""Run a second signed TypeScript deployment after node:tls rejects its peer."""
from tools import resource_tenant_node as tenants
from tools.java_checkpoint_gc_fixture import ACTIVATION, CLOCKS
from tools.java_resource_runtime_node import OPERATIONS, _grant
from tools.phase2_operator_process import read_json, require
from tools.rust_capsule_node import call
from tools.socket_client_tenant_recovery import ResourceService
from tools.typescript_guest import build, project
from tools.typescript_guest.runtime_profile import IMPORT_PROFILE


def build_resource(directory, work, fixture, args):
    app = project.create(work / 'foreign-client', 'greeting', runtime_profile=IMPORT_PROFILE)
    wit = app / 'wit/world.wit'
    original = wit.read_bytes()
    require(original.count(b'greet: func(') == 1, 'foreign-typescript-original-greeting')
    wit.write_bytes(original.replace(b'greet: func(', b'greet: async func('))
    (app / 'src/main.ts').write_bytes((fixture / 'foreign.ts').read_bytes())
    artifact = build.build(app, directory, args.native / 'capsule_contracts', args.native / 'package',
        'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools,
        runtime_engine=args.runtime_engine, runtime_engine_receipt=args.runtime_engine_receipt,
        runtime_splicer=args.runtime_splicer, runtime_splicer_receipt=args.runtime_splicer_receipt)
    imports = read_json(artifact / 'capsule.json')['imports']
    require(len(imports) == 3 and all(not row['optional'] for row in imports)
            and {row['contract'] for row in imports} == {*CLOCKS, ACTIVATION}, 'foreign-typescript-clock-imports')
    return artifact


class TimerService(ResourceService):
    def __init__(self, client, node, work, output, signed, artifact, primary):
        super().__init__(client, node, work, output, signed, artifact, primary,
                         argument_prefix='', activation_prefix='typescript-foreign-',
                         component_limit=32 * 1024 * 1024)
        denied = call(self.client, self.target, 'greeting', 'greet', ['first'], 'typescript-foreign-no-grants')
        tenants.require_denied_before_guest(denied)
        self.denied = denied['response']['error']['code']
        publication = self.target['publication']
        self.target = tenants.install_grants(self.client, node, self.source, publication, self.target,
                                             list(CLOCKS), 'typescript', 'foreign')
        self.target = _grant(self.client, node, self.source, publication, self.target, 'foreign',
            capability=ACTIVATION, name='activation', profile='activation-owned-v1', kind='clock',
            operations=OPERATIONS, service='foreign-activation')
        require({row['capability'] for row in self.target['grants']} == {*CLOCKS, ACTIVATION},
                'foreign-typescript-runtime-grants')

    def after_tls_rejection(self, exchanges):
        before = exchanges.accepted, list(exchanges)
        for phase, argument in (('after-tls-rejection', 'first'), ('trap-after-tls', 'trap'),
                                ('fresh-after-trap', 'fresh')):
            expected = None if argument == 'trap' else argument + ':76-83-70'
            self.observe([exchanges.listener], phase, argument, expected)
            require((exchanges.accepted, list(exchanges)) == before, 'foreign-typescript-peer-contact')

    def finish(self):
        return {**super().finish(), 'withoutGrants': self.denied}
