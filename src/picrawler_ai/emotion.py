"""Closed list of emotions (same values as the backend ``Emotion``)."""

from enum import StrEnum


class Emotion(StrEnum):
    """The assistant answers with one of these, never with a movement."""

    NEUTRAL = "neutral"
    HAPPY = "happy"
    SAD = "sad"
    SURPRISED = "surprised"
    CURIOUS = "curious"
    SLEEPY = "sleepy"


def parse_emotion(value: object) -> Emotion:
    """Return the emotion named by ``value``, or ``NEUTRAL`` if it is not in the list."""
    if isinstance(value, str):
        try:
            return Emotion(value.strip().lower())
        except ValueError:
            return Emotion.NEUTRAL
    return Emotion.NEUTRAL
