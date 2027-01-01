"""Runs SQL in throwaway databases. Started by sql_sandbox.py as a separate program, with none of
Folio's settings, so nothing in a query can reach Folio's own database, keys or files.

Reads {"jobs": [{"setup": "...", "code": "..."}]} and prints one answer per job:
    {"error": text or null, "in_setup": bool, "result": {"columns", "rows"} or null, "tables": [...]}
"result" is what the last statement that returns rows gave; "tables" is every table afterwards.
"""
import json
import math
import sqlite3
import sys
import time

SECONDS = 2               # for each job
MAX_ROWS = 1000
MAX_TEXT = 100_000        # the longest single value
MAX_OUTPUT = 400_000      # of one job, as JSON
MEMORY = 160 * 1024 * 1024

BLOCKED = {
    sqlite3.SQLITE_ATTACH: "ATTACH is turned off here",
    sqlite3.SQLITE_DETACH: "DETACH is turned off here",
    sqlite3.SQLITE_PRAGMA: "PRAGMA is turned off here",
}


class Problem(Exception):
    pass


def limit_process():
    try:
        import resource
    except ImportError:   # Windows, for development only
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))   # no files at all


def statements(script, deadline):
    """Splits at the semicolons that end a statement, not those inside text, comments or triggers."""
    start = 0
    for i, char in enumerate(script):
        if char == ";" and time.monotonic() > deadline:   # many semicolons in one long text are slow to read
            raise Problem(f"Stopped after {SECONDS} seconds. Use smaller tables")
        if char == ";" and sqlite3.complete_statement(script[start:i + 1]):
            yield script[start:i + 1]
            start = i + 1
    if script[start:].strip():
        yield script[start:]


def plain(value):
    if isinstance(value, bytes):
        return f"x'{value.hex()}'"
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def read(cursor):
    rows = cursor.fetchmany(MAX_ROWS + 1)
    if len(rows) > MAX_ROWS:
        raise Problem(f"That gives more than {MAX_ROWS} rows. Ask for fewer")
    return {"columns": [c[0] for c in cursor.description], "rows": [[plain(v) for v in row] for row in rows]}


class Database:
    def __init__(self):
        self.reason = None
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute("PRAGMA temp_store = MEMORY")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_TEXT)
        self.deadline = time.monotonic() + SECONDS
        self.db.set_progress_handler(lambda: time.monotonic() > self.deadline, 2000)

    def check(self, action, *_):
        if action in BLOCKED:
            self.reason = BLOCKED[action]
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def run(self, script):
        """Returns what the last statement with rows gave, or None."""
        last = None
        self.db.set_authorizer(self.check)
        try:
            for statement in statements(script, self.deadline):
                self.reason = None
                cursor = self.db.execute(statement)
                if cursor.description:
                    last = read(cursor)
        except sqlite3.Error as err:
            if time.monotonic() > self.deadline:
                raise Problem(f"Stopped after {SECONDS} seconds. Is something joined without a condition?") from err
            raise Problem(self.reason or str(err)) from err
        except sqlite3.Warning as err:
            raise Problem(str(err)) from err
        except MemoryError as err:
            raise Problem("That needs too much memory") from err
        finally:
            self.db.set_authorizer(None)
        return last

    def tables(self):
        names = [r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY rowid")]
        out = []
        for name in names:
            quoted = '"' + name.replace('"', '""') + '"'
            types = {c[1]: c[2] for c in self.db.execute(f"PRAGMA table_info({quoted})")}
            table = read(self.db.execute(f"SELECT * FROM {quoted}"))
            out.append({"name": name, "types": [types.get(c, "") for c in table["columns"]], **table})
        return out


def answer(job):
    blank = {"error": None, "in_setup": False, "result": None, "tables": []}
    try:
        database = Database()
        try:
            database.run(job["setup"])
        except Problem as err:
            return {**blank, "error": str(err), "in_setup": True}
        database.deadline = time.monotonic() + SECONDS
        result = database.run(job["code"])
        done = {**blank, "result": result, "tables": database.tables()}
    except Problem as err:
        return {**blank, "error": str(err)}
    except (sqlite3.Error, MemoryError):
        return {**blank, "error": "The tables could not be read after that"}
    if len(json.dumps(done)) > MAX_OUTPUT:
        return {**blank, "error": "That gives too much to show. Ask for less"}
    return done


if __name__ == "__main__":
    limit_process()
    jobs = json.load(sys.stdin)["jobs"]
    json.dump([answer(job) for job in jobs], sys.stdout)
