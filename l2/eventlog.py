"""Structured bot log: one JSON line per event.

Each bot writes what its character sees; merging the logs is done separately.
Fields always present: t (unix time, s), bot (bot name), ev (event type).

buffered=True — writes without waiting for disk in the asyncio loop: a line goes into the log's buffer, and a single
per-process background thread flushes the buffers of all logs every FLUSH_S (one write and one flush per log per pass).
With buffered=False (default: tests, tools) a line is written and flushed immediately, as before.

Rotation (ROTATE_S > 0, buffered only): the writer thread itself cuts the file — after writing a batch, when the period
changes (int(time // ROTATE_S), each bot has its own offset up to 60 s), it closes the file, os.replace -> <dir>/seg/<name>.<UTC YYYYMMDD-HHMMSS>.jsonl
and opens an empty one. Segments are read and deleted by the external converter tool. Busy with a reader — nothing lost, retry on the next pass.
"""

from __future__ import annotations

import atexit
import json
import os
import threading
import time
import weakref
import zlib
from pathlib import Path
from typing import Any, TextIO

FLUSH_S = 0.5      # background thread buffer flush interval, s
MAX_BUF = 20000    # lines in one log's buffer; beyond that new lines are discarded and counted (dropped)
ROTATE_S = 3600.0  # log rotation period, s (enabled 26.11); 0 — off. Takes effect after a process restart
SEG_DIR = "seg"    # segment directory next to the log

_lock = threading.Lock()
_buffered: "weakref.WeakSet[EventLog]" = weakref.WeakSet()  # logs with a buffer; one thread per process
_thread: threading.Thread | None = None


def _writer() -> None:
    while True:
        time.sleep(FLUSH_S)
        with _lock:
            logs = list(_buffered)
        for log in logs:
            log._drain()


def _ensure_thread() -> None:
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_writer, name="eventlog-writer", daemon=True)
            _thread.start()


def _drain_all() -> None:  # on a normal process exit, write out the remainder
    with _lock:
        logs = list(_buffered)
    for log in logs:
        log._drain()


atexit.register(_drain_all)


class EventLog:
    def __init__(self, bot: str, path: str | Path | None = None, *, packets: bool = False,
                 buffered: bool = False, rotate_s: float | None = None) -> None:
        self.bot = bot
        self.packets = packets
        self.buffered = bool(buffered)
        self._fh: TextIO | None = None
        self._buf: list[str] = []
        self._buf_lock = threading.Lock()   # line buffer; file writes go under _io_lock so ordering is not broken
        self._io_lock = threading.Lock()
        self.written = 0
        self.dropped = 0
        self.errors = 0
        self.rotations = 0
        self.rot_errors = 0
        self._clock = time.time
        self._rot = float(ROTATE_S if rotate_s is None else rotate_s) if self.buffered else 0.0
        self._skew = (zlib.crc32(bot.encode()) % 60) / 60 * min(60.0, self._rot)  # not 200 renames in one moment
        self._path: Path | None = None
        self._idx = 0
        self._reopen_due = False            # rotation closed the file, and opening a new one has not succeeded yet
        if path is not None:
            p = self._path = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            if self._rot > 0:
                self._idx = self._period(self._clock())
                try:
                    (p.parent / SEG_DIR).mkdir(exist_ok=True)   # the directory exists before the first rotation: readers use it to tell rotation is on
                    st = p.stat()
                    if st.st_size > 0 and self._period(st.st_mtime) != self._idx:  # idle longer than the period: a new period is not appended to the old file
                        if self._to_seg():
                            self.rotations += 1
                        else:
                            self.rot_errors += 1
                            self._idx = self._period(st.st_mtime)   # retried in the writer's very first pass
                except OSError:
                    pass
            self._fh = p.open("a", encoding="utf-8")
            if self.buffered:
                with _lock:
                    _buffered.add(self)
                _ensure_thread()

    def event(self, ev: str, **fields: Any) -> None:
        if self._fh is None:
            return
        record = {"t": round(time.time(), 3), "bot": self.bot, "ev": ev, **fields}
        line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        if self.buffered:
            with self._buf_lock:
                if len(self._buf) >= MAX_BUF:   # disk stalled for long: do not balloon memory, leave old data alone
                    self.dropped += 1
                    return
                self._buf.append(line)
            return
        self._fh.write(line)
        self._fh.flush()

    def _drain(self) -> None:
        """Flush the buffer to the file in one write. Does not raise: a disk error is only counted."""
        with self._io_lock:
            if self._reopen_due and self._fh is not None and not self._reopen():   # rotation left the file closed: the buffer waits
                return
            with self._buf_lock:
                batch, self._buf = self._buf, []
            fh = self._fh
            if fh is None:
                return
            if batch:
                try:
                    fh.write("".join(batch))
                    fh.flush()
                    self.written += len(batch)
                except Exception:  # noqa: BLE001 — the log must not crash a bot or the thread
                    self.errors += 1
                    return
            if self._rot > 0:
                self._rotate(fh)

    def _period(self, t: float) -> int:
        return int((t - self._skew) // self._rot)

    def _to_seg(self) -> bool:
        """Rename the closed log file to a segment seg/<name>.<UTC time>.jsonl. False — failed (busy with a reader)."""
        p = self._path
        try:
            seg = p.parent / SEG_DIR
            seg.mkdir(exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(self._clock()))
            dst, n = seg / f"{p.stem}.{stamp}.jsonl", 0
            while dst.exists():
                n += 1
                dst = seg / f"{p.stem}.{stamp}-{n:03d}.jsonl"
            os.replace(p, dst)
            return True
        except OSError:
            return False

    def _reopen(self) -> bool:
        try:
            self._fh = self._path.open("a", encoding="utf-8")
            self._reopen_due = False
            return True
        except OSError:
            self.errors += 1
            return False

    def _rotate(self, fh: TextIO) -> None:
        """Under _io_lock, after writing a batch: the period changed and the file has data — file to a segment, a new empty one opens."""
        idx = self._period(self._clock())
        if idx == self._idx:
            return
        try:
            if os.fstat(fh.fileno()).st_size == 0:
                self._idx = idx
                return
            self._reopen_due = True
            fh.close()
        except Exception:  # noqa: BLE001 — failed to close: next pass
            self.rot_errors += 1
            return
        if self._to_seg():
            self.rotations += 1
            self._idx = idx
        else:
            self.rot_errors += 1   # idx unchanged: retry on the next pass
        self._reopen()

    def packet(self, direction: str, channel: str, data: bytes) -> None:
        """Raw decrypted packet: enabled by the packets flag, needed when tracing the protocol."""
        if self.packets:
            self.event("pkt", dir=direction, ch=channel, op=f"0x{data[0]:02x}" if data else None,
                       len=len(data), hex=data.hex())

    def close(self) -> None:
        if self._fh is not None:
            if self.buffered:
                self._drain()
                with _lock:
                    _buffered.discard(self)
            with self._io_lock:
                fh, self._fh = self._fh, None
            try:
                fh.close()
            except Exception:  # noqa: BLE001
                pass


NULL_LOG = EventLog("-")
