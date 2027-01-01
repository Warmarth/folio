"""SQL exercises: a mentor's tables, a learner's query, and whether it gives the right answer.

Everything runs on the server, in a throwaway SQLite database made for that one run. So nothing can
be faked in the browser, and hidden rows stay hidden.

Each check is an ExerciseTestCase: `stdin` holds the SQL that makes the tables, and `expected_output`
what the mentor's own answer gave on them, as JSON:
    {"result": {"columns", "rows"}, "ordered": bool}   for a query
    {"tables": [...]}                                  for an answer that changes the tables
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

WORKER = Path(__file__).with_name("sql_worker.py")
TIMEOUT_SECONDS = 25
MAX_SETUP_CHARS = 10_000
MAX_PLAYGROUND_TABLES = 200_000   # room for an uploaded CSV file of about 1,000 rows
MAX_EXPECTED_CHARS = 20_000
MAX_SHOWN_ROWS = 50       # of a result that is saved with a submission
MAX_SHOWN_CHARS = 8_000
_slots = threading.BoundedSemaphore(2)   # Render's free plan has little memory


class SqlUnavailableError(Exception):
    """The query could not be run; says nothing about whether it is right."""


def run_sql(jobs):
    """jobs: [(setup, code)]. Returns one answer for each, as described in sql_worker.py."""
    if not _slots.acquire(timeout=15):
        raise SqlUnavailableError("Many queries are running right now. Try again in a moment")
    try:
        # -I: ignore settings and folders that could change what Python loads
        done = subprocess.run(
            [sys.executable, "-I", str(WORKER)],
            input=json.dumps({"jobs": [{"setup": s, "code": c} for s, c in jobs]}),
            capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_SECONDS,
            env={k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ},   # Windows needs this one
        )
        answers = json.loads(done.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError) as err:
        raise SqlUnavailableError("The query could not be run. Try a simpler one") from err
    finally:
        _slots.release()
    return answers


def _bare(sql):
    """The SQL without comments, text and anything in brackets, to see only its outline."""
    sql = re.sub(r"--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", " ", sql, flags=re.S)
    out, depth = [], 0
    for char in sql:
        depth += (char == "(") - (char == ")")
        out.append(char if depth <= 0 else " ")
    return "".join(out)


def asks_for_order(sql):
    """Whether the last statement sorts its rows, so that their order is part of the answer."""
    parts = [p for p in _bare(sql).split(";") if p.strip()]
    return bool(parts and re.search(r"\border\s+by\b", parts[-1], re.I))


def _value(value):
    # 2 and 2.0 are the same answer, and so are two sums that differ only in the last decimals
    return round(float(value), 6) if isinstance(value, (int, float)) else value


def _rows(table, ordered):
    rows = [[_value(v) for v in row] for row in table["rows"]]
    return rows if ordered else sorted(rows, key=lambda r: json.dumps(r))


def _same(want, got, ordered):
    return len(want["columns"]) == len(got["columns"]) and _rows(want, ordered) == _rows(got, ordered)


def is_right(expected, answer):
    if answer["error"]:
        return False
    if "result" in expected:
        return answer["result"] is not None and _same(expected["result"], answer["result"], expected["ordered"])
    want = {t["name"].lower(): t for t in expected["tables"]}
    got = {t["name"].lower(): t for t in answer["tables"]}
    return want.keys() == got.keys() and all(_same(want[n], got[n], False) for n in want)


def make_checks(tables, hidden_tables, solution):
    """Runs the mentor's own answer to find out what is right.

    Returns ([{"stdin", "expected_output", "is_hidden"}], answers, None) or (None, None, problem)."""
    if not isinstance(tables, str) or not tables.strip():
        return None, None, "Write the SQL that makes the tables"
    if not isinstance(hidden_tables, str) or not isinstance(solution, str):
        return None, None, "The tables and the answer must be text"
    if not solution.strip():
        return None, None, "Write the correct answer, so Folio knows what to check for"
    if max(len(tables), len(hidden_tables), len(solution)) > MAX_SETUP_CHARS:
        return None, None, f"Keep each part under {MAX_SETUP_CHARS:,} characters"

    setups = [(tables, False)] + ([(hidden_tables, True)] if hidden_tables.strip() else [])
    answers = run_sql([(setup, solution) for setup, _ in setups])
    checks = []
    for (setup, hidden), answer in zip(setups, answers):
        where = "the hidden tables" if hidden else "the tables"
        if answer["error"]:
            return None, None, (f"There is a mistake in {where}: {answer['error']}" if answer["in_setup"]
                                else f"Your answer does not work on {where}: {answer['error']}")
        if not answer["tables"]:
            return None, None, f"There is no CREATE TABLE in {where}"
        expected = ({"result": answer["result"], "ordered": asks_for_order(solution)} if answer["result"]
                    else {"tables": answer["tables"]})
        text = json.dumps(expected)
        if len(text) > MAX_EXPECTED_CHARS:
            return None, None, "The right answer has too many rows. Use smaller tables"
        checks.append({"stdin": setup, "expected_output": text, "is_hidden": hidden})
    if len({"result" in json.loads(c["expected_output"]) for c in checks}) > 1:
        return None, None, "Your answer must return rows on both sets of tables, or on neither"
    return checks, answers, None


def _shown(answer, expected):
    """What to save of an answer, small enough to keep and to show."""
    table = answer["result"]
    if table is None or "tables" in expected:
        return ""
    rows = table["rows"][:MAX_SHOWN_ROWS]
    while rows and len(json.dumps(rows)) > MAX_SHOWN_CHARS:
        rows = rows[:len(rows) // 2]
    return json.dumps({"columns": table["columns"], "rows": rows, "total": len(table["rows"])})


def _count(items, word):
    return f"{len(items)} {word}{'' if len(items) == 1 else 's'}"


def _hint(expected, answer):
    """Why an answer without errors is not right, when that is easy to say."""
    if "tables" in expected:
        return "The tables do not hold the right rows afterwards."
    want, got = expected["result"], answer["result"]
    if got is None:
        return "Your answer returned no rows. End with a SELECT."
    if len(want["columns"]) != len(got["columns"]):
        return f"Your answer has {_count(got['columns'], 'column')}. It should have {len(want['columns'])}."
    if len(want["rows"]) != len(got["rows"]):
        return f"Your answer has {_count(got['rows'], 'row')}. It should have {len(want['rows'])}."
    if expected["ordered"] and _same(want, got, False):
        return "The rows are right, but not in the right order."
    return "Some of the values are not right."


def grade_sql(test_cases, code):
    """Checks a learner's answer. The results look like those of code exercises."""
    started = time.monotonic()
    answers = run_sql([(t.stdin, code) for t in test_cases])
    each = round((time.monotonic() - started) * 1000 / max(len(answers), 1))
    results = []
    for test, answer in zip(test_cases, answers):
        if answer["in_setup"]:   # the mentor's tables worked when they were saved
            raise SqlUnavailableError("The tables could not be made. Tell your mentor")
        expected = json.loads(test.expected_output)
        passed = is_right(expected, answer)
        results.append({
            "test_id": test.id,
            "passed": passed,
            "is_hidden": test.is_hidden,
            "actual_output": _shown(answer, expected),
            "stderr": answer["error"] or ("" if passed else _hint(expected, answer)),
            "exit_code": 0,
            "timed_out": False,
            "duration_ms": each,
        })
    return results, answers
