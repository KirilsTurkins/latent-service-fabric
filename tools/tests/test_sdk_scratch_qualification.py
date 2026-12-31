"""The additive packet consumes exact observed normal products; it never builds a host."""
import json
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from tools import qualify_sdk_scratch as qualifier
from tools.native_runtime.common import InstallError
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import digest, inventory, write_json


SECURITY_ACTION_PIN_INVERSES = (
    ('KirilsTurkins/lsf-attest-build-provenance', 'd67c304058531c46441ba89c83b3bbe075fd9d00', '16b356100dfe77222eebe783b5e26a565b76055a'),
    ('KirilsTurkins/lsf-deploy-pages', 'f596449d219e8fe3fe62b26b0a4dfc4fbb89334b', '9290f9265d55d382005aa5f300fc4e9d5bb65cb2'),
    ('KirilsTurkins/lsf-rust-cache', '653972653a76770ab9b45cca67e4db8221bed334', '476b290465f7c84db317df6e6a6e2d3c12ea3477'),
    ('KirilsTurkins/lsf-download-artifact', 'fc27fb5305d2042f110912a9d6a2924a98084389', 'f073ba9e3801be93f933866d4c9a748e42157e5f'),
    ('KirilsTurkins/lsf-bytecodealliance-actions/wasm-tools/setup', '1ce6e3461b7d83b4b5a5a6557870b4fdfd4386ce', '9244ec9f4725400c84054e3e6ec97514cadddf53'),
    ('KirilsTurkins/lsf-setup-dotnet', '2382c9e63a3b678b643c7e715d023e7fa42fbbef', 'f5bcdac7f26977ef44527f837688dd86faf648ec'),
    ('KirilsTurkins/lsf-setup-python', 'e0788870ab0f74690a1d3f187ba206c395748aee', '50257733267ef69f611231aad6b77a62adca7140'),
    ('KirilsTurkins/lsf-upload-artifact', 'c37718fd4e24a4c372572ce4f21b3969a72ba8dc', '01d82cc6ae713563e8d04f36a17af500cf82a6a9'),
    ('KirilsTurkins/lsf-setup-node', '791d25988f7dc57f537b82342f7af452cd59cd6a', 'c1136b2d97fe79ef645e9508b2048a222f50a170'),
    ('KirilsTurkins/lsf-setup-java', '8aaa4ea8191b36cb3f394e91d099da0d31dc02c2', 'f041d6677134ada73c077d0c012bd78164b251a7'),
    ('KirilsTurkins/lsf-upload-pages-artifact', 'e6e68b294bf8395e09cb1979426d1b579ef1760d', 'f6fd45bb134f6855d391ed2198e9b3d57d305a05'),
)


def historical_toolchain(value):
    """Restore reviewed tool version and release identities for archived workflow comparisons."""
    pins = (
        ('dtolnay/rust-toolchain@da2b554c362a8fbda0a607a8a294b84449b1f5a4',
         'dtolnay/rust-toolchain@4716b85f2fac3e324e64fa2810f6b5c3905760a5'),
        ('3.13.17', '3.13.5'),
        ('24.22.3', '24.19.0'),
        ('25.0.5.1+2', '25.0.4.1+1'),
        ('25.0.5+100000002.0.LTS', '25.0.4+101.0.LTS'),
        ('9.9.3', '9.1.0'),
        ('4f2135b741f272acc88c168a52202a0a63fceee0cd61ee753da79694cd2b1e4b', 'a17ddd85a26b6a7f5ddb71ff8b05fc5104c0202c6e64782429790c933686c806'),
        ('1.256.0', '1.254.0'),
        ('508962511', '483720667'),
        ('0b488be25c9e8a74dfa09f7eac614a927ea197f389d8fa5a21ffb1c15deb469d', 'd0efb16c9c859137b7ab3e99151c299cd47caee106ed4594561002f7a04945bd'),
        ('73492226bd668e7f1c2763a258e5fbad7e8875c0e40d76a1bb9c8887b3368623', 'cc1f862d69363aac2d4a88f01c414a2dcf10858632d0c0a45e93ff60503979d6'),
        ('5872407', '5862464'),
        ('5872408', '5862465'),
        ('20266752', '20231696'),
        ('114be5245 2026-08-10', 'bb58fdf91 2026-07-20'),
    )
    for current, previous in pins:
        if isinstance(value, bytes):
            current, previous = current.encode('ascii'), previous.encode('ascii')
        value = value.replace(current, previous)
    return value


