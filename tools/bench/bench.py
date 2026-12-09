"""Measurements on the PC before choosing the models. Run by the project owner, never in CI.

Nothing here is a result: it produces raw CSV files that go with the dated measurement
sheet in ``picrawler-control/docs/mesures/``. Models are not versioned.

Setup (on the PC, to check on the machine [À VÉRIFIER]):
    pip install -e ".[bench]"
    pip install faster-whisper llama-cpp-python piper-tts   # only what you measure

Protocol:
    1. Close the browser and other applications. PC on mains power, same power mode.
    2. ``python tools/bench/bench.py system --out system.csv`` and keep the file.
    3. For each candidate model, run the matching command below with the SAME fixed set.
       The first run (cold) is recorded apart from the next ones (warm).
    4. Keep every CSV unchanged. The sheet quotes the median and the worst case.

Commands (each writes raw rows to ``--out``; memory is sampled every second):
    stt  --model SIZE --phrases phrases.csv     phrases.csv: columns file,reference
    llm  --model PATH.gguf --prompts prompts.txt [--n-gpu-layers N] [--grammar]
    tts  --voice PATH.onnx --sentences sentences.txt
    e2e  --whisper SIZE --model PATH.gguf --voice PATH.onnx --phrases phrases.csv

The audio files are 16-bit mono WAV recorded by the project owner. The recordings and
the transcripts of the fixed set are not versioned either.
"""

import argparse
import asyncio
import csv
import io
import platform
import subprocess  # noqa: S404 - only to call nvidia-smi
import threading
import time
import wave
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from picrawler_ai.emotion import Emotion
from picrawler_ai.measure import summarize, word_error_rate, write_csv
from picrawler_ai.pipeline import Pipeline, PipelineRequest
from picrawler_ai.ports import SpeechToText, Synthesizer, Thinker
from picrawler_ai.prompt import SYSTEM_PROMPT
from picrawler_ai.protocol import ChunkEvent
from picrawler_ai.quiet_hours import QuietHours
from picrawler_ai.reply_validator import ReplyParser
from picrawler_ai.sentence_splitter import SentenceSplitter

WARM_RUNS = 5


# --- memory and temperature sampling -------------------------------------------------


