#!/usr/bin/env python3
"""Build a private, local full-text index and copy of the owner's manual."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile


def build(source, destination):
    source = source.resolve(strict=True)
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    pdf_info = subprocess.run(["pdfinfo", str(source)], capture_output=True, text=True, check=True)
    match = re.search(r"^Pages:\s*(\d+)\s*$", pdf_info.stdout, re.MULTILINE)
    if not match:
        raise RuntimeError("Could not determine the manual's page count.")
    expected_pages = int(match.group(1))

    pdf_fd, pdf_tmp = tempfile.mkstemp(prefix=".manual-", suffix=".pdf", dir=destination)
    db_fd, db_tmp = tempfile.mkstemp(prefix=".manual-", suffix=".sqlite", dir=destination)
    os.close(pdf_fd)
    os.close(db_fd)
    pdf_tmp, db_tmp = Path(pdf_tmp), Path(db_tmp)
    try:
        shutil.copyfile(source, pdf_tmp)
        digest = hashlib.sha256()
        with pdf_tmp.open("rb") as file:
            for block in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(block)
        db = sqlite3.connect(db_tmp)
        try:
            db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE VIRTUAL TABLE pages USING fts5(text, tokenize='unicode61')")
            errors = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
            process = subprocess.Popen(
                ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf_tmp), "-"],
                stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8",
            )
            count = 0
            empty = 0
            buffer = ""
            try:
                while True:
                    chunk = process.stdout.read(65536)
                    if not chunk:
                        break
                    buffer += chunk
                    parts = buffer.split("\f")
                    buffer = parts.pop()
                    for page in parts:
                        count += 1
                        empty += not bool(page.strip())
                        db.execute("INSERT INTO pages(rowid, text) VALUES (?, ?)", (count, page))
                        if count % 500 == 0:
                            print(f"Indexed {count}/{expected_pages} pages", flush=True)
                if buffer.strip():
                    raise RuntimeError("Text extraction ended without a page boundary.")
                if process.wait() != 0:
                    errors.seek(0)
                    raise RuntimeError(f"PDF text extraction failed: {errors.read(1000)}")
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.terminate()
                    process.wait()
                errors.close()
            if count != expected_pages:
                raise RuntimeError(f"Expected {expected_pages} pages, extracted {count}.")
            db.executemany("INSERT INTO metadata(key, value) VALUES (?, ?)", [
                ("pages", str(count)),
                ("empty_pages", str(empty)),
                ("sha256", digest.hexdigest()),
            ])
            db.commit()
        finally:
            db.close()
        os.replace(pdf_tmp, destination / "workshop-manual.pdf")
        os.replace(db_tmp, destination / "workshop-manual.sqlite")
        print(f"Done: {count} pages; {empty} pages have no extractable text.", flush=True)
    finally:
        pdf_tmp.unlink(missing_ok=True)
        db_tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--destination", type=Path, default=Path.home() / ".local/share/ridgeline-manual")
    args = parser.parse_args()
    try:
        build(args.source, args.destination)
    except (OSError, sqlite3.Error, subprocess.SubprocessError, RuntimeError) as error:
        print(f"Could not index workshop manual: {error}", file=sys.stderr)
        sys.exit(1)
