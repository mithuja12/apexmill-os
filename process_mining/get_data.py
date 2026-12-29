"""Fetch the 4TU production log from its source when it is missing (python -m process_mining.get_data).

The log is not in the repository. Its terms (4TU General Terms of Use) allow non-commercial use with credit to the
author, so only the demo fetches it by itself (app.py). The download is checked against the published checksum.
"""
from __future__ import annotations

import hashlib
import io
import os
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from process_mining.benchmark import FOURTU_CSV

URL = "https://data.4tu.nl/file/67d71073-7ece-4455-9840-9d48ee480160/68a909ed-ea0c-4e30-841a-4bce336e8e8c"
MD5 = "46174bf470258f9895dd153c78bc8b61"      # of data.zip, as published by 4TU
MAX_BYTES = 5_000_000


def fetch(path: Path = FOURTU_CSV, url: str = URL) -> bool:
    """True if the log is there, downloading it first if needed. False if it can't be downloaded or is not as expected."""
    path = Path(path)
    if path.exists():
        return True
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            raw = r.read(MAX_BYTES)
        if hashlib.md5(raw).hexdigest() != MD5:
            return False
        csv = zipfile.ZipFile(io.BytesIO(raw)).read("Production_Data.csv")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(csv)
        os.replace(tmp, path)          # never a half-written file, even with two visitors at once
        return True
    except (OSError, zipfile.BadZipFile, KeyError):
        return False


if __name__ == "__main__":
    ok = fetch()
    print("The data is in place." if ok else "The download did not work. See data/external/README.md.")
    raise SystemExit(0 if ok else 1)
