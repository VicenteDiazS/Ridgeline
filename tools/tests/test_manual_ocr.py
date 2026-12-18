import importlib.util
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import manual_index

spec = importlib.util.spec_from_file_location("manual_ocr", Path(__file__).resolve().parents[1] / "ocr-manual.py")
manual_ocr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manual_ocr)


class ManualOcrTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        database, pdf = root / "manual.sqlite", root / "manual.pdf"
        pdf.touch()
        with closing(sqlite3.connect(database)) as db:
            db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.executemany("INSERT INTO metadata VALUES (?, ?)", [("pages", "2"), ("empty_pages", "0")])
            db.execute("CREATE VIRTUAL TABLE pages USING fts5(text)")
            db.executemany("INSERT INTO pages(rowid, text) VALUES (?, ?)", [(1, "fuse text"), (2, "trailer text")])
            db.commit()
        for key, value in [("DIRECTORY", root), ("DATABASE", database), ("PDF", pdf)]:
            patcher = patch.object(manual_index, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.directory.cleanup)

    def test_ocr_is_searchable_and_combines_with_existing_text(self):
        with patch.object(manual_ocr, "wait_for_cooling"), patch.object(
            manual_ocr, "ocr_page", side_effect=lambda page: "violet wire" if page == 1 else "other"
        ):
            manual_ocr.run()
            manual_ocr.run()
        self.assertEqual(manual_index.search("fuse violet")["results"][0]["page"], 1)
        self.assertEqual(manual_index.status()["ocrPages"], 2)
        self.assertEqual(manual_index.status()["ocrState"], "complete")

    def test_failure_retains_progress_and_resumes(self):
        def first_run(page):
            if page == 2:
                raise OSError("test failure")
            return "violet wire"

        with patch.object(manual_ocr, "wait_for_cooling"), patch.object(manual_ocr, "ocr_page", side_effect=first_run):
            with self.assertRaises(RuntimeError):
                manual_ocr.run()
        self.assertEqual(manual_index.status()["ocrPages"], 1)
        self.assertEqual(manual_index.status()["ocrState"], "failed")
        with patch.object(manual_ocr, "wait_for_cooling"), patch.object(manual_ocr, "ocr_page", return_value="second label") as ocr:
            manual_ocr.run()
        ocr.assert_called_once_with(2)
        self.assertEqual(manual_index.search("second label")["results"][0]["page"], 2)


if __name__ == "__main__":
    unittest.main()
