import pytest

from picrawler_ai.emotion import Emotion, parse_emotion
from picrawler_ai.reply_validator import ReplyParser
from picrawler_ai.sentence_splitter import SentenceSplitter


def _split(pieces):
    splitter = SentenceSplitter()
    out = []
    for piece in pieces:
        out += splitter.feed(piece)
    rest = splitter.flush()
    return out + ([rest] if rest else [])


def test_cuts_at_terminators_followed_by_a_space():
    assert _split(["Bonjour ! Ça va ? Oui."]) == ["Bonjour !", "Ça va ?", "Oui."]


def test_waits_for_the_next_character_after_a_terminator():
    splitter = SentenceSplitter()
    assert splitter.feed("Bonjour !") == []
    assert splitter.feed(" Ça") == ["Bonjour !"]
    assert splitter.pending_text.strip() == "Ça"


def test_works_token_by_token():
    text = "Un deux. Trois quatre."
    assert _split(list(text)) == ["Un deux.", "Trois quatre."]


def test_does_not_cut_on_abbreviations_or_decimals():
    assert _split(["M. Dupont est là. Il fait 3.5 degrés."]) == [
        "M. Dupont est là.",
        "Il fait 3.5 degrés.",
    ]


def test_ellipsis_and_closing_quote_stay_with_the_sentence():
    assert _split(["Il dit « oui... » Puis il part."]) == ["Il dit « oui... »", "Puis il part."]


def test_a_line_break_ends_a_sentence_and_a_lone_terminator_does_not():
    assert _split(["Un\nDeux"]) == ["Un", "Deux"]
    assert _split(["... Bonjour."]) == ["... Bonjour."]


def test_flush_returns_the_unfinished_sentence_once():
    splitter = SentenceSplitter()
    splitter.feed("Sans fin")
    assert splitter.flush() == "Sans fin"
    assert splitter.flush() is None


def _parse(pieces):
    parser = ReplyParser()
    text = "".join(parser.feed(p) for p in pieces) + parser.flush()
    return parser, text


def test_reads_the_emotion_line():
    parser, text = _parse(["[hap", "py]\nBonjour", " !"])
    assert parser.emotion is Emotion.HAPPY
    assert parser.tag_valid is True
    assert text == "Bonjour !"


def test_tag_and_text_on_the_same_line():
    parser, text = _parse(["[sad] Oh non."])
    assert (parser.emotion, text) == (Emotion.SAD, "Oh non.")


@pytest.mark.parametrize("tag", ["[dance]", "[walk forward]", "[]", "[HAPPY ]"])
def test_unknown_tags_become_neutral_and_are_not_spoken(tag):
    parser, text = _parse([tag + "\nSalut."])
    assert text == "Salut."
    if tag == "[HAPPY ]":
        assert parser.emotion is Emotion.HAPPY and parser.tag_valid
    else:
        assert parser.emotion is Emotion.NEUTRAL and not parser.tag_valid


def test_missing_tag_means_neutral_and_the_text_is_kept():
    parser, text = _parse(["Bonjour tout le monde."])
    assert parser.emotion is Emotion.NEUTRAL
    assert text == "Bonjour tout le monde."


def test_an_unclosed_bracket_is_text():
    parser, text = _parse(["[une longue phrase sans fermeture du tout"])
    assert parser.emotion is Emotion.NEUTRAL
    assert text.startswith("[une longue")


def test_unclosed_short_bracket_at_the_end_is_flushed_as_text():
    parser, text = _parse(["[hap"])
    assert parser.emotion is Emotion.NEUTRAL
    assert text == "[hap"
    assert parser.decided


def test_whitespace_only_answer_gives_no_text():
    parser, text = _parse(["  \n "])
    assert text == ""


def test_parse_emotion_closed_list():
    assert parse_emotion("Sleepy") is Emotion.SLEEPY
    assert parse_emotion("turn left") is Emotion.NEUTRAL
    assert parse_emotion(None) is Emotion.NEUTRAL
