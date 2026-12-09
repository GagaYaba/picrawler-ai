"""Cost cap of the fallback API, enforced by the code (decisions D-14, section 2.2).

- The cap is 5 EUR per month and the block is at 4 EUR: the code refuses any call whose
  worst-case cost would take the month's spending past the block.
- Before a call, the worst case (maximum tokens at the tariff) is reserved. Reservations
  still open count toward the block, so two calls in flight cannot both pass.
- The ledger is a local JSON file written atomically. If it cannot be read or written,
  the fallback API is blocked (fail closed).
- Amounts are integers in micro-euros: no float rounding.
"""

import json
import math
import os
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from picrawler_ai.errors import BudgetBlockedError
from picrawler_ai.ports import PaidThinker, Thinker, Usage

MICRO = 1_000_000
BLOCK_EUR = Decimal(4)
CAP_EUR = Decimal(5)


@dataclass(frozen=True, slots=True)
class Tariff:
    """Price per million tokens, with the date it was read in the provider's contract."""

    input_eur_per_million: Decimal
    output_eur_per_million: Decimal
    as_of: date

    def cost_micro_eur(self, input_tokens: int, output_tokens: int) -> int:
        # EUR per million tokens equals micro-EUR per token.
        total = (
            self.input_eur_per_million * input_tokens + self.output_eur_per_million * output_tokens
        )
        return math.ceil(total)


@dataclass(frozen=True, slots=True)
class Reservation:
    id: int
    micro_eur: int


class CostGuard:
    def __init__(
        self,
        ledger_path: Path,
        tariff: Tariff,
        clock: Callable[[], datetime],
        *,
        block_eur: Decimal = BLOCK_EUR,
        cap_eur: Decimal = CAP_EUR,
    ) -> None:
        if block_eur > cap_eur:
            raise ValueError("the block must not be above the cap")
        self._path = ledger_path
        self._tariff = tariff
        self._clock = clock
        self._block = int(block_eur * MICRO)
        self._cap = int(cap_eur * MICRO)
        self._lock = threading.Lock()
        self._open: dict[int, int] = {}
        self._next_id = 0
        self._broken = False

    def reserve(self, max_input_tokens: int, max_output_tokens: int) -> Reservation:
        """Reserve the worst-case cost of one call, or raise ``BudgetBlockedError``."""
        worst = self._tariff.cost_micro_eur(max_input_tokens, max_output_tokens)
        with self._lock:
            if self._broken:
                raise BudgetBlockedError("the cost ledger could not be written")
            spent = self._spent_micro()
            projected = spent + sum(self._open.values()) + worst
            if spent >= self._cap or projected > self._block:
                raise BudgetBlockedError("the monthly cost cap would be exceeded")
            self._next_id += 1
            self._open[self._next_id] = worst
            return Reservation(self._next_id, worst)

    def commit(self, reservation: Reservation, usage: Usage | None) -> None:
        """Record the real cost of a call. Without usage, the worst case is recorded."""
        with self._lock:
            self._open.pop(reservation.id, None)
            cost = (
                reservation.micro_eur
                if usage is None
                else self._tariff.cost_micro_eur(usage.input_tokens, usage.output_tokens)
            )
            try:
                spent = self._spent_micro()
            except BudgetBlockedError:
                self._broken = True
                raise
            try:
                self._write(spent + cost)
            except OSError as error:
                self._broken = True
                raise BudgetBlockedError("the cost ledger could not be written") from error

    def release(self, reservation: Reservation) -> None:
        """Cancel a reservation for a call that was never sent."""
        with self._lock:
            self._open.pop(reservation.id, None)

    def spent_eur(self) -> Decimal | None:
        """Spending of the current month, or ``None`` when the ledger is unreadable."""
        with self._lock:
            try:
                return Decimal(self._spent_micro()) / MICRO
            except BudgetBlockedError:
                return None

    def _month(self) -> str:
        return self._clock().astimezone(UTC).strftime("%Y-%m")

    def _spent_micro(self) -> int:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return 0
        except OSError as error:
            raise BudgetBlockedError("the cost ledger cannot be read") from error
        try:
            data = json.loads(raw)
            month, spent = data["month"], data["spent_micro_eur"]
            if not isinstance(month, str) or not isinstance(spent, int) or spent < 0:
                raise ValueError("bad ledger content")
        except (ValueError, KeyError, TypeError) as error:
            raise BudgetBlockedError("the cost ledger is corrupt") from error
        return spent if month == self._month() else 0

    def _write(self, spent_micro: int) -> None:
        content = json.dumps({"month": self._month(), "spent_micro_eur": spent_micro})
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".ledger-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._path)
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise


class GuardedThinker(Thinker):
    """Wraps a paid model: every call goes through the cost guard.

    If the call is interrupted or fails after it started, the worst case is recorded:
    the provider may have billed it.
    """

    def __init__(self, inner: PaidThinker, guard: CostGuard) -> None:
        self._inner = inner
        self._guard = guard

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        reservation = self._guard.reserve(
            self._inner.max_input_tokens, self._inner.max_output_tokens
        )
        usage: Usage | None = None
        try:
            async with aclosing(self._inner.stream(system, user)) as stream:
                async for piece in stream:
                    yield piece
            usage = self._inner.last_usage
        finally:
            self._guard.commit(reservation, usage)
