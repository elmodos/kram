"""The rows of the progress dialog's log ("Details"): lines, and rows of something that runs (a download, a package
rpm installs, a scriptlet), which are updated in place by their key.

What runs is at the end of the log, where it is in sight; a row that is over settles above it, after the rows that
were over before. The model tells the view one splice per change (`LogView.splice_log`), so a front end keeps a plain
list and redraws only what changed.
"""
from collections.abc import Hashable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from .columns import human_size

State = Literal["", "running", "done", "skipped", "warning", "failed"]
TIME_WIDTH = 8  # "12:00:05"


@dataclass(frozen=True)
class LogRow:
    """`time` "": it goes on from the row above (what a scriptlet printed, an error's other lines). `done` and
    `total` are bytes: both known, a running row has a percentage; `done` alone, only its amount; neither, only that
    it runs. `amount` False: they are no bytes (rpm counts in its own units) and give the percentage only. `output`: a
    program's own words, in a fixed-width font."""
    text: str
    time: str = ""
    state: State = ""
    done: int | None = None
    total: int | None = None
    output: bool = False
    amount: bool = True

    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def percent(self) -> int | None:
        """Of a running row whose size is known; 100 only once everything is there."""
        if not self.running or not self.total or self.done is None:
            return None
        return min(100, 100 * max(self.done, 0) // self.total)

    @property
    def size(self) -> str:
        """The amount at the row's end: the whole size where it is known, else what is there so far."""
        n = (self.total if self.total else self.done) if self.amount else 0
        return human_size(n) if n else ""

    def plain(self) -> str:
        """The row as a line of text."""
        return f"{self.time:{TIME_WIDTH}}  {self.text}".rstrip()


class LogView(Protocol):
    def splice_log(self, at: int, removed: int, rows: list[LogRow]) -> None:
        """Put `rows` in place of the `removed` rows from the index `at`."""
        ...


class ProgressLog:
    def __init__(self, view: LogView):
        self._view = view
        self.rows: list[LogRow] = []
        self._keys: list[Hashable | None] = []  # of the row at the same index
        self._settled = 0  # the rows before it are over, the ones from it on are running

    def append(self, row: LogRow) -> None:
        """A row that is over, after the others that are."""
        self._splice(self._settled, 0, [row], [None])
        self._settled += 1

    def put(self, key: Hashable, row: LogRow) -> None:
        """The row of `key`, in place of the one it had. It keeps the time it started at."""
        at = self._keys.index(key) if key in self._keys else None
        if at is not None:
            row = replace(row, time=self.rows[at].time)
            if self.rows[at] == row:
                return
        if at is None and not row.running:
            self._splice(self._settled, 0, [row], [key])
            self._settled += 1
        elif at is None:
            self._splice(len(self.rows), 0, [row], [key])
        elif row.running == (at >= self._settled):  # it stays where it is
            self._splice(at, 1, [row], [key])
        elif row.running:  # it was over and runs again: to the end
            last = len(self.rows)
            self._splice(at, last - at, [*self.rows[at + 1:], row], [*self._keys[at + 1:], key])
            self._settled -= 1
        else:  # over: before the ones that still run
            s = self._settled
            self._splice(s, at - s + 1, [row, *self.rows[s:at]], [key, *self._keys[s:at]])
            self._settled += 1

    def get(self, key: Hashable) -> LogRow | None:
        return self.rows[self._keys.index(key)] if key in self._keys else None

    def running(self) -> list[Hashable]:
        """The keys of the rows that run."""
        return list(self._keys[self._settled:])

    def settle(self, state: State = "done") -> None:
        """Nothing runs any more (a request ended, however it did): no row is left turning."""
        for key in self.running():
            self.put(key, replace(self.get(key), state=state))

    def _splice(self, at: int, removed: int, rows: list[LogRow], keys: list[Hashable | None]) -> None:
        self.rows[at:at + removed] = rows
        self._keys[at:at + removed] = keys
        self._view.splice_log(at, removed, rows)
