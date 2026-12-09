"""Quiet hours: no listening and no answer from 22:00 to 07:00 (decision D-16)."""

from collections.abc import Callable
from datetime import datetime, time

from picrawler_ai.errors import QuietHoursError

QUIET_START = time(22, 0)
QUIET_END = time(7, 0)


class QuietHours:
    """``clock`` returns the current time of day in the owner's time zone."""

    def __init__(
        self,
        clock: Callable[[], datetime],
        start: time = QUIET_START,
        end: time = QUIET_END,
    ) -> None:
        self._clock = clock
        self._start = start
        self._end = end

    def is_quiet(self) -> bool:
        now = self._clock().time()
        if self._start <= self._end:
            return self._start <= now < self._end
        return now >= self._start or now < self._end

    def check(self) -> None:
        """Raise ``QuietHoursError`` during the quiet hours."""
        if self.is_quiet():
            raise QuietHoursError("quiet hours")
