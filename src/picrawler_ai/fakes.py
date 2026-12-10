"""Scripted stages for tests and trials only. Their answers are not real."""

import asyncio
from collections.abc import AsyncIterator

from picrawler_ai.ports import PaidThinker, SpeechToText, Synthesizer, Thinker, Usage

FAKE_WAV = b"RIFF\x24\x00\x00\x00WAVEfake"


class FakeSpeechToText(SpeechToText):
    def __init__(self, text: str = "bonjour") -> None:
        self._text = text

    async def transcribe(self, pcm: bytes, sample_rate_hz: int) -> str:
        return self._text


class FakeThinker(Thinker):
    """Streams a script in small pieces, like a model would."""

    def __init__(
        self,
        script: str = "[happy]\nBonjour ! Je suis là.",
        *,
        piece_size: int = 4,
        delay_s: float = 0.0,
        fail_after: int | None = None,
    ) -> None:
        self._script = script
        self._piece_size = piece_size
        self._delay_s = delay_s
        self._fail_after = fail_after
        self.prompts: list[tuple[str, str]] = []

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        self.prompts.append((system, user))
        for count, start in enumerate(range(0, len(self._script), self._piece_size)):
            if self._fail_after is not None and count >= self._fail_after:
                raise RuntimeError("scripted failure")
            if self._delay_s:
                await asyncio.sleep(self._delay_s)
            yield self._script[start : start + self._piece_size]


class FakePaidThinker(FakeThinker, PaidThinker):
    """A scripted stand-in for a billed model: no network."""

    def __init__(
        self,
        script: str = "[neutral]\nOui.",
        *,
        max_input_tokens: int = 100,
        max_output_tokens: int = 50,
        usage: Usage | None = None,
        fail_after: int | None = None,
    ) -> None:
        super().__init__(script, fail_after=fail_after)
        self._max_input_tokens = max_input_tokens
        self._max_output_tokens = max_output_tokens
        self._usage = usage

    @property
    def max_input_tokens(self) -> int:
        return self._max_input_tokens

    @property
    def max_output_tokens(self) -> int:
        return self._max_output_tokens

    @property
    def last_usage(self) -> Usage | None:
        return self._usage


class FakeSynthesizer(Synthesizer):
    def __init__(self) -> None:
        self.sentences: list[str] = []

    async def synthesize(self, text: str) -> bytes:
        self.sentences.append(text)
        return FAKE_WAV
