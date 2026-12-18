import fcntl
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import manual_index


class ManualIndexTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.database = root / "manual.sqlite"
        self.pdf = root / "manual.pdf"
        self.pdf.touch()
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.executemany("INSERT INTO metadata VALUES (?, ?)", [("pages", "31"), ("empty_pages", "1")])
            db.execute("CREATE VIRTUAL TABLE pages USING fts5(text)")
            db.executemany("INSERT INTO pages(rowid, text) VALUES (?, ?)", [
                (page, f"Fuse box service page {page}") for page in range(1, 31)
            ])
            db.commit()
        self.database_patch = patch.object(manual_index, "DATABASE", self.database)
        self.pdf_patch = patch.object(manual_index, "PDF", self.pdf)
        self.directory_patch = patch.object(manual_index, "DIRECTORY", root)
        self.database_patch.start()
        self.pdf_patch.start()
        self.directory_patch.start()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.database_patch.stop)
        self.addCleanup(self.pdf_patch.stop)
        self.addCleanup(self.directory_patch.stop)

    def test_page_counts_and_pagination(self):
        self.assertEqual(manual_index.status(), {
            "pages": 31, "emptyPages": 1, "ocrPages": 0,
            "ocrState": "not-started", "ocrRatePagesPerMinute": None,
        })
        first = manual_index.search("fuse box")
        second = manual_index.search("fuse box", 25)
        self.assertEqual((first["total"], len(first["results"]), len(second["results"])), (30, 25, 5))
        self.assertFalse({x["page"] for x in first["results"]} & {x["page"] for x in second["results"]})

    def test_search_terms_cannot_inject_fts_operators(self):
        self.assertEqual(manual_index.search('fuse OR "missing"')["total"], 0)
        with self.assertRaises(ValueError):
            manual_index.search("!!!")
        with self.assertRaises(ValueError):
            manual_index.search("fuse", -1)

    def test_missing_manual_is_reported(self):
        self.pdf.unlink()
        with self.assertRaises(FileNotFoundError):
            manual_index.status()

    def test_running_status_requires_an_active_worker(self):
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("INSERT INTO metadata VALUES ('ocr_state', 'running')")
            db.commit()
        self.assertEqual(manual_index.status()["ocrState"], "interrupted")
        with (manual_index.DIRECTORY / "ocr.lock").open("w") as lock:
            self.assertEqual(manual_index.status()["ocrState"], "interrupted")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(manual_index.status()["ocrState"], "running")
        self.assertEqual(manual_index.status()["ocrState"], "interrupted")


if __name__ == "__main__":
    unittest.main()
