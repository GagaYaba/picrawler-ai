import pytest

from picrawler_ai.measure import summarize, word_error_rate, write_csv


def test_summarize_gives_median_and_worst_case():
    assert summarize([1.0, 5.0, 3.0]) == {"n": 3, "median": 3.0, "worst": 5.0}
    with pytest.raises(ValueError):
        summarize([])


def test_word_error_rate():
    assert word_error_rate("Bonjour, tout le monde", "bonjour tout le monde") == 0
    assert word_error_rate("un deux trois quatre", "un trois quatre") == 0.25
    assert word_error_rate("un deux", "un deux trois") == 0.5
    assert word_error_rate("un", "") == 1
    with pytest.raises(ValueError):
        word_error_rate("...", "a")


def test_write_csv_keeps_every_column(tmp_path):
    path = tmp_path / "raw.csv"

    count = write_csv(path, [{"a": 1}, {"a": 2, "b": "é"}])

    assert count == 2
    assert path.read_text(encoding="utf-8").splitlines() == ["a,b", "1,", "2,é"]
    with pytest.raises(ValueError):
        write_csv(path, [])
