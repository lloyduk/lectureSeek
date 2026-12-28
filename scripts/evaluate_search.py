"""How often does search find the right moment? Compares our search with keyword search.

Run from the repo root:   docker compose run --rm --build evaluate

Reads evaluation/questions.toml. A result counts as right if it comes from the expected
lecture and overlaps the expected time range.
"""

import json
import statistics
import sys
import time
import tomllib
import urllib.parse
import urllib.request

from app import db

QUESTIONS_FILE = "evaluation/questions.toml"
SEARCH_URL = "http://api:8000/search"
TOP = 5
REPEATS = 20  # each question is timed this many times

# Postgres full-text search with its normal English settings. The words are joined with OR:
# the default, AND, needs one chunk to contain every word of the question, which almost
# never happens, so it would be too easy to beat.
KEYWORD_SQL = """
    WITH query AS (
        SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery AS words
    )
    SELECT l.filename, c.start_seconds, c.end_seconds, c.text
    FROM chunks c JOIN lectures l ON l.id = c.lecture_id, query
    WHERE to_tsvector('english', c.text) @@ query.words
    ORDER BY ts_rank(to_tsvector('english', c.text), query.words) DESC, l.filename, c.position
    LIMIT %s
"""


def our_search(question: str) -> list[dict]:
    parameters = urllib.parse.urlencode({"q": question, "limit": TOP})
    with urllib.request.urlopen(f"{SEARCH_URL}?{parameters}", timeout=30) as response:
        return json.load(response)["results"]


def keyword_search(question: str) -> list[dict]:
    with db.connection() as conn:
        return conn.execute(KEYWORD_SQL, (question, TOP)).fetchall()


def seconds(text: str) -> int:
    """'12:30' or '1:02:30' -> seconds"""
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def clock(value: float) -> str:
    return f"{int(value) // 60}:{int(value) % 60:02d}"


def load_questions() -> list[dict]:
    with open(QUESTIONS_FILE, "rb") as file:
        questions = tomllib.load(file).get("question", [])
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT filename, count(*) AS copies FROM lectures WHERE stage = 'done' GROUP BY filename"
        ).fetchall()
    copies = {row["filename"]: row["copies"] for row in rows}

    problems = [] if questions else ["there are no questions"]
    for number, item in enumerate(questions, 1):
        try:
            item["from"], item["to"] = seconds(item["start"]), seconds(item["end"])
            if not item["question"].strip():
                problems.append(f"question {number}: the question is empty")
            if item["to"] < item["from"]:
                problems.append(f"question {number}: end is before start")
            found = copies.get(item["lecture"], 0)
            if found != 1:
                problems.append(f"question {number}: {found} finished lectures are called "
                                f"{item['lecture']!r}, expected exactly 1")
        except (KeyError, ValueError, AttributeError) as exc:
            problems.append(f"question {number}: {type(exc).__name__}: {exc}")
    if problems:
        sys.exit(f"Problems in {QUESTIONS_FILE}:\n  " + "\n  ".join(problems))
    return questions


def rank_of_right_moment(results: list[dict], item: dict) -> int | None:
    for rank, result in enumerate(results, 1):
        if (result["filename"] == item["lecture"]
                and result["start_seconds"] <= item["to"] and result["end_seconds"] >= item["from"]):
            return rank
    return None


def main() -> None:
    questions = load_questions()
    searches = {"our search": our_search, "keyword search": keyword_search}
    ranks = {name: [] for name in searches}
    times = {name: [] for name in searches}

    for number, item in enumerate(questions, 1):
        print(f"{number}. {item['question']}")
        print(f"   expected: {item['lecture']} {clock(item['from'])}-{clock(item['to'])}")
        for name, search in searches.items():
            search(item["question"])  # not timed: the first call opens connections
            for _ in range(REPEATS):
                started = time.perf_counter()
                results = search(item["question"])
                times[name].append((time.perf_counter() - started) * 1000)
            rank = rank_of_right_moment(results, item)
            ranks[name].append(rank)
            first = (f"{results[0]['filename']} {clock(results[0]['start_seconds'])}"
                     if results else "no results")
            print(f"   {name:<15} right moment at rank: {rank or f'not in top {TOP}':<12} (first: {first})")

    total = len(questions)
    print(f"\n{'':<16}{'top 1':>14}{f'top {TOP}':>14}{'median':>12}{'95th pct':>12}")
    for name in searches:
        top1 = sum(rank == 1 for rank in ranks[name])
        top5 = sum(rank is not None for rank in ranks[name])
        p95 = statistics.quantiles(times[name], n=20, method="inclusive")[-1]
        print(f"{name:<16}{f'{top1}/{total} ({top1 / total:.0%})':>14}"
              f"{f'{top5}/{total} ({top5 / total:.0%})':>14}"
              f"{statistics.median(times[name]):>9.1f} ms{p95:>9.1f} ms")
    print(f"\nLatency: {len(times['our search'])} timed searches each, one at a time. Ours is the "
          "whole HTTP request,\nincluding embedding the question; keyword is the database query only.")
    if total < 20:
        print(f"Only {total} question(s): too few to say which search is better.")


if __name__ == "__main__":
    main()
