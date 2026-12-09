import asyncio

import pytest

from picrawler_ai.errors import Reason
from picrawler_ai.fakes import FAKE_WAV, FakeSpeechToText, FakeSynthesizer, FakeThinker
from picrawler_ai.pipeline import PipelineRequest
from picrawler_ai.protocol import ChunkEvent, EndEvent, ErrorEvent
from picrawler_ai.quiet_hours import QuietHours
from tests.conftest import at, make_pipeline


async def _events(pipeline, **kwargs):
    request = PipelineRequest(**{"deadline_s": 1.0, "text": "Salut", **kwargs})
    return [event async for event in pipeline.start(request).events()]


async def test_answers_sentence_by_sentence_with_the_emotion_and_closes_with_end(make):
    events = await _events(make())

    chunks = events[:-1]
    assert [(c.index, c.text, c.emotion, c.final) for c in chunks] == [
        (0, "Bonjour !", "happy", False),
        (1, "Je suis là.", "happy", True),
    ]
    assert all(c.audio_wav == FAKE_WAV for c in chunks)
    assert events[-1] == EndEvent(chunks=2)


async def test_only_the_last_chunk_is_final_whatever_the_piece_size(make):
    for size in (1, 3, 50):
        events = await _events(make("[sad]\nUn. Deux. Trois.", piece_size=size))
        chunks = [e for e in events if isinstance(e, ChunkEvent)]
        assert [c.final for c in chunks] == [False, False, True], size


async def test_the_first_chunk_is_sent_before_the_model_has_finished(daytime):
    thinker = FakeThinker("[happy]\nUn. Deux. Trois.", piece_size=2)
    pipeline = make_pipeline(thinker, daytime)
    events = pipeline.start(PipelineRequest(deadline_s=1.0, text="Salut")).events()

    first = await anext(events)
    await events.aclose()

    assert isinstance(first, ChunkEvent) and first.text == "Un."


async def test_audio_input_goes_through_speech_to_text(daytime):
    thinker = FakeThinker()
    pipeline = make_pipeline(thinker, daytime, stt=FakeSpeechToText("ça va ?"))

    events = await _events(pipeline, text=None, pcm=b"\x00\x01", sample_rate_hz=16000)

    assert isinstance(events[-1], EndEvent)
    assert thinker.prompts[0][1] == "ça va ?"


async def test_nothing_understood_is_an_error(daytime):
    pipeline = make_pipeline(FakeThinker(), daytime, stt=FakeSpeechToText("  "))

    events = await _events(pipeline, text=None, pcm=b"\x00", sample_rate_hz=16000)

    assert events == [ErrorEvent(Reason.INVALID_REPLY, "nothing was understood", False, 0)]


async def test_the_prompt_lists_the_closed_emotions_and_forbids_movement(daytime):
    thinker = FakeThinker()
    await _events(make_pipeline(thinker, daytime))

    system = thinker.prompts[0][0]
    for emotion in ("neutral", "happy", "sad", "surprised", "curious", "sleepy"):
        assert emotion in system
    assert "déplacement" in system


async def test_a_movement_word_in_the_tag_is_never_passed_on(make):
    events = await _events(make("[walk forward]\nJe reste là."))

    chunks = [e for e in events if isinstance(e, ChunkEvent)]
    assert [c.emotion for c in chunks] == ["neutral"]
    assert "walk" not in chunks[0].text


async def test_quiet_hours_refuse_before_any_work(daytime):
    thinker = FakeThinker()
    tts = FakeSynthesizer()
    pipeline = make_pipeline(thinker, QuietHours(lambda: at(23)), tts=tts)

    events = await _events(pipeline)

    assert events == [ErrorEvent(Reason.QUIET_HOURS, "quiet hours", False, 0)]
    assert thinker.prompts == [] and tts.sentences == []


async def test_an_empty_answer_is_an_error(make):
    events = await _events(make("[happy]\n"))

    assert isinstance(events[-1], ErrorEvent)
    assert events[-1].reason == Reason.INVALID_REPLY
    assert events[-1].truncated is False


async def test_a_failure_in_the_middle_is_reported_as_a_cut_answer(make):
    events = await _events(make("[happy]\nUn. Deux. Trois.", piece_size=4, fail_after=4))

    assert isinstance(events[0], ChunkEvent)
    last = events[-1]
    assert isinstance(last, ErrorEvent)
    assert last.truncated is True
    assert last.chunks_sent >= 1
    assert not any(isinstance(e, EndEvent) for e in events)
    assert "scripted" not in last.message  # no internal detail on the wire


async def test_a_stall_in_the_middle_is_a_cut_answer_with_a_timeout(make):
    pipeline = make("[happy]\nUn. Deux.", piece_size=2, delay_s=0.0)
    thinker = pipeline.thinker

    async def stall(system, user):
        yield "[happy]\nUn. Deux"
        await asyncio.sleep(1)
        yield "."

    thinker.stream = stall
    events = await _events(pipeline, deadline_s=0.05)

    assert isinstance(events[0], ChunkEvent)
    assert events[-1] == ErrorEvent(Reason.TIMEOUT, "no event within the deadline", True, 1)


async def test_a_stall_before_the_first_chunk_is_a_timeout_with_nothing_sent(make):
    events = await _events(make(delay_s=0.5), deadline_s=0.05)

    assert events == [ErrorEvent(Reason.TIMEOUT, "no event within the deadline", False, 0)]


async def test_cancel_ends_the_answer_with_a_cancelled_error(make):
    run = make("[happy]\nUn. Deux. Trois.", piece_size=2).start(
        PipelineRequest(deadline_s=1.0, text="Salut")
    )
    events = []
    async for event in run.events():
        events.append(event)
        run.cancel()

    assert isinstance(events[-1], ErrorEvent)
    assert events[-1].reason == Reason.CANCELLED
    assert events[-1].truncated is True


async def test_runs_do_not_share_state(make):
    pipeline = make()
    first, second = await asyncio.gather(_events(pipeline), _events(pipeline))

    assert first == second


def test_request_validation():
    with pytest.raises(ValueError):
        PipelineRequest(deadline_s=0, text="a")
    with pytest.raises(ValueError):
        PipelineRequest(deadline_s=1)
    with pytest.raises(ValueError):
        PipelineRequest(deadline_s=1, text="a", pcm=b"x", sample_rate_hz=1)
    with pytest.raises(ValueError):
        PipelineRequest(deadline_s=1, pcm=b"x")
