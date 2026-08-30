"""Cross-platform advisory OS process lock for Phase 2 memory database operations."""

from __future__ import annotations

import datetime
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any

from .config import LOCK_FILE_PATH


def _is_pid_alive(pid: int) -> bool:
    """Check if a process ID is currently running on the local OS."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


class StoreLockError(Exception):
    """Raised when database lock acquisition fails or is active."""


class StoreLock:
    """Exclusive OS lock manager with diagnostic payload and stale lock recovery."""

    def __init__(
        self, lock_file: str | Path | None = None, timeout: float = 2.0
    ) -> None:
        self.lock_file = Path(lock_file or LOCK_FILE_PATH)
        self.timeout = timeout
        self.handle: Any = None
        self._is_acquired = False

    def _lock_file_os(self) -> bool:
        """Attempt non-blocking exclusive OS lock on opened handle."""
        if sys.platform == "win32":
            import msvcrt

            try:
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except (OSError, IOError):
                return False
        else:
            import fcntl

            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except (OSError, IOError):
                return False

    def _unlock_file_os(self) -> None:
        if self.handle and not self.handle.closed:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass

    def acquire(self) -> None:
        """Acquire exclusive lock; recover from stale locks if PID is no longer alive."""
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        start_time = time.time()

        while True:
            # Check for existing stale lock metadata if file exists
            if self.lock_file.exists():
                try:
                    data = json.loads(self.lock_file.read_text(encoding="utf-8"))
                    pid = int(data.get("pid", 0))
                    if pid > 0 and not _is_pid_alive(pid):
                        # Lock owner process died; clean up stale lock file
                        try:
                            self.lock_file.unlink(missing_ok=True)
                        except Exception:
                            pass
                except Exception:
                    pass

            try:
                self.handle = open(self.lock_file, "a+", encoding="utf-8")
                if self._lock_file_os():
                    payload = {
                        "pid": os.getpid(),
                        "hostname": socket.gethostname(),
                        "acquired_at": datetime.datetime.now(
                            datetime.timezone.utc
                        ).isoformat(),
                        "process_name": sys.argv[0],
                    }
                    self.handle.seek(0)
                    self.handle.truncate()
                    json.dump(payload, self.handle)
                    self.handle.flush()
                    self._is_acquired = True
                    return
                else:
                    self.handle.close()
                    self.handle = None
            except Exception:
                if self.handle:
                    try:
                        self.handle.close()
                    except Exception:
                        pass
                    self.handle = None

            if time.time() - start_time >= self.timeout:
                raise StoreLockError(
                    f"Could not acquire database lock on {self.lock_file} within {self.timeout}s"
                )
            time.sleep(0.05)

    def release(self) -> None:
        """Release lock and remove lock payload file."""
        if not self._is_acquired:
            return
        try:
            self._unlock_file_os()
            if self.handle:
                self.handle.close()
                self.handle = None
            if self.lock_file.exists():
                try:
                    self.lock_file.unlink(missing_ok=True)
                except Exception:
                    pass
        finally:
            self._is_acquired = False

    def __enter__(self) -> StoreLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.release()
