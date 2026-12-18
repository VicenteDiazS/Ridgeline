"""Local workshop manual search and PDF access."""

import fcntl
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

DIRECTORY = Path.home() / ".local/share/ridgeline-manual"
DATABASE = DIRECTORY / "workshop-manual.sqlite"
PDF = DIRECTORY / "workshop-manual.pdf"


def open_index():
    if not DATABASE.is_file() or not PDF.is_file():
        raise FileNotFoundError("The workshop manual index is not installed on this device.")
    return sqlite3.connect(f"{DATABASE.as_uri()}?mode=ro", uri=True, timeout=5)


def status():
    with closing(open_index()) as db:
        metadata = dict(db.execute("SELECT key, value FROM metadata"))
    ocr_state = metadata.get("ocr_state", "not-started")
    if ocr_state == "running":
        try:
            with (DIRECTORY / "ocr.lock").open("rb") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    ocr_state = "interrupted"
        except FileNotFoundError:
            ocr_state = "interrupted"
    rate = None
    try:
        session_pages = int(metadata["ocr_session_start_pages"])
        started_at = float(metadata["ocr_session_started_at"])
        elapsed_seconds = time.time() - started_at
        completed_pages = int(metadata.get("ocr_pages", "0")) - session_pages
        if completed_pages > 0 and elapsed_seconds > 0:
            rate = round(completed_pages * 60 / elapsed_seconds, 1)
    except (KeyError, TypeError, ValueError):
        pass
    return {
        "pages": int(metadata["pages"]),
        "emptyPages": int(metadata["empty_pages"]),
        "ocrPages": int(metadata.get("ocr_pages", "0")),
        "ocrState": ocr_state,
        "ocrRatePagesPerMinute": rate,
    }


def search(query, offset=0):
    if not isinstance(query, str) or len(query) > 200:
        raise ValueError("Search must be 200 characters or fewer.")
    terms = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
    if not terms:
        raise ValueError("Enter a part, symptom, or service term.")
    if len(terms) > 12:
        raise ValueError("Use no more than 12 search terms.")
    if not isinstance(offset, int) or offset < 0 or offset > 100000:
        raise ValueError("Invalid search page.")
    expression = " AND ".join('"' + term + '"' for term in terms)
    with closing(open_index()) as db:
        total = db.execute("SELECT count(*) FROM pages WHERE pages MATCH ?", (expression,)).fetchone()[0]
        results = db.execute(
            "SELECT rowid, snippet(pages, 0, '', '', ' ... ', 24) "
            "FROM pages WHERE pages MATCH ? ORDER BY rank LIMIT 25 OFFSET ?",
            (expression, offset),
        ).fetchall()
    return {"total": total, "results": [{"page": page, "excerpt": " ".join(text.split())} for page, text in results]}
