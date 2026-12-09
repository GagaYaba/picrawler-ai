from datetime import UTC, datetime

import pytest

from picrawler_ai.fakes import FakeSpeechToText, FakeSynthesizer, FakeThinker
from picrawler_ai.pipeline import Pipeline
from picrawler_ai.quiet_hours import QuietHours


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 9, hour, minute, tzinfo=UTC)


@pytest.fixture
def daytime() -> QuietHours:
    return QuietHours(lambda: at(14))


def make_pipeline(thinker, quiet_hours, stt=None, tts=None) -> Pipeline:
    return Pipeline(stt or FakeSpeechToText(), thinker, tts or FakeSynthesizer(), quiet_hours)


@pytest.fixture
def make(daytime):
    def build(script="[happy]\nBonjour ! Je suis là.", **kwargs):
        return make_pipeline(FakeThinker(script, **kwargs), daytime)

    return build
