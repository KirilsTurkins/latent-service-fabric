"""Frozen producer data refuses source, stage, artifact and member drift."""
from __future__ import annotations
import copy
import io
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import sdk_native_products_reader as reader
from tools.phase2_operator_process import WorkflowError


class FrozenNativeReader(unittest.TestCase):
    def setUp(self):
        self.artifact = {'id': 1, 'size_in_bytes': 128, 'digest': 'sha256:'+'0'*64}
        identity = {'sha256': 'sha256:'+'1'*64, 'bytes': 1}
        self.receipts = {name: dict(identity) for name in ('native-products.json','source-inputs.json')}
        self.native = {'digest': 'source-fixture'}
        self.materials = {'fixture': dict(identity)}
        self.reader = reader.FrozenNativeProducts(source='2'*40, run=2, job=3,
            artifact=self.artifact, receipts=self.receipts, branch='fixture/native',
            stages=('rust-version','normal-host-build','positive-timer-observer-controls'))
        self.snapshot = {'native':self.native,'materials':self.materials}
        self.record = {'schemaVersion':'latent.sdk.native-products.v1','status':'built',
            'sourceRevision':'2'*40,'source':self.native,'materials':self.materials,
            'compiler':'rustc 1.97.1 (fixture)', 'products':{p:dict(identity) for p in reader.PRODUCTS},
            'commands':[{'stage':s,'exitCode':0,'seconds':1} for s in self.reader.stages],
            'profile':'normal-managed-guest-default-features','signedQualification':False,
            'guestComponentsCompiled':False,'historicalReceiptRewritten':False}

    def test_exact_frozen_record_is_accepted_without_a_guest_claim(self):
        self.reader.validate_record(self.record,self.snapshot,self.native,self.materials)
        self.artifact['id']=999
        self.receipts['native-products.json']['bytes']=999
        self.assertEqual(self.reader.artifact['id'],1)
        self.assertEqual(self.reader.receipts['native-products.json']['bytes'],1)

    def test_foreign_source_material_snapshot_and_product_are_refused(self):
        for key,value in [('sourceRevision','3'*40),('source',{}),('materials',{}),
                          ('products',{}),('signedQualification',True),('guestComponentsCompiled',True),
                          ('historicalReceiptRewritten',True),('profile','different')]:
            with self.subTest(key=key):
                changed=copy.deepcopy(self.record);changed[key]=value
                with self.assertRaises(WorkflowError):self.reader.validate_record(changed,self.snapshot,self.native,self.materials)
        with self.assertRaises(WorkflowError):self.reader.validate_record(self.record,{},self.native,self.materials)

    def test_unknown_fields_and_changed_product_sets_are_refused(self):
        for mutation in ('extra', 'missing', 'unknown-field'):
            record = copy.deepcopy(self.record)
            if mutation == 'extra':
                record['products']['extra'] = record['products']['latent']
            elif mutation == 'missing':
                del record['products']['latentd']
            else:
                record['rawPayload'] = 'unrecognized'
            with self.subTest(mutation=mutation), self.assertRaises(WorkflowError):
                self.reader.validate_record(record, self.snapshot, self.native, self.materials)

    def test_failed_reordered_missing_and_nonfinite_command_outcomes_are_refused(self):
        variants=[]
        for key,value in [('exitCode',1), ('exitCode',False), ('seconds', True), ('seconds',-1),
                           ('seconds',math.nan), ('seconds',math.inf), ('seconds',1321)]:
            row=copy.deepcopy(self.record);row['commands'][0][key]=value;variants.append(row)
        row=copy.deepcopy(self.record);row['commands'].reverse();variants.append(row)
        row=copy.deepcopy(self.record);row['commands'].pop();variants.append(row)
        row=copy.deepcopy(self.record)
        for command in row['commands']:command['seconds']=1000
        variants.append(row)
        for row in variants:
            with self.assertRaises(WorkflowError):self.reader.validate_record(row,self.snapshot,self.native,self.materials)

    def test_finite_selected_producer_keeps_exact_order_and_total_with_up_to_64_stages(self):
        for count in (33, 64):
            stages = tuple('stage-' + str(index) for index in range(count))
            selected = reader.FrozenNativeProducts(source='2'*40, run=2, job=3,
                artifact=self.artifact, receipts=self.receipts, branch='fixture/native', stages=stages)
            actual = copy.deepcopy(self.record)
            actual['commands'] = [{'stage': stage, 'exitCode': 0, 'seconds': 1} for stage in stages]
            selected.validate_record(actual, self.snapshot, self.native, self.materials)
            for mutation in ('duplicate', 'reordered', 'aggregate'):
                wrong = copy.deepcopy(actual)
                if mutation == 'duplicate': wrong['commands'][1] = copy.deepcopy(wrong['commands'][0])
                if mutation == 'reordered': wrong['commands'][0], wrong['commands'][1] = wrong['commands'][1], wrong['commands'][0]
                if mutation == 'aggregate':
                    for row in wrong['commands']: row['seconds'] = 1320 / count + 1
                with self.subTest(count=count, mutation=mutation), self.assertRaises(WorkflowError):
                    selected.validate_record(wrong, self.snapshot, self.native, self.materials)
        for stages in (tuple('stage-' + str(i) for i in range(65)), ('duplicate', 'duplicate')):
            with self.subTest(count=len(stages)), self.assertRaisesRegex(WorkflowError, 'frozen-configuration'):
                reader.FrozenNativeProducts(source='2'*40, run=2, job=3,
                    artifact=self.artifact, receipts=self.receipts, branch='fixture/native', stages=stages)

    def test_moving_source_duplicate_stages_and_unbounded_pins_are_refused(self):
        arguments=dict(source='2'*40,run=2,job=3,artifact=self.artifact,receipts=self.receipts,
            branch='fixture/native',stages=('rust-version',))
        for key,value in [('source','development'),('run',True),('job',0),('stages',('same','same')),
                          ('artifact',{**self.artifact,'size_in_bytes':1024**3+1}),
                          ('receipts',{'native-products.json':self.receipts['native-products.json']})]:
            with self.subTest(key=key),self.assertRaises(WorkflowError):
                reader.FrozenNativeProducts(**{**arguments,key:value})

    def test_fixed_member_preflight_rejects_missing_oversize_and_links(self):
        def archive(change=None):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, 'w') as output:
                for name in reader.ALLOWED:
                    if change == 'missing' and name == 'native-products.json': continue
                    info = zipfile.ZipInfo(name)
                    if change == 'link' and name == 'native-products.json':
                        info.create_system = 3;info.external_attr = 0o120777 << 16
                    output.writestr(info, b'x')
            stream.seek(0)
            return zipfile.ZipFile(stream)
        with archive() as value:
            self.assertEqual(set(self.reader.preflight(value)), set(reader.ALLOWED))
        for kind in ('missing', 'link'):
            with archive(kind) as value, self.subTest(kind=kind), self.assertRaises((WorkflowError, KeyError)):
                self.reader.preflight(value)
        with archive() as value:
            value.getinfo('source-inputs.json').file_size = 1024**2+1
            with self.assertRaises(WorkflowError): self.reader.preflight(value)

    def test_extract_refuses_nonallowlisted_traversal_before_any_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)/'not-created'
            for name in ('../secret', '/absolute', 'native-binaries/../latent',
                    'native-binaries\\latent', 'raw/private.txt'):
                with self.subTest(name=name), self.assertRaises(WorkflowError):
                    self.reader.extract(None, name, output)
                self.assertFalse(output.exists())

    def test_only_fixed_regular_members_are_materialized_and_rechecked(self):
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as archive:
            for name in reader.ALLOWED:archive.writestr(name,b'x')
            archive.writestr('unselected-private-or-foreign',b'foreign')
        with tempfile.TemporaryDirectory() as tmp,zipfile.ZipFile(data) as archive:
            self.assertEqual(set(self.reader.preflight(archive)),set(reader.ALLOWED))
            target=Path(tmp)/'known'
            self.reader.extract(archive,'native-products.json',target)
            self.assertEqual(target.read_bytes(),b'x')
            with self.assertRaises(WorkflowError):self.reader.extract(archive,'unselected-private-or-foreign',Path(tmp)/'foreign')
            with self.assertRaises(FileExistsError):self.reader.extract(archive,'native-products.json',target)

    def test_manual_producer_is_exactly_selected_without_relaxing_push_or_identity(self):
        artifact = {**self.artifact, "name": "sdk-native-products-" + "2" * 40, "expired": False,
                    "workflow_run": {"id": 2, "head_sha": "2" * 40}}
        run = {"id": 2, "head_sha": "2" * 40, "path": reader.WORKFLOW,
               "event": "push", "head_branch": "fixture/native",
               "status": "completed", "conclusion": "success"}
        job = {"id": 3, "run_id": 2, "head_sha": "2" * 40,
               "name": "Build and retain five source-bound native products",
               "status": "completed", "conclusion": "success"}
        replies = {"actions/runs/2": run, "actions/jobs/3": job,
                   "actions/runs/2/artifacts?per_page=100": {"total_count": 1, "artifacts": [artifact]}}
        with patch.object(reader, "api", side_effect=replies.__getitem__):
            self.assertEqual(self.reader._official_artifact(), artifact)
            run["event"] = "workflow_dispatch"
            with self.assertRaisesRegex(WorkflowError, "official-producer"):
                self.reader._official_artifact()
            selected = reader.FrozenNativeProducts(source="2" * 40, run=2, job=3,
                artifact=self.artifact, receipts=self.receipts, branch="fixture/native",
                stages=("rust-version",), event="workflow_dispatch")
            self.assertEqual(selected._official_artifact(), artifact)
            for event in ("push", "pull_request", "unknown", None, True):
                with self.subTest(event=event):
                    run["event"] = event
                    with self.assertRaisesRegex(WorkflowError, "official-producer"):
                        selected._official_artifact()
            run["event"] = "workflow_dispatch"
            for target, key, value in ((run, "head_sha", "3" * 40), (run, "path", "another-workflow"),
                    (run, "head_branch", "another-branch"), (run, "id", 9),
                    (job, "id", 9), (job, "run_id", 9), (job, "head_sha", "3" * 40)):
                with self.subTest(field=key, value=value):
                    before = target[key];target[key] = value
                    with self.assertRaisesRegex(WorkflowError, "official-producer"):
                        selected._official_artifact()
                    target[key] = before

    def test_unknown_or_non_string_producer_event_is_refused_at_configuration(self):
        arguments = dict(source="2" * 40, run=2, job=3, artifact=self.artifact,
                         receipts=self.receipts, branch="fixture/native", stages=("rust-version",))
        for event in ("pull_request", "", "push,workflow_dispatch", None, True, []):
            with self.subTest(event=event), self.assertRaisesRegex(WorkflowError, "frozen-configuration"):
                reader.FrozenNativeProducts(**arguments, event=event)

    def test_changed_receipt_preimage_is_refused_before_product_use(self):
        with patch.object(reader,'file_identity',return_value={'sha256':'sha256:'+'f'*64,'bytes':1}):
            with self.assertRaises(WorkflowError):self.reader.receipt_preimages(Path('unexecuted-fixture'))


    def _git_material_fixture(self, *, protocol=True, mode='100644', changed=False, path='api/proto/latent/control/v1/release.proto'):
        names = [*reader.MATERIALS, 'wit/package.wit', 'schemas/fixture.json',
                 'examples/echo-contract/wit/fixture.wit']
        if protocol: names.append(path)
        rows, objects = [], []
        for name in sorted(names):
            payload = name.encode('utf-8')
            oid = reader.hashlib.sha1(b'blob '+str(len(payload)).encode()+b'\0'+payload).hexdigest()
            rows.append((name, (mode if name == path else '100644')+' blob '+oid+'\t'+name+'\0'))
            actual = b'x'+payload[1:] if changed and name == path else payload
            objects.append((name, oid.encode()+b' blob '+str(len(actual)).encode()+b'\n'+actual+b'\n'))
        def tree(arguments, **_kwargs):
            include = 'api/proto' in arguments
            return ''.join(row for name, row in rows if include or not name.startswith('api/proto/')).encode()
        def batch(arguments, **kwargs):
            selected = set(kwargs['input'].splitlines())
            result = b''.join(row for name, row in objects if row.split(b' ', 1)[0] in selected)
            return type('Result', (), {'stdout': result})()
        return patch.object(reader.subprocess, 'check_output', side_effect=tree), patch.object(reader.subprocess, 'run', side_effect=batch)

    def test_protocol_tree_is_explicit_additive_and_preserves_historical_materials(self):
        selected = reader.FrozenNativeProducts(source='2'*40, run=2, job=3,
            artifact=self.artifact, receipts=self.receipts, branch='fixture/native',
            stages=('rust-version',), include_protocol=True)
        tree, batch = self._git_material_fixture()
        with tree, batch:
            old = self.reader._git_materials()
            new = selected._git_materials()
        self.assertFalse(self.reader.include_protocol)
        self.assertEqual(old, {name: value for name, value in new.items() if not name.startswith('api/proto/')})
        self.assertEqual(set(new)-set(old), {'api/proto/latent/control/v1/release.proto'})
        self.assertEqual(new['api/proto/latent/control/v1/release.proto'], {
            'sha256': 'sha256:'+reader.hashlib.sha256(b'api/proto/latent/control/v1/release.proto').hexdigest(),
            'bytes': len('api/proto/latent/control/v1/release.proto')})

    def test_protocol_tree_absence_symlink_escape_and_object_tamper_are_refused(self):
        selected = reader.FrozenNativeProducts(source='2'*40, run=2, job=3,
            artifact=self.artifact, receipts=self.receipts, branch='fixture/native',
            stages=('rust-version',), include_protocol=True)
        for hostile in ({'protocol': False}, {'mode': '120000'}, {'changed': True},
                        {'path': 'api/proto/../outside.proto'}):
            with self.subTest(hostile=hostile):
                tree, batch = self._git_material_fixture(**hostile)
                with tree, batch, self.assertRaises(WorkflowError): selected._git_materials()

    def test_protocol_selection_rejects_non_boolean_configuration(self):
        for flag in (1, 'true', None, [], {}):
            with self.subTest(flag=flag), self.assertRaisesRegex(WorkflowError, 'frozen-configuration'):
                reader.FrozenNativeProducts(source='2'*40, run=2, job=3, artifact=self.artifact,
                    receipts=self.receipts, branch='fixture/native', stages=('rust-version',),
                    include_protocol=flag)


if __name__ == '__main__':
    unittest.main()