UPSTREAM_ACTION_HISTORY = (
    ('actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8', 'v4.2.2',
     'KirilsTurkins/lsf-attest-build-provenance@d67c304058531c46441ba89c83b3bbe075fd9d00', 'v4.2.2 + upstream changes + LSF security fixes'),
    ('bytecodealliance/actions/wasm-tools/setup@9152e710e9f7182e4c29ad218e4f335a7b203613', 'v1.1.3',
     'KirilsTurkins/lsf-bytecodealliance-actions/wasm-tools/setup@1ce6e3461b7d83b4b5a5a6557870b4fdfd4386ce', 'v1.1.3 + upstream changes + LSF security fixes'),
    ('actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1', 'v7.0.1',
     'KirilsTurkins/lsf-checkout@4d310727149d3abacc52b5dcb0a1c4d18b345d13', 'v7.0.1 + upstream changes + LSF security fixes'),
    ('actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9', 'v6.1.0',
     'KirilsTurkins/lsf-cache/restore@2571c499f8aa6b4db4b4b5632bea291d6be58dc8', 'v6.1.0 + upstream changes + LSF security fixes'),
    ('actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9', 'v6.1.0',
     'KirilsTurkins/lsf-cache/save@2571c499f8aa6b4db4b4b5632bea291d6be58dc8', 'v6.1.0 + upstream changes + LSF security fixes'),
    ('actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346', 'v5.0.1',
     'KirilsTurkins/lsf-deploy-pages@f596449d219e8fe3fe62b26b0a4dfc4fbb89334b', 'v5.0.1 + upstream changes + LSF security fixes'),
    ('actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333', 'v8.0.2',
     'KirilsTurkins/lsf-download-artifact@fc27fb5305d2042f110912a9d6a2924a98084389', 'v8.0.2 + upstream changes + LSF security fixes'),
    ('Swatinem/rust-cache@d1527c8f67ef9af357290475d4af4b0fab8f12e0', 'v2.9.3',
     'KirilsTurkins/lsf-rust-cache@653972653a76770ab9b45cca67e4db8221bed334', 'v2.9.3 + upstream changes + LSF security fixes'),
    ('actions/setup-dotnet@0f4a354dd5547a28c70b7853dbd95d5b67886e73', 'v6.1.0',
     'KirilsTurkins/lsf-setup-dotnet@2382c9e63a3b678b643c7e715d023e7fa42fbbef', 'v6.0.0 + upstream changes + LSF security fixes'),
    ('actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5', 'v7.1.0',
     'KirilsTurkins/lsf-setup-go@92a5903f5ff2b45e67c517d23c18501025a55a12', 'v7.0.0 + upstream changes + LSF security fixes'),
    ('actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880', 'v6.3.0',
     'KirilsTurkins/lsf-setup-java@8aaa4ea8191b36cb3f394e91d099da0d31dc02c2', 'v6.1.0 + upstream changes + LSF security fixes'),
    ('actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce', 'v7.2.0',
     'KirilsTurkins/lsf-setup-node@791d25988f7dc57f537b82342f7af452cd59cd6a', 'v7.1.0 + upstream changes + LSF security fixes'),
    ('actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0', 'v7.1.0',
     'KirilsTurkins/lsf-setup-python@e0788870ab0f74690a1d3f187ba206c395748aee', 'v7.1.0 + upstream changes + LSF security fixes'),
    ('mlugg/setup-zig@d1434d08867e3ee9daa34448df10607b98908d29', 'v2.2.1',
     'KirilsTurkins/lsf-setup-zig@adb5ed78414674f693e8fe00982f83df9badcdb3', 'v2.2.1 + upstream changes + LSF security fixes'),
    ('actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9', 'v7.0.2',
     'KirilsTurkins/lsf-upload-artifact@c37718fd4e24a4c372572ce4f21b3969a72ba8dc', 'v7.0.2 + upstream changes + LSF security fixes'),
    ('actions/upload-pages-artifact@184611a949513b20f61dfa428290541c8711cfdf', 'v5.0.1',
     'KirilsTurkins/lsf-upload-pages-artifact@e6e68b294bf8395e09cb1979426d1b579ef1760d', 'v5.0.0 + upstream changes + LSF security fixes'),
)


