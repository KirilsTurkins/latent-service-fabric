"""Reject producer and protocol drift before executing Java HTTP fixtures."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import qualify_java_http_mixed as campaign
from tools.phase2_operator_process import WorkflowError


class JavaHttpPreparedTenantTests(unittest.TestCase):
    def current_fixture(self, root):
        materials = {}
        names = [*campaign.NATIVE_MATERIALS, 'schemas/fixture.json',
            'examples/echo-contract/wit/world.wit',
            *(f'wit/f{i}.wit' for i in range(104)), *(f'api/proto/f{i}.proto' for i in range(20))]
        self.assertEqual(len(names), 134)
        for name in names:
            path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'fixed')
            materials[name]=campaign.file_identity(path)
        prepared=root/'prepared';prepared.mkdir()
        record={'sourceRevision':campaign.native.SOURCE,'source':{'identity':'native'},'materials':materials}
        (prepared/'native-products.json').write_text(json.dumps(record))
        return prepared,record

    def test_current_native_checks_every_physical_protocol_material_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);prepared,record=self.current_fixture(root)
            with patch.object(campaign,'ROOT',root),patch.object(campaign,'source_identity',return_value=record['source']):
                self.assertEqual(campaign.current_native(prepared)['materials'],record['materials'])
                (root/'api/proto/f19.proto').write_bytes(b'tampered')
                with self.assertRaisesRegex(WorkflowError,'protocol-material-drift'):
                    campaign.current_native(prepared)
                (root/'api/proto/f19.proto').unlink()
                with self.assertRaisesRegex(WorkflowError,'protocol-material-drift'):
                    campaign.current_native(prepared)

    def test_foreign_current_native_source_or_tuple_refuses_before_material_use(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);prepared,record=self.current_fixture(root)
            for key,value in (('sourceRevision','1'*40),('source',{'identity':'foreign'})):
                changed=copy.deepcopy(record);changed[key]=value
                (prepared/'native-products.json').write_text(json.dumps(changed))
                with patch.object(campaign,'ROOT',root),patch.object(campaign,'source_identity',return_value=record['source']), \
                        patch.object(campaign,'inventory') as inventory,self.assertRaisesRegex(WorkflowError,'native-source-drift'):
                    campaign.current_native(prepared)
                inventory.assert_not_called()
