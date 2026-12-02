"""Offline tests for the DuckDB / Parquet demo backend and OULAD dashboard rendering."""

import os
from pathlib import Path
import unittest
from unittest.mock import patch

try:
    from streamlit.testing.v1 import AppTest
    from demo.data import (
        backend_name,
        detail,
        operations_snapshot,
        options,
        oulad_snapshot,
        snapshot,
    )
except ModuleNotFoundError as error:
    raise unittest.SkipTest("Dashboard / Parquet dependencies are not installed") from error

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = str(ROOT / "demo" / "app.py")
SNAPSHOT_MANIFEST = ROOT / "demo" / "snapshot" / "manifest.json"


class ParquetBackendTests(unittest.TestCase):
    def test_backend_validation_rejects_unknown_value(self):
        with patch.dict(os.environ, {"DW_BACKEND": "snowflake"}):
            with self.assertRaisesRegex(ValueError, "DW_BACKEND"):
                backend_name()

    @unittest.skipUnless(SNAPSHOT_MANIFEST.is_file(), "Committed Parquet snapshot absent")
    def test_committed_parquet_snapshot_queries_and_reconciles(self):
        with patch.dict(
            os.environ,
            {"DW_BACKEND": "parquet", "DW_PARQUET_DIR": str(ROOT / "demo" / "snapshot")},
        ):
            manifest, categories, bounds = options()
            self.assertEqual(manifest["status"], "success")
            self.assertGreater(len(categories), 0)
            self.assertLessEqual(bounds[0], bounds[1])

            data = snapshot(manifest["run_id"], bounds[0], bounds[1], categories)
            net = int(data["finance"]["net_vnd"].sum())
            self.assertGreater(net, 0)
            self.assertEqual(net, int(data["revenue_categories"]["net_vnd"].sum()))
            self.assertEqual(net, int(data["methods"]["net_vnd"].sum()))
            self.assertEqual(net, int(data["cities"]["net_vnd"].sum()))

            ops = operations_snapshot(manifest["run_id"])
            self.assertIn("runs", ops)
            study = detail(manifest["run_id"], "study", bounds[0], bounds[1], categories)
            self.assertEqual(
                list(study.columns), ["course_id", "title", "enrollments", "correlation"]
            )
            movers = detail(manifest["run_id"], "movers", bounds[0], bounds[1], categories)
            self.assertEqual(list(movers.columns), ["city", "year", "net_vnd"])

            oulad = oulad_snapshot()
            if oulad is not None:
                self.assertEqual(int(oulad["early"].shape[0]), 32593)
                self.assertEqual(int(oulad["modules"]["students"].sum()), 32593)

    @unittest.skipUnless(SNAPSHOT_MANIFEST.is_file(), "Committed Parquet snapshot absent")
    def test_app_renders_all_seven_pages_in_parquet_mode_without_pipeline_controls(self):
        with patch.dict(
            os.environ,
            {
                "DW_BACKEND": "parquet",
                "DW_PARQUET_DIR": str(ROOT / "demo" / "snapshot"),
                "DW_DASHBOARD_ALLOW_PIPELINE": "1",
            },
        ):
            app = AppTest.from_file(APP_PATH, default_timeout=30).run()
            self.assertFalse(app.exception)
            self.assertTrue(
                any("Demo snapshot mode" in item.value for item in app.markdown),
                "Demo banner missing in Parquet mode",
            )
            for page in app.radio[0].options:
                app.radio[0].set_value(page).run()
                self.assertFalse(app.exception, page)
                self.assertFalse(app.error, page)
            self.assertFalse(any(item.label == "Run incremental load" for item in app.button))


if __name__ == "__main__":
    unittest.main()