def historical_action_repositories(value):
    # Reconstruct the action references and version comments in archived workflows.
    for current, tag, previous, old_comment in UPSTREAM_ACTION_HISTORY:
        if isinstance(value, bytes):
            current, tag, previous, old_comment = (v.encode("ascii") for v in (current, tag, previous, old_comment))
        if current not in value:
            continue
        pattern = re.escape(current) + (rb'(["\x27]?,? +# )' if isinstance(value, bytes) else r'(["\x27]?,? +# )') + re.escape(tag)
        value = re.sub(pattern, lambda m: previous + m[1] + old_comment, value)
        value = value.replace(current, previous)
    return value


def historical_security_actions(value):
    """Invert only the eleven reviewed security pins before immutable old guards."""
    if type(value) not in (str, bytes):
        raise AssertionError('historical-workflow-exact-current-security-actions-required')
    value = historical_action_repositories(value)
    for action, current_sha, previous_sha in SECURITY_ACTION_PIN_INVERSES:
        prefix = action + '@'
        current, previous = prefix + current_sha, prefix + previous_sha
        terminal = r'(?=$|[\s\x22\x27])'
        if type(value) is bytes:
            prefix, current, previous, terminal = (part.encode('ascii')
                for part in (prefix, current, previous, terminal))
        if prefix not in value:
            continue
        if value.count(prefix) != len(re.findall(re.escape(current) + terminal, value)):
            raise AssertionError('historical-workflow-exact-current-security-actions-required')
        value = value.replace(current, previous)
    return historical_toolchain(value)


def replace_json(path, value):
    path.write_bytes((json.dumps(value, sort_keys=True)+'\n').encode())


def ordinary(root):
    write_json(root/'source-inputs.json', {'source': 'original normal qualification'})
    (root/'native-binaries').mkdir()
    binaries = {}
    for name in qualifier.PRODUCTS:
        path = root/'native-binaries'/name.replace('/', '-')
        path.write_bytes(('observed-'+name).encode())
        binaries[name] = file_identity(path)
    builds = {}
    for name in qualifier.TEMPLATES:
        if name == 'greeting': continue
        directory = root/'builds'/name
        directory.mkdir(parents=True)
        (directory/'component.wasm').write_bytes(('actual-'+name).encode())
        (directory/'source-inputs.json').write_bytes(b'{}\n')
        write_json(directory/'package-source.json', {'layers': [{'source': 'component.wasm'}]})
        package = inventory({item: (directory/item).read_bytes() for item in ('component.wasm', 'package-source.json')})
        (directory/'package-inputs.json').write_bytes(package)
        write_json(directory/'build-observation.json', {'materials': [
            {'name': 'package-inputs', 'digest': digest(package), 'size': len(package)}]})
        builds[name] = {field: file_identity(directory/item)['sha256'] for item, field in (
            ('component.wasm', 'componentDigest'), ('source-inputs.json', 'sourceDigest'),
            ('build-observation.json', 'observationDigest'))}
        write_json(directory/'BUILD-COMPLETE.json', builds[name])
        write_json(directory/'deployment.json', {'original': name})
    (root/'node').mkdir()
    write_json(root/'node/workflow.json', {'status': 'passed', 'language': 'rust',
        'invocations': [{'original': index} for index in range(27)],
        'nodeShutdown': {'reaped': True, 'record': {'clean': True}}})
    record = {'schemaVersion': 'latent.rust-capsule.qualification.v1', 'status': 'passed',
        'sourceIdentityDigest': file_identity(root/'source-inputs.json')['sha256'],
        'binaries': binaries, 'builds': builds,
        'node': {'receiptDigest': file_identity(root/'node/workflow.json')['sha256']}}
    write_json(root/'qualification.json', record)
    return record


