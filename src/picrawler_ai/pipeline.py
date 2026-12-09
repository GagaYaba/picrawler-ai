"""Chains the stages and sends the answer sentence by sentence.

One ``Run`` per request: no state is shared between requests.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass

from picrawler_ai.emotion import Emotion
from picrawler_ai.errors import InvalidReplyError, Reason, ServiceError
from picrawler_ai.ports import SpeechToText, Synthesizer, Thinker
from picrawler_ai.prompt import SYSTEM_PROMPT
from picrawler_ai.protocol import ChunkEvent, EndEvent, ErrorEvent, Event
from picrawler_ai.quiet_hours import QuietHours
from picrawler_ai.reply_validator import ReplyParser
from picrawler_ai.sentence_splitter import SentenceSplitter


@dataclass(frozen=True, slots=True)
class PipelineRequest:
    """Exactly one of ``text`` or ``pcm``. ``deadline_s`` bounds the wait for each event."""

    deadline_s: float
    text: str | None = None
    pcm: bytes | None = None
    sample_rate_hz: int | None = None

    def __post_init__(self) -> None:
        if self.deadline_s <= 0:
            raise ValueError("deadline must be positive")
        if (self.text is None) == (self.pcm is None):
            raise ValueError("give either text or audio")
        if self.pcm is not None and not self.sample_rate_hz:
            raise ValueError("audio needs a sample rate")


class Pipeline:
    def __init__(
        self,
        speech_to_text: SpeechToText,
        thinker: Thinker,
        synthesizer: Synthesizer,
        quiet_hours: QuietHours,
    ) -> None:
        self.speech_to_text = speech_to_text
        self.thinker = thinker
        self.synthesizer = synthesizer
        self.quiet_hours = quiet_hours

    def start(self, request: PipelineRequest) -> "Run":
        return Run(self, request)


class Run:
    """One answer in progress."""

    def __init__(self, pipeline: Pipeline, request: PipelineRequest) -> None:
        self._pipeline = pipeline
        self._request = request
        self._cancelled = False
        self._sent = 0

    def cancel(self) -> None:
        self._cancelled = True

    async def events(self) -> AsyncIterator[Event]:
        """Chunks, then ``end`` or ``error``. Never raises."""
        generator = self._generate()
        try:
            while True:
                try:
                    event = await asyncio.wait_for(anext(generator), self._request.deadline_s)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    yield self._error(Reason.TIMEOUT, "no event within the deadline")
                    return
                except ServiceError as error:
                    yield self._error(error.reason, str(error))
                    return
                except Exception:  # noqa: BLE001 - never leak internals to the client
                    yield self._error(Reason.UNAVAILABLE, "internal error")
                    return
                self._sent += 1
                yield event
            if self._cancelled:
                yield self._error(Reason.CANCELLED, "cancelled")
            else:
                yield EndEvent(chunks=self._sent)
        finally:
            await generator.aclose()

    def _error(self, reason: str, message: str) -> ErrorEvent:
        return ErrorEvent(reason, message, truncated=self._sent > 0, chunks_sent=self._sent)

    async def _generate(self) -> AsyncIterator[ChunkEvent]:
        pipeline = self._pipeline
        pipeline.quiet_hours.check()
        user_text = await self._user_text()
        parser = ReplyParser()
        splitter = SentenceSplitter()
        pending: str | None = None
        index = 0

        async def chunk(text: str, final: bool) -> ChunkEvent:
            nonlocal index
            audio = await pipeline.synthesizer.synthesize(text)
            event = ChunkEvent(index, text, parser.emotion or Emotion.NEUTRAL, audio, final)
            index += 1
            return event

        async with aclosing(pipeline.thinker.stream(SYSTEM_PROMPT, user_text)) as stream:
            async for piece in stream:
                if self._cancelled:
                    return
                text = parser.feed(piece)
                for sentence in splitter.feed(text):
                    if pending is not None:
                        yield await chunk(pending, final=False)
                    pending = sentence
                # A new sentence has started: the pending one is not the last.
                if pending is not None and splitter.pending_text.strip():
                    yield await chunk(pending, final=False)
                    pending = None
        if self._cancelled:
            return
        for sentence in splitter.feed(parser.flush()):
            if pending is not None:
                yield await chunk(pending, final=False)
            pending = sentence
        rest = splitter.flush()
        if rest:
            if pending is not None:
                yield await chunk(pending, final=False)
            pending = rest
        if pending is None and index == 0:
            raise InvalidReplyError("the model returned no text")
        if pending is not None:
            yield await chunk(pending, final=True)

    async def _user_text(self) -> str:
        request = self._request
        if request.text is not None:
            text = request.text.strip()
        else:
            text = (
                await self._pipeline.speech_to_text.transcribe(
                    request.pcm or b"", request.sample_rate_hz or 0
                )
            ).strip()
        if not text:
            raise InvalidReplyError("nothing was understood")
        return text
