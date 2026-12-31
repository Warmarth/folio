"""Tests that call the learner's function and check what it returns.

A mentor writes a call, such as  add_all([1, 2, 3])  in the exercise's language, and the value it
should return, such as  6 . Folio adds a little code around the learner's file that makes the call
and prints the result as JSON after a random marker. The right answer is never sent to the runner.
"""
import ast
import json
import math
import re
import secrets

GO_IMPORTS = 'import folioJSON "encoding/json"; import folioOS "os"'

# Goes after the learner's Go code. Results such as (int, error) become a list.
GO_MAIN = """

func folioResult(values ...any) any {
	for i, value := range values {
		if err, isError := value.(error); isError {
			values[i] = err.Error()
		}
	}
	if len(values) == 1 {
		return values[0]
	}
	return values
}

func main() {
	result, err := folioJSON.Marshal(folioResult(%s))
	if err != nil {
		panic(err)
	}
	folioOS.Stdout.WriteString("\\n%s" + string(result))
}
"""

# The learner's file is loaded as a module, so code under  if __name__ == "__main__"  does not run.
PYTHON = """import asyncio, inspect, json, sys, types
module = types.ModuleType("solution")
sys.modules["solution"] = module
exec(compile({code!r}, "main.py", "exec"), module.__dict__)
result = eval({call!r}, module.__dict__)
if inspect.iscoroutine(result):
    result = asyncio.run(result)
def plain(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=repr)
    try:
        return list(value)
    except TypeError:
        return str(value)
sys.stdout.write("\\n{marker}" + json.dumps(result, default=plain))
"""

JAVASCRIPT = """

;(async () => {
  const result = await (%s
  );
  const plain = (key, value) =>
    value instanceof Set ? [...value] : value instanceof Map ? Object.fromEntries(value)
      : typeof value === "bigint" ? Number(value) : value;
  process.stdout.write("\\n%s" + (JSON.stringify(result, plain) ?? "null"));
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""


def build_program(language, code, call):
    """Returns the program to run, and the marker that comes before the result."""
    marker = f"folio-{secrets.token_hex(8)}:"
    call = call.strip().rstrip(";")
    if language == "python":
        return PYTHON.format(code=code, call=call, marker=marker), marker
    if language == "go":
        # Kept on the package line, so that line numbers in error messages stay right.
        code, found = re.subn(r"(?m)^\s*package\s+\w+", f"package main; {GO_IMPORTS}", code, count=1)
        if not found:
            code = f"package main; {GO_IMPORTS}; {code.lstrip()}"
        code = re.sub(r"(?m)^func\s+main\s*\(\s*\)", "func folioLearnerMain()", code)
        return code + GO_MAIN % (call, marker), marker
    return code + JAVASCRIPT % (call, marker), marker


def read_expected(text):
    """Turns what the mentor typed into a value. Returns (value, error message).

    JSON and Python spelling both work: true or True, null or None, "text" or 'text'.
    Anything else is plain text, so olleh means the same as "olleh"."""
    text = text.strip()
    for read in (json.loads, ast.literal_eval):
        try:
            return _as_json(read(text)), None
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            pass
    if text[:1] in tuple("[{(\"'"):
        return None, f"Folio can't read {text[:60]} as a value. Check its brackets, commas and quotes"
    return text, None


def _as_json(value):
    return json.loads(json.dumps(value, default=lambda v: sorted(v, key=repr)))


def same(actual, expected):
    """Equal in the way a mentor means it: 5 is 5.0, tiny rounding is ignored, true is not 1."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual is expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return actual == expected or math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12)
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(map(same, actual, expected))
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(same(actual[k], expected[k]) for k in actual)
    return type(actual) is type(expected) and actual == expected


def read_result(language, stdout, marker, expected_text):
    """Returns (passed, what came back as text, what the learner printed)."""
    printed, found, result = stdout.rpartition("\n" + marker)
    if not found:
        return False, "", stdout.strip()
    try:
        value = json.loads(result)
    except ValueError:
        return False, result, printed.strip()
    expected, _ = read_expected(expected_text)
    if language == "go" and value is None and expected == []:
        value = []   # an empty list in Go is often nil
    printed = printed.strip()
    if value is None and expected is not None:
        note = "nothing" + (" (it printed the answer instead of returning it)"
                            if printed and same(read_expected(printed)[0], expected) else "")
        return False, note, printed
    return same(value, expected), json.dumps(value, ensure_ascii=False), printed
