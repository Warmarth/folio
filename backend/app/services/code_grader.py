"""Grades a code submission by running it against an exercise's test cases."""
import time

from app.services.function_tests import build_program, read_result
from app.services.sql_sandbox import SqlUnavailableError, grade_sql
from app.services.runner_client import run_code, RunnerError

GRADING_DEADLINE_SECONDS = 50   # time the learner's program may use, not counting waiting in line
MAX_TOTAL_SECONDS = 60          # including waiting; after this the runner is too busy to grade fairly
MAX_STORED_TEXT = 2000          # keep saved output small


class GraderUnavailableError(Exception):
    """The runner could not be reached or refused the request."""


def normalize(text):
    """Trailing spaces on each line and the final newline are ignored."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).rstrip("\n")


class CodeGrader:
    def grade(self, exercise, code, user_id):
        return self.run_tests(exercise.language.value, exercise.test_mode, exercise.test_cases, code, user_id)

    def run_tests(self, lang, mode, test_cases, code, user_id):
        """mode "program": type the input, compare what is printed.
        mode "function": make the call written in stdin, compare what it returns.
        mode "sql": make the tables in stdin, compare what the query gives."""
        if mode == "sql":
            try:
                return self._outcome(grade_sql(test_cases, code)[0])
            except SqlUnavailableError as err:
                raise GraderUnavailableError(str(err)) from err

        runner_user = f"g-{user_id}"   # the runner gives "g-" ids the higher grading limit
        started = time.monotonic()
        queued = 0.0         # seconds spent waiting for a free runner slot
        results = []
        skip_reason = None   # once set, the remaining tests are not run

        for test in test_cases:
            if skip_reason is None:
                elapsed = time.monotonic() - started
                if elapsed - queued > GRADING_DEADLINE_SECONDS:
                    skip_reason = "Skipped: grading time limit reached"
                elif elapsed > MAX_TOTAL_SECONDS:
                    # Slow because of the queue, not the code: don't mark the learner's answer wrong.
                    raise GraderUnavailableError("Code runner is busy")
            if skip_reason:
                results.append({
                    "test_id": test.id, "passed": False, "is_hidden": test.is_hidden,
                    "actual_output": "", "stderr": skip_reason,
                    "exit_code": None, "timed_out": False, "duration_ms": 0,
                })
                continue

            program, marker, stdin = code, None, test.stdin
            if mode == "function":
                program, marker = build_program(lang, code, test.stdin)
                stdin = ""
            try:
                run = run_code(runner_user, lang, program, stdin)
            except RunnerError as err:
                raise GraderUnavailableError(err.message) from err

            queued += (run.get("queuedMs") or 0) / 1000
            actual = run.get("stdout") or ""
            if marker:
                right, actual, printed = read_result(lang, actual, marker, test.expected_output)
            else:
                right, printed = normalize(actual) == normalize(test.expected_output), ""
            passed = (
                right
                and run.get("exitCode") == 0
                and not run.get("timedOut")
                and not run.get("truncated")
            )
            if run.get("timedOut"):
                # An infinite loop will usually hang on every test; don't wait for each one.
                skip_reason = "Skipped: an earlier test timed out"
            results.append({
                "test_id": test.id,
                "passed": passed,
                "is_hidden": test.is_hidden,
                "actual_output": actual[:MAX_STORED_TEXT],
                "stderr": (run.get("stderr") or "")[:MAX_STORED_TEXT],
                "exit_code": run.get("exitCode"),
                "timed_out": bool(run.get("timedOut")),
                "duration_ms": run.get("durationMs"),
                **({"printed": printed[:MAX_STORED_TEXT]} if printed else {}),
            })

        return self._outcome(results)

    @staticmethod
    def _outcome(results):
        passed_count = sum(1 for r in results if r["passed"])
        total = len(results)
        return {
            "passed": total > 0 and passed_count == total,
            "results": results,
            "feedback": f"Passed {passed_count} of {total} tests.",
        }