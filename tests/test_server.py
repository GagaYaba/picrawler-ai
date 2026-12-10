import asyncio
import base64
import json

import httpx
import pytest

from picrawler_ai.config import ConfigError, Mode, Settings, read_settings
from picrawler_ai.fakes import FakeSpeechToText, FakeSynthesizer, FakeThinker
from picrawler_ai.pipeline import Pipeline
from picrawler_ai.protocol import ChunkEvent, EndEvent, ErrorEvent, decode, encode
from picrawler_ai.quiet_hours import QuietHours
from picrawler_ai.server import build_app, create_app
from tests.conftest import at


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://svc")


def _app(mode=Mode.FAKE, thinker=None, hour=14):
    quiet = QuietHours(lambda: at(hour))
    pipeline = Pipeline(FakeSpeechToText(), thinker or FakeThinker(), FakeSynthesizer(), quiet)
    return create_app(mode, pipeline, quiet)


def _lines(response):
    return [decode(line) for line in response.text.splitlines()]


async def test_respond_streams_chunks_then_end():
    async with _client(_app()) as client:
        response = await client.post("/v1/respond", json={"text": "Salut", "deadline_s": 1})

    events = _lines(response)
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert [type(e) for e in events] == [ChunkEvent, ChunkEvent, EndEvent]
    assert events[0].emotion == "happy"


async def test_respond_accepts_audio():
    pcm = base64.b64encode(b"\x00\x01\x02\x03").decode()
    async with _client(_app()) as client:
        response = await client.post(
            "/v1/respond",
            json={"audio_pcm_base64": pcm, "sample_rate_hz": 16000, "deadline_s": 1},
        )

    assert isinstance(_lines(response)[-1], EndEvent)


@pytest.mark.parametrize(
    "body",
    [
        {"deadline_s": 1},
        {"text": "a", "audio_pcm_base64": "AA==", "sample_rate_hz": 1, "deadline_s": 1},
        {"audio_pcm_base64": "AA==", "deadline_s": 1},
        {"text": "a", "deadline_s": 0},
        {"audio_pcm_base64": "***", "sample_rate_hz": 16000, "deadline_s": 1},
        {"text": "", "deadline_s": 1},
        {"audio_pcm_base64": "", "sample_rate_hz": 16000, "deadline_s": 1},
    ],
)
async def test_invalid_requests_are_refused(body):
    async with _client(_app()) as client:
        response = await client.post("/v1/respond", json=body)

    assert response.status_code == 422


async def test_quiet_hours_give_an_error_event_and_the_status_says_so():
    async with _client(_app(hour=23)) as client:
        response = await client.post("/v1/respond", json={"text": "Salut", "deadline_s": 1})
        status = (await client.get("/v1/status")).json()

    events = _lines(response)
    assert events == [ErrorEvent("quiet_hours", "quiet hours", False, 0)]
    assert status["quiet_hours_active"] is True


async def test_off_mode_never_answers():
    async with _client(_app(Mode.OFF)) as client:
        response = await client.post("/v1/respond", json={"text": "Salut", "deadline_s": 1})
        status = (await client.get("/v1/status")).json()

    assert _lines(response)[0].reason == "disabled"
    assert status["available"] is False
    assert status["mode"] == "off"
    assert status["blocked_reason"] == "disabled"


async def test_status_in_fake_mode_says_fake_and_invents_no_spending():
    async with _client(_app()) as client:
        status = (await client.get("/v1/status")).json()

    assert status["mode"] == "fake"
    assert status["fallback_enabled"] is False
    assert status["fallback_spent_eur"] is None


async def test_a_second_request_is_refused_while_one_is_running():
    app = _app(thinker=FakeThinker(delay_s=0.2, piece_size=100))
    async with _client(app) as client:
        first = asyncio.create_task(
            client.post("/v1/respond", json={"text": "Salut", "deadline_s": 2})
        )
        await asyncio.sleep(0.05)
        second = await client.post("/v1/respond", json={"text": "Encore", "deadline_s": 2})
        first_response = await first

    assert second.status_code == 409
    assert second.headers["content-type"].startswith("application/problem+json")
    assert isinstance(_lines(first_response)[-1], EndEvent)


async def test_the_service_is_free_again_after_an_answer():
    async with _client(_app()) as client:
        for _ in range(2):
            response = await client.post("/v1/respond", json={"text": "Salut", "deadline_s": 1})
            assert response.status_code == 200


async def test_cancel_stops_the_answer_in_progress_and_is_idempotent():
    app = _app(thinker=FakeThinker("[happy]\nUn. Deux. Trois.", piece_size=2, delay_s=0.05))
    async with _client(app) as client:
        task = asyncio.create_task(
            client.post("/v1/respond", json={"text": "Salut", "deadline_s": 2})
        )
        await asyncio.sleep(0.12)
        assert (await client.post("/v1/cancel")).status_code == 204
        response = await task
        assert (await client.post("/v1/cancel")).status_code == 204

    last = _lines(response)[-1]
    assert isinstance(last, ErrorEvent) and last.reason == "cancelled"


def test_protocol_round_trip_and_unknown_types():
    for event in (
        ChunkEvent(0, "Bonjour é", "happy", b"abc", False),
        EndEvent(1),
        ErrorEvent("timeout", "m", True, 2),
    ):
        assert decode(encode(event)) == event
    with pytest.raises(ValueError):
        decode(json.dumps({"type": "other"}))


def test_the_mode_has_no_default():
    with pytest.raises(ConfigError, match="explicitly"):
        read_settings({})
    with pytest.raises(ConfigError, match="explicitly"):
        read_settings({"AI_MODE": "  "})


@pytest.mark.parametrize("value", ["local", "fallback"])
def test_real_modes_are_refused_until_an_adapter_exists(value):
    with pytest.raises(ConfigError, match="not available yet"):
        read_settings({"AI_MODE": value})


def test_unknown_values_are_refused():
    with pytest.raises(ConfigError, match="unknown"):
        read_settings({"AI_MODE": "prod"})
    with pytest.raises(ConfigError, match="AI_PORT"):
        read_settings({"AI_MODE": "off", "AI_PORT": "x"})
    with pytest.raises(ConfigError, match="AI_TIMEZONE"):
        read_settings({"AI_MODE": "off", "AI_TIMEZONE": "Nowhere/City"})


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "localhost", "::1", ""])  # noqa: S104
def test_any_host_but_the_loopback_address_is_refused(host):
    with pytest.raises(ConfigError, match="no authentication"):
        read_settings({"AI_MODE": "off", "AI_HOST": host})


def test_defaults_are_loopback_and_the_zone_is_read():
    settings = read_settings({"AI_MODE": "fake", "AI_TIMEZONE": "Europe/Paris"})

    assert settings.mode is Mode.FAKE
    assert settings.host == "127.0.0.1"
    assert settings.timezone is not None


async def test_build_app_uses_the_clock_and_warns_in_fake_mode(caplog):
    app = build_app(Settings(Mode.FAKE, "127.0.0.1", 1, None), clock=lambda: at(23))

    async with _client(app) as client:
        status = (await client.get("/v1/status")).json()

    assert status["quiet_hours_active"] is True
    assert "FAKE MODE" in caplog.text


async def test_build_app_without_a_clock_uses_local_time():
    app = build_app(Settings(Mode.OFF, "127.0.0.1", 1, None))

    async with _client(app) as client:
        assert (await client.get("/v1/status")).status_code == 200


async def test_nothing_is_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    async with _client(_app()) as client:
        await client.post("/v1/respond", json={"text": "Salut", "deadline_s": 1})

    assert list(tmp_path.iterdir()) == []
