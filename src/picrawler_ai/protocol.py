"""Wire format of the service: one JSON object per line (NDJSON).

An answer is a stream of ``chunk`` events followed by exactly one closing event:
- ``end``: the answer is complete, ``chunks`` tells how many chunks were sent;
- ``error``: the answer failed or was cut, ``truncated`` tells whether chunks were
  already sent.

A stream that stops without a closing event is cut too. A client must treat both
cases as an incomplete answer, never as a finished one.
"""

import base64
import json
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChunkEvent:
    index: int
    text: str
    emotion: str
    audio_wav: bytes
    final: bool


@dataclass(frozen=True, slots=True)
class EndEvent:
    chunks: int


@dataclass(frozen=True, slots=True)
class ErrorEvent:
    reason: str
    message: str
    truncated: bool
    chunks_sent: int


Event = ChunkEvent | EndEvent | ErrorEvent


def encode(event: Event) -> bytes:
    """One line of NDJSON, newline included."""
    match event:
        case ChunkEvent():
            payload = {
                "type": "chunk",
                "index": event.index,
                "text": event.text,
                "emotion": event.emotion,
                "audio_wav_base64": base64.b64encode(event.audio_wav).decode("ascii"),
                "final": event.final,
            }
        case EndEvent():
            payload = {"type": "end", "chunks": event.chunks}
        case ErrorEvent():
            payload = {
                "type": "error",
                "reason": event.reason,
                "message": event.message,
                "truncated": event.truncated,
                "chunks_sent": event.chunks_sent,
            }
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


def decode(line: bytes | str) -> Event:
    """Parse one line. Raises ``ValueError`` on anything unknown."""
    data = json.loads(line)
    kind = data.get("type")
    if kind == "chunk":
        return ChunkEvent(
            index=data["index"],
            text=data["text"],
            emotion=data["emotion"],
            audio_wav=base64.b64decode(data["audio_wav_base64"]),
            final=data["final"],
        )
    if kind == "end":
        return EndEvent(chunks=data["chunks"])
    if kind == "error":
        return ErrorEvent(
            reason=data["reason"],
            message=data["message"],
            truncated=data["truncated"],
            chunks_sent=data["chunks_sent"],
        )
    raise ValueError(f"unknown event type: {kind!r}")
