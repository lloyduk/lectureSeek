"""HTTP range requests: "send me bytes 1000-1999". Players need them to jump inside a file."""

import re


class RangeNotSatisfiable(Exception):
    """The range starts beyond the end of the file."""


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Return (first, last) byte, both included, or None to send the whole file.

    As the HTTP standard says, a header we do not understand is ignored. That includes
    several ranges in one request, which media players do not use.
    """
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", (header or "").strip())
    if not match or match.groups() == ("", ""):
        return None
    first, last = match.groups()
    if first == "":  # "-500" means the last 500 bytes
        if int(last) == 0 or size == 0:
            raise RangeNotSatisfiable
        return max(0, size - int(last)), size - 1
    if last and int(last) < int(first):
        return None
    if int(first) >= size:
        raise RangeNotSatisfiable
    return int(first), min(int(last), size - 1) if last else size - 1
