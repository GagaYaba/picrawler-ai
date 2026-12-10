import pytest

from picrawler_ai.errors import QuietHoursError
from picrawler_ai.quiet_hours import QuietHours
from tests.conftest import at


@pytest.mark.parametrize(
    ("hour", "minute", "quiet"),
    [
        (21, 59, False),
        (22, 0, True),
        (23, 30, True),
        (0, 0, True),
        (6, 59, True),
        (7, 0, False),
        (12, 0, False),
    ],
)
def test_quiet_from_22_to_7(hour, minute, quiet):
    assert QuietHours(lambda: at(hour, minute)).is_quiet() is quiet


def test_check_raises_only_when_quiet():
    QuietHours(lambda: at(12)).check()
    with pytest.raises(QuietHoursError):
        QuietHours(lambda: at(23)).check()
