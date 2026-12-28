from app.chunking import Span, make_chunks


def spans(*times):
    return [Span(start, end, f"s{i}") for i, (start, end) in enumerate(times)]


def test_empty_transcript():
    assert make_chunks([]) == []


def test_one_short_segment():
    assert make_chunks([Span(3, 5, "hello")]) == [Span(3, 5, "hello")]


def test_one_long_segment_is_not_split():
    assert make_chunks([Span(0, 95, "long")]) == [Span(0, 95, "long")]


def test_long_segment_between_short_ones():
    chunks = make_chunks(spans((0, 20), (20, 80), (80, 100)))
    assert chunks == [Span(0, 20, "s0"), Span(20, 80, "s1"), Span(80, 100, "s2")]


def test_fills_up_to_the_target_and_keeps_times():
    chunks = make_chunks(spans(*[(i * 10, i * 10 + 10) for i in range(6)]))
    assert chunks == [Span(0, 30, "s0 s1 s2"), Span(30, 60, "s3 s4 s5")]


def test_short_final_chunk_joins_the_previous_one():
    chunks = make_chunks(spans((0, 15), (15, 30), (30, 34)))
    assert chunks == [Span(0, 34, "s0 s1 s2")]


def test_final_chunk_that_is_long_enough_stays_separate():
    chunks = make_chunks(spans((0, 15), (15, 30), (30, 40)))
    assert chunks == [Span(0, 30, "s0 s1"), Span(30, 40, "s2")]


def test_short_final_chunk_after_a_long_pause_stays_separate():
    chunks = make_chunks(spans((0, 28), (300, 303)))
    assert chunks == [Span(0, 28, "s0"), Span(300, 303, "s1")]


def test_every_segment_lands_in_exactly_one_chunk_in_order():
    segments = spans(*[(i * 3.7, i * 3.7 + 3.5) for i in range(200)])
    chunks = make_chunks(segments)
    assert " ".join(c.text for c in chunks) == " ".join(s.text for s in segments)
    assert all(c.end - c.start <= 40 for c in chunks)
