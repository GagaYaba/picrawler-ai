"""Cuts a stream of text into sentences, as soon as each one is complete."""

TERMINATORS = ".!?…"
CLOSERS = "\"»)”'"
# Lower case, without the dot: a dot after these does not end a sentence.
ABBREVIATIONS = frozenset({"m", "mme", "mlle", "mm", "dr", "pr", "st", "ste", "cf", "vs"})


class SentenceSplitter:
    """A sentence ends at ``. ! ? …`` followed by a space, or at a line break."""

    def __init__(self) -> None:
        self._buffer = ""

    @property
    def pending_text(self) -> str:
        """Text received after the last complete sentence."""
        return self._buffer

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        sentences: list[str] = []
        while (end := self._find_end()) is not None:
            sentence = self._buffer[:end].strip()
            self._buffer = self._buffer[end:]
            if sentence:
                sentences.append(sentence)
        return sentences

    def flush(self) -> str | None:
        """Return the remaining text as a last sentence, if any."""
        rest = self._buffer.strip()
        self._buffer = ""
        return rest or None

    def _find_end(self) -> int | None:
        buffer = self._buffer
        index = 0
        while index < len(buffer):
            char = buffer[index]
            if char == "\n":
                if any(c.isalnum() for c in buffer[:index]):
                    return index + 1
            elif char in TERMINATORS:
                last = index
                while last + 1 < len(buffer):
                    after = buffer[last + 1]
                    if after in TERMINATORS + CLOSERS:
                        last += 1
                    elif (
                        after in " \u00a0\u202f"
                        and last + 2 < len(buffer)
                        and (buffer[last + 2] in "»”)")
                    ):
                        last += 2  # French typography: a space before a closing quote
                    else:
                        break
                if last + 1 >= len(buffer):
                    return None  # the next character decides
                if (
                    buffer[last + 1].isspace()
                    and any(c.isalnum() for c in buffer[: index + 1])
                    and not self._is_abbreviation(index, last)
                ):
                    return last + 1
                index = last
            index += 1
        return None

    def _is_abbreviation(self, first: int, last: int) -> bool:
        if first != last or self._buffer[first] != ".":
            return False
        words = self._buffer[:first].split()
        if not words:
            return False
        word = "".join(c for c in words[-1] if c.isalpha()).lower()
        return word in ABBREVIATIONS
