"""Reads the first line of the model's answer: ``[emotion]`` then the text.

An emotion outside the closed list becomes ``neutral``. The text is only ever
spoken: it is never read as a command.
"""

from picrawler_ai.emotion import Emotion, parse_emotion

MAX_TAG_CHARS = 16


class ReplyParser:
    """Feed the pieces of the answer; ``feed`` returns the text without the tag."""

    def __init__(self) -> None:
        self._buffer = ""
        self._decided = False
        self.emotion: Emotion | None = None
        self.tag_valid = False

    @property
    def decided(self) -> bool:
        return self._decided

    def feed(self, piece: str) -> str:
        if self._decided:
            return piece
        self._buffer += piece
        text = self._buffer.lstrip()
        if not text:
            return ""
        if not text.startswith("["):
            return self._decide(Emotion.NEUTRAL, False, text)
        close = text.find("]")
        if close == -1 or close - 1 > MAX_TAG_CHARS:
            if len(text) > MAX_TAG_CHARS + 2:
                return self._decide(Emotion.NEUTRAL, False, text)
            return ""
        tag = text[1:close].strip().lower()
        valid = tag in {emotion.value for emotion in Emotion}
        return self._decide(parse_emotion(tag), valid, text[close + 1 :].lstrip())

    def flush(self) -> str:
        """End of the answer: whatever was held back is text."""
        if self._decided:
            return ""
        return self._decide(Emotion.NEUTRAL, False, self._buffer.lstrip())

    def _decide(self, emotion: Emotion, valid: bool, text: str) -> str:
        self._decided = True
        self.emotion = emotion
        self.tag_valid = valid
        self._buffer = ""
        return text
