import json
import threading
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from picrawler_ai.cost_guard import CostGuard, GuardedThinker, Tariff
from picrawler_ai.errors import BudgetBlockedError
from picrawler_ai.fakes import FakePaidThinker
from picrawler_ai.ports import Usage

# One micro-euro per token for input and output: 1 EUR per million tokens.
TARIFF = Tariff(Decimal(1), Decimal(1), date(2026, 12, 9))
EUR = 1_000_000


class Clock:
    def __init__(self, month=12):
        self.month = month

    def __call__(self):
        return datetime(2026, self.month, 15, 12, tzinfo=UTC)


def _guard(tmp_path, clock=None, **kwargs):
    return CostGuard(tmp_path / "ledger.json", TARIFF, clock or Clock(), **kwargs)


def _spend(guard, micro):
    guard.commit(guard.reserve(micro, 0), Usage(micro, 0))


def test_a_call_up_to_exactly_the_block_is_allowed(tmp_path):
    guard = _guard(tmp_path)

    guard.reserve(4 * EUR, 0)


def test_a_call_that_would_cross_the_block_is_refused(tmp_path):
    guard = _guard(tmp_path)
    _spend(guard, 3 * EUR)

    with pytest.raises(BudgetBlockedError):
        guard.reserve(EUR + 1, 0)
    guard.reserve(EUR, 0)


def test_at_the_block_nothing_more_is_allowed(tmp_path):
    guard = _guard(tmp_path)
    _spend(guard, 4 * EUR)

    with pytest.raises(BudgetBlockedError):
        guard.reserve(1, 0)


def test_open_reservations_count_toward_the_block(tmp_path):
    guard = _guard(tmp_path)
    guard.reserve(3 * EUR, 0)

    with pytest.raises(BudgetBlockedError):
        guard.reserve(2 * EUR, 0)


def test_two_threads_cannot_both_reserve_the_last_euros(tmp_path):
    guard = _guard(tmp_path)
    results = []

    def attempt():
        try:
            guard.reserve(3 * EUR, 0)
            results.append("ok")
        except BudgetBlockedError:
            results.append("blocked")

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == ["blocked", "ok"]


def test_release_frees_the_reservation(tmp_path):
    guard = _guard(tmp_path)
    reservation = guard.reserve(3 * EUR, 0)
    guard.release(reservation)

    guard.reserve(3 * EUR, 0)


def test_the_ledger_survives_a_restart(tmp_path):
    _spend(_guard(tmp_path), 3 * EUR)

    assert _guard(tmp_path).spent_eur() == Decimal(3)


def test_the_ledger_starts_again_each_month(tmp_path):
    clock = Clock(month=12)
    guard = _guard(tmp_path, clock)
    _spend(guard, 4 * EUR)
    clock.month = 1

    assert guard.spent_eur() == Decimal(0)
    guard.reserve(EUR, 0)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "{}",
        '{"month": "2026-12", "spent_micro_eur": -1}',
        '{"month": 5, "spent_micro_eur": 1}',
    ],
)
def test_a_corrupt_ledger_blocks_the_fallback(tmp_path, content):
    (tmp_path / "ledger.json").write_text(content)
    guard = _guard(tmp_path)

    with pytest.raises(BudgetBlockedError):
        guard.reserve(1, 0)
    assert guard.spent_eur() is None


def test_an_unreadable_ledger_blocks_the_fallback(tmp_path):
    (tmp_path / "ledger.json").mkdir()

    with pytest.raises(BudgetBlockedError):
        _guard(tmp_path).reserve(1, 0)


def test_a_failed_write_blocks_the_next_calls(tmp_path):
    blocked = tmp_path / "ledger.json"
    guard = CostGuard(blocked, TARIFF, Clock())
    reservation = guard.reserve(10, 0)
    blocked.mkdir()  # replacing the file by a directory makes the write fail

    with pytest.raises(BudgetBlockedError):
        guard.commit(reservation, Usage(10, 0))
    with pytest.raises(BudgetBlockedError):
        guard.reserve(1, 0)


def test_a_cost_above_the_reservation_is_recorded_as_it_is(tmp_path):
    guard = _guard(tmp_path)
    reservation = guard.reserve(10, 0)
    guard.commit(reservation, Usage(50, 0))

    assert guard.spent_eur() == Decimal(50) / EUR


def test_without_usage_the_worst_case_is_recorded(tmp_path):
    guard = _guard(tmp_path)
    guard.commit(guard.reserve(10, 5), None)

    assert guard.spent_eur() == Decimal(15) / EUR


def test_writes_are_atomic_and_leave_no_temporary_file(tmp_path):
    guard = _guard(tmp_path)
    _spend(guard, 7)

    assert [p.name for p in tmp_path.iterdir()] == ["ledger.json"]
    assert json.loads((tmp_path / "ledger.json").read_text()) == {
        "month": "2026-12",
        "spent_micro_eur": 7,
    }


def test_the_tariff_rounds_up():
    tariff = Tariff(Decimal("0.15"), Decimal("0.6"), date(2026, 12, 9))

    assert tariff.cost_micro_eur(1, 1) == 1  # 0.75 rounds up


def test_block_cannot_be_above_the_cap(tmp_path):
    with pytest.raises(ValueError):
        _guard(tmp_path, block_eur=Decimal(6))


async def test_guarded_thinker_records_the_real_usage(tmp_path):
    guard = _guard(tmp_path)
    paid = FakePaidThinker(usage=Usage(20, 5), max_input_tokens=100, max_output_tokens=50)

    pieces = [p async for p in GuardedThinker(paid, guard).stream("s", "u")]

    assert "".join(pieces).startswith("[neutral]")
    assert guard.spent_eur() == Decimal(25) / EUR


async def test_guarded_thinker_refuses_when_blocked_and_never_calls_the_model(tmp_path):
    guard = _guard(tmp_path)
    _spend(guard, 4 * EUR)
    paid = FakePaidThinker()

    with pytest.raises(BudgetBlockedError):
        [p async for p in GuardedThinker(paid, guard).stream("s", "u")]
    assert paid.prompts == []


async def test_guarded_thinker_records_the_worst_case_when_the_call_fails(tmp_path):
    guard = _guard(tmp_path)
    paid = FakePaidThinker(fail_after=1, max_input_tokens=100, max_output_tokens=50)

    with pytest.raises(RuntimeError):
        [p async for p in GuardedThinker(paid, guard).stream("s", "u")]

    assert guard.spent_eur() == Decimal(150) / EUR


async def test_guarded_thinker_records_the_worst_case_when_interrupted(tmp_path):
    guard = _guard(tmp_path)
    paid = FakePaidThinker(max_input_tokens=100, max_output_tokens=50, usage=Usage(1, 1))
    stream = GuardedThinker(paid, guard).stream("s", "u")

    await anext(stream)
    await stream.aclose()

    assert guard.spent_eur() == Decimal(150) / EUR
