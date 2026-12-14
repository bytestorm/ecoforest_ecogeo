"""Request and failure counters of the gateway polling (#34), without Home Assistant imports.

Counters are cumulative since Home Assistant started. "Retries" are the extra attempts made when the gateway
answers busy (-4 / -5) or garbage: they show how hard the gateway is pushed better than the failures do.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass

from .api_types import DataTypes


def block_name(dt: int, address: int, length: int) -> str:
    """R5058/8 for registers 5058-5065, C50/4 for coils 50-53."""
    return f"{'C' if dt == DataTypes.Coil else 'R'}{address}/{length}"


@dataclass
class BlockStats:
    reads: int = 0          # successful reads
    failures: int = 0       # reads that failed after every retry
    retries: int = 0        # extra attempts (gateway busy or bad reply)
    given_up: int = 0       # times an optional block was given up after MAX_OPTIONAL_FAILURES polls in a row
    last_ok: float | None = None    # unix time of the last successful read
    last_error: str | None = None

    def ok(self) -> None:
        self.reads += 1
        self.last_ok = time.time()

    def failed(self, err: Exception) -> None:
        self.failures += 1
        self.last_error = str(err)[:200]


class PollStats:
    def __init__(self) -> None:
        self.started = time.time()
        self.blocks: dict[str, BlockStats] = {}
        self.requests = 0               # requests sent to the gateway (reads, retries included, and writes)
        self.writes = 0
        self.polls = 0                  # scheduled polls (the re-read after a write is not one)
        self.failed_polls = 0
        self.last_poll_duration: float | None = None   # seconds
        self.last_poll_requests: int | None = None
        self._poll_start: float | None = None
        self._poll_requests_start = 0

    def block(self, dt: int, address: int, length: int) -> BlockStats:
        return self.blocks.setdefault(block_name(dt, address, length), BlockStats())

    def page(self, op: int) -> BlockStats:
        """Counters of a G2 page (P2148...)."""
        return self.blocks.setdefault(f"P{op}", BlockStats())

    def poll_started(self) -> None:
        self.polls += 1
        self._poll_start = time.monotonic()
        self._poll_requests_start = self.requests

    def poll_read(self) -> None:
        """Every block of the poll has been read (or given up)."""
        if self._poll_start is not None:
            self.last_poll_duration = round(time.monotonic() - self._poll_start, 2)
            self.last_poll_requests = self.requests - self._poll_requests_start

    def poll_failed(self) -> None:
        self.failed_polls += 1
        self.poll_read()

    @property
    def failures(self) -> int:
        return sum(b.failures for b in self.blocks.values())

    @property
    def retries(self) -> int:
        return sum(b.retries for b in self.blocks.values())

    def as_dict(self) -> dict:
        return {
            "started": self.started,
            "polls": self.polls,
            "failed_polls": self.failed_polls,
            "requests": self.requests,
            "writes": self.writes,
            "read_failures": self.failures,
            "read_retries": self.retries,
            "last_poll_duration": self.last_poll_duration,
            "last_poll_requests": self.last_poll_requests,
            "blocks": {name: asdict(b) for name, b in sorted(self.blocks.items())},
        }
