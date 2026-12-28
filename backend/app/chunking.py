"""Group transcript segments into chunks big enough to search."""

from typing import NamedTuple

TARGET_SECONDS = 30
MIN_LAST_SECONDS = 10  # a shorter final chunk is joined to the one before it


class Span(NamedTuple):
    """A piece of transcript: one segment, or one chunk made of several."""
    start: float
    end: float
    text: str


def make_chunks(segments: list[Span]) -> list[Span]:
    """Fill each chunk with whole segments for as long as it stays within TARGET_SECONDS.

    A segment is never split, so one that is longer than the target is a chunk by itself.
    """
    groups: list[list[Span]] = []
    for segment in segments:
        if groups and segment.end - groups[-1][0].start <= TARGET_SECONDS:
            groups[-1].append(segment)
        else:
            groups.append([segment])

    # A few leftover words make a poor search result. Join them to the previous chunk,
    # unless a long pause in between would stretch that chunk too far.
    if len(groups) > 1:
        previous, last = groups[-2], groups[-1]
        if (last[-1].end - last[0].start < MIN_LAST_SECONDS
                and last[-1].end - previous[0].start <= TARGET_SECONDS + MIN_LAST_SECONDS):
            groups[-2:] = [previous + last]

    return [Span(group[0].start, group[-1].end, " ".join(s.text for s in group))
            for group in groups]