def _gpu_sample() -> tuple[float | None, float | None]:
    try:
        out = subprocess.run(  # noqa: S603 - fixed arguments
            [  # noqa: S607
                "nvidia-smi",
                "--query-gpu=memory.used,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.splitlines()[0]
        used, temperature = (float(value) for value in out.split(","))
        return used, temperature
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None, None


class Sampler:
    """Samples the process memory, the GPU memory and the GPU temperature every second."""

    def __init__(self) -> None:
        import psutil

        self._process = psutil.Process()
        self.rows: list[dict[str, object]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._start = time.perf_counter()

    def _loop(self) -> None:
        while not self._stop.is_set():
            gpu_mb, gpu_c = _gpu_sample()
            self.rows.append(
                {
                    "t_s": round(time.perf_counter() - self._start, 2),
                    "process_rss_mb": round(self._process.memory_info().rss / 2**20, 1),
                    "gpu_memory_used_mb": gpu_mb,
                    "gpu_temperature_c": gpu_c,
                }
            )
            self._stop.wait(1.0)

    def __enter__(self) -> "Sampler":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def peaks(self) -> dict[str, float | None]:
        def peak(key: str) -> float | None:
            values = [r[key] for r in self.rows if isinstance(r[key], int | float)]
            return max(values) if values else None  # type: ignore[type-var]

        return {
            "peak_process_rss_mb": peak("process_rss_mb"),
            "peak_gpu_memory_used_mb": peak("gpu_memory_used_mb"),
            "peak_gpu_temperature_c": peak("gpu_temperature_c"),
        }


@contextmanager
def sampled(out: Path) -> Iterator[Sampler]:
    with Sampler() as sampler:
        yield sampler
    if sampler.rows:
        write_csv(out.with_name(out.stem + "_memory.csv"), sampler.rows)


# --- fixed sets ----------------------------------------------------------------------


def read_wav(path: Path) -> tuple[bytes, int, float]:
    with wave.open(str(path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise SystemExit(f"{path}: mono 16-bit WAV expected")
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
        return frames, rate, handle.getnframes() / rate


def read_phrases(path: Path) -> list[tuple[Path, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [(path.parent / row["file"], row["reference"]) for row in csv.DictReader(handle)]


def read_lines(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def phase(run: int) -> str:
    return "cold" if run == 0 else "warm"


# --- model loaders: candidates for the real adapters, to check on the PC ---------------


class WhisperStage(SpeechToText):
    def __init__(self, size: str) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(size, device="auto", compute_type="auto")

    async def transcribe(self, pcm: bytes, sample_rate_hz: int) -> str:
        import numpy as np

        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _ = self._model.transcribe(audio, language="fr")
        return " ".join(segment.text.strip() for segment in segments)


class LlamaStage(Thinker):
    def __init__(self, path: str, n_gpu_layers: int, grammar: bool) -> None:
        from llama_cpp import Llama, LlamaGrammar

        self._llm = Llama(model_path=path, n_gpu_layers=n_gpu_layers, verbose=False)
        names = " | ".join(f'"{emotion.value}"' for emotion in Emotion)
        self._grammar = (
            LlamaGrammar.from_string(f'root ::= "[" ({names}) "]" "\\n" [^\\x00]*')
            if grammar
            else None
        )

    async def stream(self, system: str, user: str):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for part in self._llm.create_chat_completion(
            messages=messages, stream=True, grammar=self._grammar
        ):
            piece = part["choices"][0]["delta"].get("content")
            if piece:
                yield piece
                await asyncio.sleep(0)


class PiperStage(Synthesizer):
    def __init__(self, voice_path: str) -> None:
        from piper import PiperVoice

        self._voice = PiperVoice.load(voice_path)

    async def synthesize(self, text: str) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            if hasattr(self._voice, "synthesize_wav"):
                self._voice.synthesize_wav(text, handle)
            else:
                self._voice.synthesize(text, handle)
        return buffer.getvalue()


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


# --- commands ------------------------------------------------------------------------


def cmd_system(args: argparse.Namespace) -> None:
    import os

    import psutil

    gpu_mb, _ = _gpu_sample()
    row = {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "ram_total_mb": round(psutil.virtual_memory().total / 2**20),
        "python": platform.python_version(),
        "gpu_memory_used_idle_mb": gpu_mb,
        "note": "Add by hand: GPU model, driver, power mode, mains power.",
    }
    write_csv(args.out, [row])


def cmd_stt(args: argparse.Namespace) -> None:
    stage = WhisperStage(args.model)
    rows: list[dict[str, object]] = []
    with sampled(args.out) as sampler:
        for file, reference in read_phrases(args.phrases):
            pcm, rate, seconds = read_wav(file)
            for run in range(WARM_RUNS + 1):
                start = time.perf_counter()
                text = asyncio.run(stage.transcribe(pcm, rate))
                rows.append(
                    {
                        "model": args.model,
                        "file": file.name,
                        "run": run,
                        "phase": phase(run),
                        "seconds": round(time.perf_counter() - start, 3),
                        "audio_seconds": round(seconds, 2),
                        "word_error_rate": round(word_error_rate(reference, text), 3),
                    }
                )
    write_csv(args.out, rows)
    _print_summary(rows, "seconds")
    print(sampler.peaks())


def cmd_llm(args: argparse.Namespace) -> None:
    stage = LlamaStage(args.model, args.n_gpu_layers, args.grammar)
    rows: list[dict[str, object]] = []
    with sampled(args.out) as sampler:
        for prompt in read_lines(args.prompts):
            for run in range(WARM_RUNS + 1):
                rows.append(_time_llm(stage, args, prompt, run))
    write_csv(args.out, rows)
    _print_summary(rows, "first_sentence_s")
    valid = [r["tag_valid"] for r in rows]
    print(f"valid emotion line: {sum(bool(v) for v in valid)}/{len(valid)}")
    print(sampler.peaks())


def _time_llm(stage: Thinker, args: argparse.Namespace, prompt: str, run: int) -> dict[str, object]:
    async def go() -> dict[str, object]:
        parser, splitter = ReplyParser(), SentenceSplitter()
        start = time.perf_counter()
        first_piece = first_sentence = None
        pieces = 0
        async for piece in stage.stream(SYSTEM_PROMPT, prompt):
            now = time.perf_counter() - start
            first_piece = first_piece if first_piece is not None else now
            pieces += 1
            if splitter.feed(parser.feed(piece)) and first_sentence is None:
                first_sentence = now
        total = time.perf_counter() - start
        if first_sentence is None and (splitter.feed(parser.flush()) or splitter.flush()):
            first_sentence = total
        return {
            "model": args.model,
            "grammar": args.grammar,
            "n_gpu_layers": args.n_gpu_layers,
            "prompt": prompt,
            "run": run,
            "phase": phase(run),
            "first_piece_s": _round(first_piece),
            "first_sentence_s": _round(first_sentence),
            "total_s": round(total, 3),
            "pieces": pieces,
            "pieces_per_s": round(pieces / total, 2) if total else None,
            "tag_valid": parser.tag_valid,
            "emotion": parser.emotion,
        }

    return asyncio.run(go())


def cmd_tts(args: argparse.Namespace) -> None:
    stage = PiperStage(args.voice)
    rows: list[dict[str, object]] = []
    with sampled(args.out) as sampler:
        for sentence in read_lines(args.sentences):
            for run in range(WARM_RUNS + 1):
                start = time.perf_counter()
                audio = asyncio.run(stage.synthesize(sentence))
                elapsed = time.perf_counter() - start
                seconds = wav_seconds(audio)
                rows.append(
                    {
                        "voice": args.voice,
                        "sentence": sentence,
                        "run": run,
                        "phase": phase(run),
                        "seconds": round(elapsed, 3),
                        "audio_seconds": round(seconds, 2),
                        "real_time_factor": round(elapsed / seconds, 3) if seconds else None,
                    }
                )
    write_csv(args.out, rows)
    _print_summary(rows, "seconds")
    print(sampler.peaks())


def cmd_e2e(args: argparse.Namespace) -> None:
    """End of the spoken phrase to the first sentence's audio ready (quiet hours off)."""
    from datetime import datetime

    pipeline = Pipeline(
        WhisperStage(args.whisper),
        LlamaStage(args.model, args.n_gpu_layers, args.grammar),
        PiperStage(args.voice),
        QuietHours(lambda: datetime(2026, 1, 1, 12, 0)),
    )
    rows: list[dict[str, object]] = []
    with sampled(args.out) as sampler:
        for file, _ in read_phrases(args.phrases):
            pcm, rate, _seconds = read_wav(file)
            for run in range(WARM_RUNS + 1):
                rows.append(_time_e2e(pipeline, file, pcm, rate, run))
    write_csv(args.out, rows)
    _print_summary(rows, "first_audio_s")
    print(sampler.peaks())


def _time_e2e(pipeline: Pipeline, file: Path, pcm: bytes, rate: int, run: int) -> dict[str, object]:
    async def go() -> dict[str, object]:
        request = PipelineRequest(deadline_s=120.0, pcm=pcm, sample_rate_hz=rate)
        start = time.perf_counter()
        first = last = None
        count = 0
        async for event in pipeline.start(request).events():
            if isinstance(event, ChunkEvent):
                count += 1
                first = first if first is not None else time.perf_counter() - start
            last = event
        return {
            "file": file.name,
            "run": run,
            "phase": phase(run),
            "first_audio_s": _round(first),
            "total_s": round(time.perf_counter() - start, 3),
            "chunks": count,
            "closing_event": type(last).__name__,
        }

    return asyncio.run(go())


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


def _print_summary(rows: list[dict[str, object]], key: str) -> None:
    for name in ("cold", "warm"):
        values = [float(r[key]) for r in rows if r["phase"] == name and r[key] is not None]
        if values:
            print(name, key, summarize(values))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, func: Callable[[argparse.Namespace], None]) -> argparse.ArgumentParser:
        p = sub.add_parser(name)
        p.add_argument("--out", type=Path, required=True)
        p.set_defaults(func=func)
        return p

    command("system", cmd_system)
    stt = command("stt", cmd_stt)
    stt.add_argument("--model", required=True)
    stt.add_argument("--phrases", type=Path, required=True)
    for name, func in (("llm", cmd_llm), ("e2e", cmd_e2e)):
        p = command(name, func)
        p.add_argument("--model", required=True)
        p.add_argument("--n-gpu-layers", type=int, default=0)
        p.add_argument("--grammar", action="store_true")
        if name == "llm":
            p.add_argument("--prompts", type=Path, required=True)
        else:
            p.add_argument("--whisper", required=True)
            p.add_argument("--voice", required=True)
            p.add_argument("--phrases", type=Path, required=True)
    tts = command("tts", cmd_tts)
    tts.add_argument("--voice", required=True)
    tts.add_argument("--sentences", type=Path, required=True)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
