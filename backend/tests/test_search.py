import pytest

from app.search import fuse


def ranking(*names):
    """Chunks of one lecture; the name doubles as the position."""
    return [{"lecture_id": "L", "position": name, "score": 0.5} for name in names]


def names(results):
    return [chunk["position"] for chunk in results]


def test_scores_use_ranks_and_k_60():
    results = fuse([ranking("a", "b"), ranking("b")])
    assert names(results) == ["b", "a"]
    assert results[0]["score"] == pytest.approx(1 / 62 + 1 / 61)
    assert results[1]["score"] == pytest.approx(1 / 61)


def test_found_by_both_beats_first_place_in_one():
    assert names(fuse([ranking("a", "x"), ranking("b", "x")]))[0] == "x"


def test_a_tie_goes_to_the_earlier_list():
    assert names(fuse([ranking("a"), ranking("b")])) == ["a", "b"]


def test_one_empty_list_keeps_the_other_order():
    assert names(fuse([ranking("a", "b", "c"), []])) == ["a", "b", "c"]
    assert names(fuse([[], ranking("a", "b", "c")])) == ["a", "b", "c"]


def test_nothing_found():
    assert fuse([[], []]) == []


def test_same_position_in_two_lectures_is_two_chunks():
    other = [{"lecture_id": "M", "position": "a", "score": 0.5}]
    assert len(fuse([ranking("a"), other])) == 2
