"""Ports of the three stages. Real adapters and fakes implement them."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Usage:
    """Tokens billed for one call of a paid model."""

    input_tokens: int
    output_tokens: int


class SpeechToText(ABC):
    @abstractmethod
    async def transcribe(self, pcm: bytes, sample_rate_hz: int) -> str:
        """Return the text of mono 16-bit PCM audio. The audio is not kept."""


class Thinker(ABC):
    @abstractmethod
    def stream(self, system: str, user: str) -> AsyncIterator[str]:
        """Yield the answer piece by piece."""


class PaidThinker(Thinker):
    """A model billed per token: the cost guard wraps it."""

    @property
    @abstractmethod
    def max_input_tokens(self) -> int:
        """Largest input a call can bill."""

    @property
    @abstractmethod
    def max_output_tokens(self) -> int:
        """Largest output a call can bill."""

    @property
    @abstractmethod
    def last_usage(self) -> Usage | None:
        """Usage reported by the provider for the last call, if any."""


class Synthesizer(ABC):
    @abstractmethod
    async def synthesize(self, text: str) -> bytes:
        """Return one sentence as WAV bytes. Nothing is written to disk."""