class ScratchQualification(unittest.TestCase):
    def test_rust_download_uses_owned_lock_not_workspace_and_keeps_compilation_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'Cargo.toml').write_bytes(b'[workspace]\n')
            (root/'Cargo.lock').write_bytes(b'version = 4\n')
            calls = []
            class Commands:
                def run(self, *arguments): calls.append(arguments)
            before = qualifier.inventory(qualifier.snapshot(root))
            proof = qualifier.locked_dependencies('rust', root, Commands())
            self.assertEqual(calls, [('scratch-locked-dependency-download', 'cargo', 'fetch', '--locked',
                '--manifest-path', root/'Cargo.toml')])
            self.assertNotIn('--target', calls[0])
            self.assertEqual(qualifier.inventory(qualifier.snapshot(root)), before)
            self.assertFalse(proof['compilerExecution'])
            self.assertTrue(proof['subsequentBuildOffline'])
            self.assertEqual(proof['lock'], file_identity(root/'Cargo.lock'))
            with patch('tools.rust_capsule_build.build', return_value=root) as build:
                qualifier.build_component('rust', root, root/'build', {
                    'examples/capsule_contracts': root/'contracts', 'examples/package': root/'package'})
            self.assertEqual(build.call_args.kwargs, {'offline': True})

    def test_changed_lock_or_manifest_during_fetch_is_not_build_input(self):
        for name in ('Cargo.toml', 'Cargo.lock'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root/'Cargo.toml').write_bytes(b'[workspace]\n')
                (root/'Cargo.lock').write_bytes(b'version = 4\n')
                class Commands:
                    def run(self, *_arguments): (root/name).write_bytes(b'changed')
                with self.assertRaisesRegex(RuntimeError, 'locked-download-mutated-source'):
                    qualifier.locked_dependencies('rust', root, Commands())

    def test_other_languages_do_not_acquire_cargo_dependencies(self):
        class Commands:
            def run(self, *_arguments): raise AssertionError('unexpected Cargo')
        for language in ('c', 'go', 'java', 'dotnet'):
            with self.subTest(language=language):
                self.assertIsNone(qualifier.locked_dependencies(language, Path('missing'), Commands()))

    def test_exact_normal_native_companions_and_node_are_required_before_new_compile(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ordinary(root)
            with patch.object(qualifier, 'current_inputs', return_value={'source': 'original normal qualification'}):
                binaries, companions, observed = qualifier.prepared(root, 'rust')
            self.assertEqual(set(binaries), set(qualifier.PRODUCTS))
            self.assertEqual(set(companions), set(qualifier.TEMPLATES)-{'greeting'})
            self.assertEqual(observed['originalInvocations'], 27)
            self.assertEqual(len(observed['companions']), 4)

    def test_rehashed_normal_receipt_cannot_hide_foreign_source_native_or_signer_payload(self):
        for changed in ('source', 'native', 'package', 'package-path', 'component', 'node', 'marker', 'failed'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                record = ordinary(root)
                directory = root/'builds/word-count'
                if changed == 'source':
                    replace_json(root/'source-inputs.json', {'source': 'foreign'})
                    record['sourceIdentityDigest'] = file_identity(root/'source-inputs.json')['sha256']
                elif changed == 'native':
                    (root/'native-binaries/latentd').write_bytes(b'foreign native host')
                elif changed == 'package':
                    (directory/'package-source.json').write_bytes(b'{"layers":[]}\n')
                elif changed == 'package-path':
                    replace_json(directory/'package-source.json', {'layers': [{'source': '../outside'}]})
                elif changed == 'component':
                    (directory/'component.wasm').write_bytes(b'foreign component')
                elif changed == 'node':
                    replace_json(root/'node/workflow.json', {'status': 'failed'})
                elif changed == 'marker':
                    replace_json(directory/'BUILD-COMPLETE.json', {})
                else: record['status'] = 'failed'
                replace_json(root/'qualification.json', record)
                with patch.object(qualifier, 'current_inputs', return_value={'source': 'original normal qualification'}):
                    with self.assertRaises((RuntimeError, ValueError, InstallError)):
                        qualifier.prepared(root, 'rust')

    def test_builder_uses_normal_default_runtime_and_only_rust_dotnet_offline_flags(self):
        binaries = {name: Path(name.replace('/', '-')) for name in qualifier.PRODUCTS}
        modules = {'rust': 'tools.rust_capsule_build', 'c': 'tools.c_capsule_build',
            'go': 'tools.go_capsule_build', 'java': 'tools.java_capsule_build', 'dotnet': 'tools.dotnet_guest.build'}
        for language, module in modules.items():
            with self.subTest(language=language), patch(module+'.build', return_value=Path('compiled')) as build, \
                    patch.object(qualifier.shutil, 'which', return_value=__file__):
                result = qualifier.build_component(language, Path('application'), Path('output'), binaries,
                    tools=Path('dotnet-tools'), wasi_sdk=Path('wasi-sdk'))
                self.assertEqual(result, Path('compiled'))
                self.assertEqual(build.call_args.args[:5], (Path('application'), Path('output'),
                    binaries['examples/capsule_contracts'], binaries['examples/package'], qualifier.REPOSITORY))
                self.assertNotIn('runtime_profile', build.call_args.kwargs)
                if language in ('rust', 'dotnet'): self.assertTrue(build.call_args.kwargs['offline'])
                if language == 'java': self.assertEqual(build.call_args.args[5], Path('wasi-sdk'))

    def test_public_bundle_contains_observed_products_and_no_keys_caches_or_original_library_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = parent/'normal';root.mkdir()
            ordinary(root)
            (root/'private-signing-key.pem').write_bytes(b'not a real key; excluded')
            (root/'compiler-cache').mkdir()
            (root/'compiler-cache/private-library.txt').write_bytes(b'excluded original source')
            with patch.object(qualifier, 'current_inputs', return_value={'source': 'original normal qualification'}):
                result = qualifier.bundle(root, 'rust', parent/'bundle')
            selected = {path.relative_to(parent/'bundle').as_posix() for path in (parent/'bundle').rglob('*') if path.is_file()}
            self.assertEqual(result['status'], 'passed')
            self.assertFalse(result['privateCredentialsExported'])
            self.assertFalse(result['compilerCachesExported'])
            self.assertFalse(any('private' in name or 'cache' in name for name in selected))
            self.assertEqual(sum(name.startswith('native-binaries/') for name in selected), 5)

    def test_owning_rust_child_reuses_normal_products_without_another_native_build_or_longer_parent(self):
        from tools.ci_lane_inventory import workflow_model
        jobs = workflow_model((qualifier.ROOT/'.github/workflows/rust-capsule-authoring.yml').read_text(encoding='utf-8'))['jobs']
        selected = jobs['scratch-refusals']
        self.assertEqual(selected['needs'], 'authoring')
        self.assertEqual(selected['timeout-minutes'], 20)
        self.assertEqual(jobs['authoring']['timeout-minutes'], 35)
        commands = '\n'.join(step.get('run', '') for step in selected['steps'])
        self.assertIn('tools/qualify_sdk_scratch.py --language rust', commands)
        self.assertIn('--native-qualification "$RUNNER_TEMP/rust-scratch-prepared"', commands)
        self.assertNotIn('cargo build', commands)
        self.assertNotIn('cargo test', commands)
        export = next(step['run'] for step in jobs['authoring']['steps']
            if step.get('name') == 'Export exact normal public prerequisites for the separate scratch packet')
        self.assertIn('--export-bundle --language rust', export)
        self.assertIn('--native-qualification "$RUNNER_TEMP/rust-capsule-authoring"', export)
        self.assertNotIn('rust-capsule-dependencies', export)
        download = next(step['with'] for step in selected['steps'] if 'download-artifact@' in step.get('uses', ''))
        self.assertEqual(download['name'], 'rust-scratch-prepared-${{ github.sha }}')

    def test_dotnet_scratch_installs_same_pinned_runtime_target_before_closed_compiler(self):
        from tools.ci_lane_inventory import workflow_model
        jobs = workflow_model((qualifier.ROOT/'.github/workflows/dotnet-guest.yml').read_text(encoding='utf-8'))['jobs']
        scratch = jobs['scratch-refusals']
        self.assertEqual(scratch['needs'], 'toolchain')
        self.assertEqual(scratch['timeout-minutes'], 20)
        selected = {}
        for name in ('toolchain', 'scratch-refusals', 'published-tasks'):
            steps = jobs[name]['steps']
            compiler = next(i for i, step in enumerate(steps)
                            if step.get('name') == 'Install the pinned native compiler and closed runtime')
            rust = [(i, step) for i, step in enumerate(steps)
                    if step.get('uses', '').startswith('dtolnay/rust-toolchain@')]
            cache = [(i, step) for i, step in enumerate(steps)
                     if step.get('uses', '').startswith('Swatinem/rust-cache@')]
            self.assertEqual(len(rust), 1)
            self.assertEqual(len(cache), 1)
            self.assertLess(rust[0][0], cache[0][0])
            self.assertLess(cache[0][0], compiler)
            self.assertEqual(rust[0][1]['uses'],
                             'dtolnay/rust-toolchain@da2b554c362a8fbda0a607a8a294b84449b1f5a4')
            self.assertEqual(rust[0][1]['with']['targets'], 'wasm32-unknown-unknown')
            selected[name] = (rust[0][1], cache[0][1])
        self.assertEqual(selected['scratch-refusals'], selected['toolchain'])
        self.assertEqual(selected['scratch-refusals'], selected['published-tasks'])

    def test_existing_compatibility_report_keeps_unknown_and_trap_separate_from_actual_unsupported(self):
        from tools import guest_compatibility as compatibility
        from tools.sdk_scratch_probe import refusal
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = compatibility.report('rust', digest(b'actual source'), digest(b'signed component'),
                'lsf-host-abi-phase3-v4', [], [compatibility.finding('lifecycle-unproven', 'retirement', 'not-evaluated', owner_issue=736)])
            write_json(root/'compatibility-report.json', original)
            rows = []
            for mode, category in zip(qualifier.CASES['rust'], ('unsupported', 'not-found', 'unsupported')):
                decoded = [{'ok': 'scratch|rust|io-error|kind='+category+'|fresh=1'}]
                rows.append({'mode': mode, 'observation': refusal('rust', decoded), 'invocation': {
                    'processReaped': True, 'exitCode': 0, 'response': {'outcomeKnown': True}, 'decoded': decoded}})
            node = {'releaseSet': {'releases': [{'name': 'my-greeting', 'componentDigest': original['componentDigest']}]},
                'standardScratchRefusal': {'status': 'passed', 'language': 'rust', 'cases': rows}}
            report = qualifier.execution_report('rust', root, node)
            self.assertEqual([row['classification'] for row in report['findings']],
                ['lifecycle-unproven', 'unsupported-reached', 'unresolved-behavior', 'unsupported-reached', 'unresolved-behavior'])
            self.assertEqual(report['componentDigest'], original['componentDigest'])
            self.assertEqual(report['status'], 'blocked')
            rows[1]['observation']['unsupported'] = True
            with self.assertRaisesRegex(RuntimeError, 'scratch-report-category-recheck'):
                qualifier.execution_report('rust', root, node)
            rows[1]['observation']['unsupported'] = False
            node['releaseSet']['releases'][0]['componentDigest'] = digest(b'foreign component')
            with self.assertRaisesRegex(RuntimeError, 'scratch-report-signed-component-mismatch'):
                qualifier.execution_report('rust', root, node)

    def test_c_child_reuses_exact_normal_bundle_and_pinned_compiler_without_native_build(self):
        from tools.ci_lane_inventory import workflow_model
        model = workflow_model((qualifier.ROOT/'.github/workflows/c-guest-authoring.yml').read_text())
        jobs = model['jobs']
        selector = model['on']['workflow_dispatch']['inputs']['qualify-scratch-refusals']
        self.assertEqual((selector['type'], selector['default']), ('boolean', False))
        self.assertEqual(jobs['standard-facilities']['timeout-minutes'], 25)
        self.assertIn("!inputs.qualify-scratch-refusals", jobs['standard-facilities']['if'])
        child = jobs['scratch-refusals']
        self.assertEqual(child['needs'], 'runtime')
        self.assertEqual(child['timeout-minutes'], 20)
        self.assertEqual(jobs['runtime']['timeout-minutes'], 35)
        commands = '\n'.join(step.get('run', '') for step in child['steps'])
        self.assertIn('tools/qualify_sdk_scratch.py --language c', commands)
        self.assertNotIn('cargo build', commands)
        self.assertNotIn('cargo test', commands)
        tools = [step['with'] for step in child['steps'] if 'setup@' in step.get('uses', '')
            or 'setup-zig@' in step.get('uses', '')]
        self.assertIn({'version': '1.256.0'}, tools)
        self.assertIn({'version': '0.16.0'}, tools)
        export = jobs['runtime']['steps'][-2]['run']
        self.assertIn('--export-bundle --language c', export)
        self.assertIn('--native-qualification "$RUNNER_TEMP/c-capsule-authoring"', export)
        self.assertNotIn('c-application-library', export)
        upload = jobs['runtime']['steps'][-1]['with']
        self.assertEqual(upload['name'], 'c-scratch-prepared-${{ github.sha }}')

    def test_actual_c_standard_error_projection_uses_closed_attribution_tokens(self):
        from tools import guest_compatibility as compatibility
        from tools.qualify_sdk_scratch import execution_report
        from tools.sdk_scratch_probe import refusal
        from tools.rust_capsule_project import digest, write_json
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = compatibility.report('c', digest(b'source'), digest(b'component'),
                'lsf-host-abi-phase3-v4', [], [compatibility.finding('lifecycle-unproven',
                    'retirement', 'not-evaluated', owner_issue=736)])
            write_json(root/'compatibility-report.json', original)
            decoded = [{'ok': 'scratch|c|errno=notsup|fresh=1'}]
            rows = [{'mode': mode, 'observation': refusal('c', decoded), 'invocation': {
                'processReaped': True, 'exitCode': 0, 'response': {'outcomeKnown': True}, 'decoded': decoded}}
                for mode in ('open', 'create', 'temp')]
            node = {'releaseSet': {'releases': [{'name': 'my-greeting', 'componentDigest': original['componentDigest']}]},
                    'standardScratchRefusal': {'status': 'passed', 'language': 'c', 'cases': rows}}
            report = execution_report('c', root, node)
            observed = report['findings'][1:4]
            self.assertEqual([x['operation'] for x in observed], ['fopen/read', 'fopen/create', 'tmpfile'])
            self.assertEqual([x['classification'] for x in observed], ['unsupported-reached']*3)
            self.assertEqual(report['findings'][-1]['classification'], 'unresolved-behavior')

    def test_c_componentization_refusal_cannot_become_runtime_unsupported_or_signed_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            normal = root/'normal'; normal.mkdir()
            record = ordinary(normal)
            node = json.loads((normal/'node/workflow.json').read_bytes())
            node['language'] = 'c'
            replace_json(normal/'node/workflow.json', node)
            record['schemaVersion'] = 'latent.c-capsule.qualification.v1'
            record['node']['receiptDigest'] = file_identity(normal/'node/workflow.json')['sha256']
            replace_json(normal/'qualification.json', record)
            with patch.object(qualifier, 'current_inputs', return_value={'source': 'original normal qualification'}), \
                    patch.object(qualifier.sys, 'platform', 'linux'), \
                    patch.object(qualifier.os, 'geteuid', return_value=1000, create=True), \
                    patch.object(qualifier, 'build_component', side_effect=ValueError('fixed C componentization refusal')), \
                    patch.object(qualifier, 'run') as node_run:
                with self.assertRaisesRegex(ValueError, '^fixed C componentization refusal$'):
                    qualifier.qualify('c', root/'failed', normal)
            failure = json.loads((root/'failed/FAILED.json').read_bytes())
            self.assertEqual(failure['status'], 'failed')
            self.assertEqual(failure['stage'], 'normal-component-build')
            self.assertFalse(failure['scratchStorageImplemented'])
            self.assertFalse(failure['fullTicketQualification'])
            self.assertFalse((root/'failed/qualification.json').exists())
            self.assertFalse((root/'failed/compatibility-execution-report.json').exists())
            node_run.assert_not_called()


if __name__ == '__main__': unittest.main()
