"""Writing and reading shared fleet files on Windows: os.replace fails with PermissionError as long as another process
holds the file open (23.11: 5 economy_error in 10 minutes on a shared donor state file)."""
from __future__ import annotations

import os
import time
from pathlib import Path

RETRIES = 5
PAUSE = 0.03


def read_text(path, retries: int = RETRIES, pause: float = PAUSE) -> str:
    """Read a file; on PermissionError wait and retry. Other OSError (missing file) — raise at once."""
    for i in range(retries):
        try:
            return Path(path).read_text(encoding="utf-8")
        except PermissionError:
            if i == retries - 1:
                raise
            time.sleep(pause * (i + 1))
    raise PermissionError(str(path))  # unreachable


def write_text_atomic(path, text: str, retries: int = RETRIES, pause: float = PAUSE) -> bool:
    """Write to a temp file with a process-unique name and os.replace with retries.
    False — failed (file busy): the caller silently skips this time."""
    path = Path(path)
    tmp = path.with_name(f"{path.stem}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for i in range(retries):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:
                if i < retries - 1:
                    time.sleep(pause * (i + 1))
        return False
    except OSError:
        return False
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
