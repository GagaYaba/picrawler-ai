"""Helpers of the measurement script (``tools/bench/bench.py``): kept here to be tested."""

import csv
import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path


def summarize(values: Sequence[float]) -> dict[str, float]:
    """Median and worst case (maximum) of repeated measurements, with the count."""
    if not values:
        raise ValueError("no values to summarize")
    return {"n": len(values), "median": statistics.median(values), "worst": max(values)}


def _words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.lower())


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Word error rate: edit distance between words over the number of reference words."""
    ref, hyp = _words(reference), _words(hypothesis)
    if not ref:
        raise ValueError("the reference has no word")
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        current = [i]
        for j, hyp_word in enumerate(hyp, start=1):
            cost = 0 if ref_word == hyp_word else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1] / len(ref)


def write_csv(path: Path, rows: Iterable[Mapping[str, object]]) -> int:
    """Write raw results. Returns the number of rows."""
    rows = list(rows)
    if not rows:
        raise ValueError("no rows to write")
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)
