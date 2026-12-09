"""Local HTTP service: it exposes the pipeline as an NDJSON stream.

- ``POST /v1/respond``: one request at a time. A second one gets 409 and the first is
  left alone.
- ``POST /v1/cancel``: interrupts the answer in progress.
- ``GET /v1/status``: state of the service, as measured.

The stream always ends with ``end`` or ``error`` (see ``protocol``). The service never
logs or keeps the audio or the text of a request.
"""

import base64
import binascii
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from picrawler_ai.config import Mode, Settings, read_settings
from picrawler_ai.errors import Reason
from picrawler_ai.fakes import FakeSpeechToText, FakeSynthesizer, FakeThinker
from picrawler_ai.pipeline import Pipeline, PipelineRequest, Run
from picrawler_ai.protocol import ErrorEvent, encode
from picrawler_ai.quiet_hours import QuietHours

logger = logging.getLogger("picrawler_ai")

NDJSON = "application/x-ndjson"


class RespondBody(BaseModel):
    text: str | None = None
    audio_pcm_base64: str | None = None
    sample_rate_hz: int | None = Field(default=None, gt=0)
    deadline_s: float = Field(gt=0)

    @model_validator(mode="after")
    def _one_input(self) -> "RespondBody":
        if (self.text is None) == (self.audio_pcm_base64 is None):
            raise ValueError("give either text or audio_pcm_base64")
        if self.text is not None and not self.text.strip():
            raise ValueError("text is empty")
        if self.audio_pcm_base64 is not None and self.sample_rate_hz is None:
            raise ValueError("audio needs sample_rate_hz")
        return self


@dataclass
class _State:
    run: Run | None = None


def _problem(status: int, title: str) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status},
        status_code=status,
        media_type="application/problem+json",
    )


def create_app(mode: Mode, pipeline: Pipeline, quiet_hours: QuietHours) -> FastAPI:
    app = FastAPI(title="PiWee assistant service")
    state = _State()

    @app.get("/v1/status")
    async def status() -> dict:
        off = mode is Mode.OFF
        return {
            "available": not off,
            "mode": mode.value,
            "quiet_hours_active": quiet_hours.is_quiet(),
            "fallback_enabled": False,
            "fallback_spent_eur": None,
            "blocked_reason": Reason.DISABLED.value if off else None,
        }

    @app.post("/v1/respond", response_model=None)
    async def respond(body: RespondBody) -> Response:
        if state.run is not None:
            return _problem(409, "An answer is already in progress")
        if mode is Mode.OFF:
            error = ErrorEvent(Reason.DISABLED, "the assistant is disabled", False, 0)
            return StreamingResponse(iter([encode(error)]), media_type=NDJSON)
        try:
            audio = body.audio_pcm_base64
            pcm = base64.b64decode(audio, validate=True) if audio is not None else None
            if audio is not None and not pcm:
                raise ValueError("audio is empty")
            request = PipelineRequest(
                deadline_s=body.deadline_s,
                text=body.text,
                pcm=pcm,
                sample_rate_hz=body.sample_rate_hz,
            )
        except (binascii.Error, ValueError):
            return _problem(422, "Invalid request")
        run = pipeline.start(request)
        state.run = run

        async def stream() -> AsyncIterator[bytes]:
            try:
                async for event in run.events():
                    yield encode(event)
            finally:
                if state.run is run:
                    state.run = None

        return StreamingResponse(stream(), media_type=NDJSON)

    @app.post("/v1/cancel", status_code=204)
    async def cancel() -> Response:
        if state.run is not None:
            state.run.cancel()
        return Response(status_code=204)

    return app


def build_app(settings: Settings, clock: Callable[[], datetime] | None = None) -> FastAPI:
    """Build the app for the mode chosen at start-up."""
    zone = settings.timezone
    now = clock or (lambda: datetime.now(zone))
    quiet_hours = QuietHours(now)
    if settings.mode is Mode.FAKE:
        logger.warning("FAKE MODE: answers are scripted. Never use it in operation.")
    pipeline = Pipeline(FakeSpeechToText(), FakeThinker(), FakeSynthesizer(), quiet_hours)
    return create_app(settings.mode, pipeline, quiet_hours)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = read_settings()
    uvicorn.run(build_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
