#!/usr/bin/env python3
"""Incrementally add local OCR text to each page of the workshop manual."""

import fcntl
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import manual_index

OCR_ROOT = Path.home() / ".local/share/ridgeline-ocr/usr"
TEMPERATURE = Path("/sys/class/thermal/thermal_zone0/temp")
PARALLEL_PAGES = 3


def ocr_page(page, pdf=manual_index.PDF):
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    local = OCR_ROOT / "bin/tesseract"
    command = str(local) if local.is_file() else "tesseract"
    if local.is_file():
        env["LD_LIBRARY_PATH"] = str(OCR_ROOT / "lib/aarch64-linux-gnu")
        env["TESSDATA_PREFIX"] = str(OCR_ROOT / "share/tesseract-ocr/5/tessdata")
    image = subprocess.run(
        ["pdftoppm", "-f", str(page), "-l", str(page), "-r", "180", "-jpeg",
         "-jpegopt", "quality=95", "-singlefile", str(pdf)],
        capture_output=True, timeout=120, check=True,
    )
    text = subprocess.run(
        [command, "stdin", "stdout", "-l", "eng", "--psm", "11"],
        input=image.stdout, capture_output=True, env=env, timeout=180, check=True,
    )
    return text.stdout.decode("utf-8", errors="replace")


def wait_for_cooling():
    temperature = int(TEMPERATURE.read_text().strip())
    if temperature < 70000:
        return
    print("Pausing OCR while the Pi cools.", flush=True)
    while temperature >= 65000:
        time.sleep(30)
        temperature = int(TEMPERATURE.read_text().strip())
    print("Resuming OCR.", flush=True)


def set_metadata(db, key, value):
    db.execute(
        "INSERT INTO metadata(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def run():
    manual_index.DIRECTORY.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (manual_index.DIRECTORY / "ocr.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Manual OCR is already running.") from None
        if not manual_index.DATABASE.is_file() or not manual_index.PDF.is_file():
            raise RuntimeError("Install the workshop manual index before starting OCR.")
        initial = manual_index.DATABASE.stat()
        db = sqlite3.connect(manual_index.DATABASE, timeout=20)
        try:
            metadata = dict(db.execute("SELECT key, value FROM metadata"))
            total = int(metadata["pages"])
            completed = int(metadata.get("ocr_pages", "0"))
            if not 0 <= completed <= total:
                raise RuntimeError("Invalid manual OCR progress.")
            if completed == total:
                return
            set_metadata(db, "ocr_state", "running")
            set_metadata(db, "ocr_session_start_pages", completed)
            set_metadata(db, "ocr_session_started_at", time.time())
            db.commit()
            with ThreadPoolExecutor(max_workers=PARALLEL_PAGES) as executor:
                for first_page in range(completed + 1, total + 1, PARALLEL_PAGES):
                    wait_for_cooling()
                    pages = range(first_page, min(first_page + PARALLEL_PAGES, total + 1))
                    futures = [(page, executor.submit(ocr_page, page)) for page in pages]
                    for page, future in futures:
                        text = future.result()
                        current = manual_index.DATABASE.stat()
                        if (current.st_dev, current.st_ino) != (initial.st_dev, initial.st_ino):
                            raise RuntimeError("The manual index changed while OCR was running; restart OCR.")
                        row = db.execute("SELECT text FROM pages WHERE rowid=?", (page,)).fetchone()
                        if row is None:
                            raise RuntimeError(f"Manual index is missing page {page}.")
                        db.execute("UPDATE pages SET text=? WHERE rowid=?", (row[0] + "\n" + text, page))
                        set_metadata(db, "ocr_pages", page)
                        set_metadata(db, "ocr_state", "complete" if page == total else "running")
                        db.commit()
                        if page % 25 == 0 or page == total:
                            print(f"OCR indexed {page}/{total} pages.", flush=True)
        except (OSError, sqlite3.Error, subprocess.SubprocessError, RuntimeError, ValueError, KeyError) as error:
            db.rollback()
            try:
                current = manual_index.DATABASE.stat()
                if (current.st_dev, current.st_ino) == (initial.st_dev, initial.st_ino):
                    set_metadata(db, "ocr_state", "failed")
                    db.commit()
            except (OSError, sqlite3.Error) as status_error:
                print(f"Could not save OCR failure state: {status_error}", file=sys.stderr)
            raise RuntimeError(f"Manual OCR failed: {error}") from error
        finally:
            db.close()


if __name__ == "__main__":
    try:
        run()
    except (OSError, sqlite3.Error, RuntimeError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
