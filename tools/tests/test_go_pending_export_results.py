"""Go v7 pending export admission and the generated scheduler boundaries."""
import unittest

from tools.go_guest.activation import pending_export_results


PARK = "\t\tlsfActivationDrain = getg()\n"
DROP = "\tlsfReleaseQueue(gp.lsfQueue)\n"


class GoPendingExportResults(unittest.TestCase):
    def test_only_the_parked_root_reserves_and_its_own_exit_settles_before_releasing_the_task(self):
        scope = "if lsfActivationTasks > 1 || lsfTimerCallbacks != 0 {\n" + PARK + "}\n"
        source = pending_export_results(scope + DROP)
        self.assertIn("|| lsfTimerCallbacks != 0 {\n\t\tlsfHoldExportResult(getg())\n" + PARK, source)
        self.assertIn("if gp.lsfOwner == lsfPendingExport.task { lsfReleaseExportResult() }\n" + DROP, source)
        self.assertIn("lsfRegister(6, 1, int64(gp.lsfOwner[0]), int64(gp.lsfOwner[1]),", source)
        self.assertLess(source.index("lsfPendingExportResultDenied()"), source.index("lsfPendingExport.task = gp.lsfOwner"))
        self.assertLess(source.index("lsfSettle(int64(owner[0])"), source.index("lsfPendingExport.task = [2]uint64{}"))

    def test_a_missing_or_ambiguous_root_park_or_destruction_site_is_refused(self):
        for source in (PARK, DROP, PARK + PARK + DROP, PARK + DROP + DROP):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "overlay-contract-drift"):
                pending_export_results(source)


if __name__ == "__main__":
    unittest.main()
