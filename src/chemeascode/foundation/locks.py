"""Exclusive file locks that the operating system releases when their holder dies.

A lock file left behind by a killed process holds no lock and is taken over; only a live
holder refuses (#320). ``msvcrt.locking`` on Windows, ``flock`` elsewhere.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path


class LockHeld(ValueError):
    """Another live process holds the lock, or the lock file cannot be opened for writing."""


def try_lock(fd: int) -> bool:
    """Take an exclusive lock on *fd* without waiting (False: another process holds it). The
    operating system releases it when the process ends, however it ends."""
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextlib.contextmanager
def held_lock(lock: Path, busy: str, *, denied: str | None = None) -> Iterator[int]:
    """Hold *lock* for the ``with`` block and yield its open descriptor (the holder may write
    into it). *busy* is the message when a live process holds it. A lock file that cannot be
    opened for writing (another user created it) counts as held: :class:`LockHeld` with
    *denied*, or *busy* without it. The file is removed on release."""
    while True:
        try:
            fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
        except PermissionError as exc:
            raise LockHeld(denied or busy) from exc
        try:
            if not try_lock(fd):
                raise LockHeld(busy)
            try:
                same = os.path.samestat(os.fstat(fd), os.stat(lock))
            except FileNotFoundError:
                same = False
        except BaseException:
            os.close(fd)
            raise
        if same:  # else the holder removed the file between our open and lock: open the new one
            break
        os.close(fd)
    try:
        yield fd
    finally:
        if os.name == "nt":  # an open file cannot be removed; another run may hold it by now
            os.close(fd)
            with contextlib.suppress(OSError):
                lock.unlink()
        else:
            with contextlib.suppress(FileNotFoundError):
                lock.unlink()
            os.close(fd)
