"""Keep cross-tenant rendering and publication checks independent of timings."""
import unittest
from unittest.mock import patch

from tools.performance import render_tenants as rendering
from tools.phase2_operator_process import WorkflowError


class RenderingTests(unittest.TestCase):
    publications = ("pub-one", "pub-two")
    record = {"assets": [{"path": "/main.js", "mediaType": "text/javascript"}]}

    def page(self, index):
        identity = rendering.SCOPES[index][3]
        url = "/_lsf/assets/" + self.publications[index] + "/main.js"
        return f'<script src="{url}"></script><main ngh="0">{identity}</main>'

    def test_interleaving_and_concurrency_include_first_response(self):
        def reply(_client, _node, host):
            index, = [i for i, scope in enumerate(rendering.SCOPES) if scope[2] == host]
            return self.page(index).encode(), {}

        with patch.object(rendering.web, "http_response", side_effect=reply):
            reports = rendering.alternate(None, None, self.record, self.publications)
        self.assertEqual(len(reports), 2)
        for index, report in enumerate(reports):
            self.assertEqual(report["responses"], 25)
            self.assertEqual(report["html_bytes"], 25 * len(self.page(index).encode()))
            self.assertEqual(report["publication"], self.publications[index])
            self.assertIn("p50", report["sequential_us"])
            self.assertIn("p50", report["concurrent_us"])

    def test_wrong_principal_private_data_and_wrong_asset_stop_the_run(self):
        first = self.page(0)
        for changed in (self.page(1), first + "Foreign", first + "lsf-private-server-fixture-234",
                        first.replace("pub-one", "pub-two"), first.replace("pub-one", "other"),
                        first.replace("ngh=", "data=")):
            with self.subTest(changed=changed), self.assertRaises(WorkflowError):
                rendering.check_page(changed, self.record, self.publications, 0)
