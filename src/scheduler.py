from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


class ConcurrentExecutionError(RuntimeError):
    """Raised when another instance of the monitor is already running."""


@contextmanager
def execution_lock(lock_path: str | Path) -> Iterator[None]:
    """Acquire a non-blocking exclusive file lock (macOS/Linux and Windows)."""
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+", encoding="utf-8")
    try:
        try:
            if sys.platform == "win32":
                handle.seek(0)
                if os.path.getsize(path) == 0:
                    handle.write("0")
                    handle.flush()
                    handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ConcurrentExecutionError(
                f"Another monitoring run is already in progress (lock: {path})"
            ) from exc
        yield
    finally:
        try:
            if sys.platform == "win32":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()
