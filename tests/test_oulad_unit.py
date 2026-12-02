"""Offline unit tests for the OULAD downloader, DDL contracts, and validation rules."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from cli import parse_args
from oulad.download import (
    OULAD_CSV_FILES,
    ensure_oulad_raw,
    file_md5,
    validate_csv_dir,
)
from oulad.validate import validate_oulad


class OuladUnitTests(unittest.TestCase):
    def test_cli_oulad_argument_validation(self):
        args = parse_args(["oulad", "--skip-download", "--export-parquet", "demo/snapshot/oulad"])
        self.assertEqual(args.command, "oulad")
        self.assertTrue(args.skip_download)
        self.assertEqual(args.export_parquet, "demo/snapshot/oulad")
        with self.assertRaises(SystemExit) as error:
            parse_args(["pipeline", "--skip-download"])
        self.assertEqual(error.exception.code, 2)

    def test_skip_download_requires_complete_nonempty_csvs(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                ensure_oulad_raw(tmp, skip_download=True)
            for name in OULAD_CSV_FILES:
                (Path(tmp) / name).write_text("col\n1\n", encoding="utf-8")
            paths = ensure_oulad_raw(tmp, skip_download=True)
            self.assertEqual(set(paths), set(OULAD_CSV_FILES))

    def test_existing_valid_archive_extracts_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "anonymisedData.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                for name in OULAD_CSV_FILES:
                    archive.writestr(f"nested/{name}", "a,b\n1,2\n")
            digest = file_md5(zip_path)
            with patch("oulad.download.urllib.request.urlopen") as urlopen:
                paths = ensure_oulad_raw(root, expected_md5=digest)
            urlopen.assert_not_called()
            validate_csv_dir(root)
            self.assertEqual(len(paths), 7)

    def test_validate_oulad_rejects_click_conservation_mismatch(self):
        pg = MagicMock()
        cur = pg.cursor.return_value.__enter__.return_value
        # Simulate click conservation mismatch between raw_clicks (100) and silver_clicks (99)
        cur.fetchone.side_effect = [
            (22,),  # raw_courses
            (32593,),  # raw_students
            (32593,),  # raw_regs
            (173912,),  # raw_sa
            (100,),  # raw_clicks
            (22,),  # silver_courses
            (32593,),  # silver_students
            (173912,),  # silver_sa
            (50000,),  # silver_weekly_rows
            (99,),  # silver_clicks
        ]
        ch = MagicMock()
        with patch("oulad.validate.save_json") as save:
            with self.assertRaisesRegex(AssertionError, "click_conservation"):
                validate_oulad(ch=ch, pg=pg, database="gold_oulad_build")
            save.assert_not_called()
        with self.assertRaises(ValueError):
            validate_oulad(ch=ch, pg=pg, database="wrong_db")


if __name__ == "__main__":
    unittest.main()
