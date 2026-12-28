"""How often does search find the right moment? Compares semantic, keyword and hybrid search.

Run from the repo root:   docker compose run --rm --build evaluate

A result counts as right if it comes from the expected lecture and overlaps the expected time
range. The question sets are reported separately and never added together.
"""

import statistics
import sys
import time
import tomllib

from app import db, search

# Hybrid search was added because of how the owner's questions turned out, so those cannot
# judge it fairly. The AI-written ones were committed before any search was run on them.
QUESTION_SETS = {
    "evaluation/questions.toml": "Written by the project owner (these led to hybrid search)",
    "evaluation/questions_ai.toml": "AI-WRITTEN, from the transcripts only",
}
SEARCHES = {"semantic": search.semantic, "keyword": search.keyword, "hybrid": search.hybrid}
TOP = 5
REPEATS = 20  # each question is timed this many times


def seconds(text: str) -> int:
    """'12:30' or '1:02:30' -> seconds"""
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def clock(value: float) -> str:
    return f"{int(value) // 60}:{int(value) % 60:02d}"


def load_questions(path: str) -> list[dict]:
    with open(path, "rb") as file:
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
        sys.exit(f"Problems in {path}:\n  " + "\n  ".join(problems))
    return questions


def rank_of_right_moment(results: list[dict], item: dict) -> int | None:
    for rank, result in enumerate(results, 1):
        if (result["filename"] == item["lecture"]
                and result["start_seconds"] <= item["to"] and result["end_seconds"] >= item["from"]):
            return rank
    return None


def main() -> None:
    paths = sys.argv[1:] or list(QUESTION_SETS)
    question_sets = {path: load_questions(path) for path in paths}  # report mistakes first
    search.semantic("warm up")  # loads the model and opens the database connection
    rows = {path: [ask(number, item) for number, item in enumerate(questions, 1)]
            for path, questions in question_sets.items()}
    for path in paths:
        summarise(f"{QUESTION_SETS.get(path, path)}: {len(rows[path])} questions", rows[path])
    print("\nLatency: one search at a time, measured inside Python without HTTP. Semantic and hybrid "
          "include\nembedding the question.")


def ask(number: int, item: dict) -> dict:
    """Run one question through every search. Returns {search name: (rank, times)}."""
    print(f"{number}. {item['question']}")
    print(f"   expected: {item['lecture']} {clock(item['from'])}-{clock(item['to'])}")
    row = {}
    for name, run in SEARCHES.items():
        times = []
        for _ in range(REPEATS):
            started = time.perf_counter()
            results = run(item["question"], limit=TOP)
            times.append((time.perf_counter() - started) * 1000)
        rank = rank_of_right_moment(results, item)
        row[name] = (rank, times)
        first = (f"{results[0]['filename']} {clock(results[0]['start_seconds'])}"
                 if results else "no results")
        print(f"   {name:<9} right moment at rank: {rank or f'not in top {TOP}':<12} (first: {first})")
    return row


def summarise(title: str, rows: list[dict]) -> None:
    total = len(rows)
    print(f"\n{title}")
    print(f"  {'':<10}{'top 1':>12}{f'top {TOP}':>13}{'median':>12}{'95th pct':>12}")
    for name in SEARCHES:
        ranks = [row[name][0] for row in rows]
        times = [ms for row in rows for ms in row[name][1]]
        top1 = sum(rank == 1 for rank in ranks)
        top5 = sum(rank is not None for rank in ranks)
        p95 = statistics.quantiles(times, n=20, method="inclusive")[-1]
        print(f"  {name:<10}{f'{top1}/{total} ({top1 / total:.0%})':>12}"
              f"{f'{top5}/{total} ({top5 / total:.0%})':>13}"
              f"{statistics.median(times):>9.1f} ms{p95:>9.1f} ms")
    if total < 50:
        print(f"  {total} questions are too few to be sure: one question moves a result by {1 / total:.0%}.")


if __name__ == "__main__":
    main()
