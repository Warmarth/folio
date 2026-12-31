"""A monthly email about which languages people learn and use, to help choose Folio's next one.

The numbers come straight from two public datasets, never from the AI:
  - PYPL: how often tutorials for each language are searched for on Google. Updated monthly.
  - GitHub Innovation Graph: how many people pushed code in each language. Updated every quarter.
The AI only writes the advice. Without it, the email picks the fastest-growing planned language.

An outside timer calls /tasks/language-report. It can call several times: one email goes out a month.
"""
import csv
import io
import json
import logging
import os
import re
import statistics
import threading
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from app.database import db
from app.models import LanguageReport
from app.services.email_client import send_email

PYPL_URL = "https://raw.githubusercontent.com/pypl/pypl.github.io/master/PYPL/All.js"
GITHUB_URL = "https://raw.githubusercontent.com/github/innovationgraph/main/data/languages.csv"
SOURCES = "https://pypl.github.io/PYPL.html\nhttps://innovationgraph.github.com/global-metrics/programming-languages"

ON_FOLIO = ("Go", "Python", "JavaScript", "TypeScript")
PLANNED = ("SQL (Postgres)", "C#", "PHP", "Dart", "Ruby")
COUNTRY = "NG"
LAGOS = timezone(timedelta(hours=1))
RETRY_AFTER = timedelta(minutes=10)   # an unfinished report older than this was interrupted
MIN_PEOPLE = 50_000   # smaller languages jump around too much to compare

# GitHub's name -> ours. PYPL has no SQL, and counts C and C++ together.
GITHUB_NAMES = {"PLpgSQL": "SQL (Postgres)", "C": "C/C++", "C++": "C/C++"}


def _open(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Folio/1.0"})
    return urllib.request.urlopen(request, timeout=60)


def read_pypl(text):
    """Returns the newest month's date, and {language: (share, share a month ago, share a year ago)}."""
    head = text.split("// begin section languages")[1].split("// end section languages")[0]
    names = re.findall(r"'([^']+)'", head)
    rows = re.findall(r"\[new Date\((\d+),(\d+),\d+\),([\d.,eE+-]+)\]", text)
    year, month, newest = rows[-1]
    values = [[float(v) for v in row.split(",")] for row in (newest, rows[-2][2], rows[-13][2])]
    if any(len(v) != len(names) for v in values):
        raise ValueError("PYPL changed its format")
    # JavaScript counts months from 0
    return datetime(int(year), int(month) + 1, 1), dict(zip(names, zip(*values)))


def read_github(lines):
    """Returns the newest (year, quarter), and {language: (people, people a quarter ago)} for the
    world and for COUNTRY."""
    world, country = {}, {}
    for row in csv.DictReader(lines):
        quarter = (int(row["year"]), int(row["quarter"]))
        name = GITHUB_NAMES.get(row["language"], row["language"])
        people = int(row["num_pushers"])
        world.setdefault(quarter, Counter())[name] += people
        if row["iso2_code"] == COUNTRY:
            country.setdefault(quarter, Counter())[name] += people
    newest, previous = sorted(world)[-1], sorted(world)[-2]

    def pairs(table):
        now, before = table.get(newest, {}), table.get(previous, {})
        return {name: (count, before.get(name, 0)) for name, count in now.items()}

    return newest, pairs(world), pairs(country)


def _growth(pair):
    """Percent, or None when there is nothing to compare with."""
    return round(100 * (pair[0] / pair[1] - 1)) if pair and pair[1] else None


def _signed(growth):
    return "new" if growth is None else f"up {growth}%" if growth > 0 else f"down {-growth}%" if growth < 0 else "no change"


def _learning_line(name, pypl):
    if name not in pypl:
        return f"- {name}: not measured here"
    now, month_ago, year_ago = (f"{100 * v:.1f}%" for v in pypl[name])
    return f"- {name}: {now} (last month {month_ago}, last year {year_ago})"


def _using_line(name, world, country):
    line = f"- {name}: {world.get(name, (0, 0))[0]:,} people, {_signed(_growth(world.get(name)))}"
    if name in country:
        line += f". Nigeria: {country[name][0]:,}, {_signed(_growth(country[name]))}"
    return line


def _fastest_other(pypl, world):
    """The fastest-growing language that is neither on Folio nor planned. PYPL's list is used to
    leave out things like Dockerfile that are not programming languages people learn."""
    others = [n for n in pypl if n not in ON_FOLIO + PLANNED and world.get(n, (0, 0))[0] >= MIN_PEOPLE and world[n][1]]
    return max(others, key=lambda n: _growth(world[n]), default=None)


def _advice(facts, choices, world):
    try:
        from app.evaluator.ai_evaluator import next_language_ai
        advice = next_language_ai(facts, choices)
        return f"{advice['language']}. {advice['why']}\n\nExercise idea: {advice['exercise']}"
    except Exception:
        logging.exception("language report: no AI advice; using the numbers alone")
        growths = {n: _growth(world.get(n)) for n in PLANNED}
        best = max(PLANNED, key=lambda n: -100 if growths[n] is None else growths[n])
        return f"{best}. It is growing fastest among your planned languages ({_signed(_growth(world.get(best)))})."


def write_report(pypl_text, github_lines):
    """Returns the subject and text of the email."""
    month, pypl = read_pypl(pypl_text)
    (year, quarter), world, country = read_github(github_lines)
    other = _fastest_other(pypl, world)
    typical = statistics.median(
        _growth(world[n]) for n in pypl if world.get(n, (0, 0))[0] >= MIN_PEOPLE and world[n][1])

    def lines(make, names):
        return "\n".join(make(name) for name in names)

    learning = lambda name: _learning_line(name, pypl)
    using = lambda name: _using_line(name, world, country)
    months = ("January to March", "April to June", "July to September", "October to December")[quarter - 1]
    extra = f"\n\nGrowing fastest outside your list:\n{using(other)}" if other else ""
    facts = f"""WHAT PEOPLE ARE LEARNING
Share of language tutorial searches on Google, {month:%B %Y}.

Planned for Folio:
{lines(learning, PLANNED)}

Already on Folio:
{lines(learning, ON_FOLIO)}

WHAT PEOPLE ARE WRITING
People who pushed code to GitHub, {months} {year}, compared with the 3 months before. Growth of
about {typical:.0f}% was typical, so look for languages well above or below that.

Planned for Folio:
{lines(using, PLANNED)}

Already on Folio:
{lines(using, ON_FOLIO)}{extra}"""

    advice = _advice(facts, PLANNED + ((other,) if other else ()), world)
    text = f"""WHICH LANGUAGE TO ADD NEXT
{advice}

{facts}

GitHub's numbers come out every 3 months, so they can be the same as in your last email.

Sources:
{SOURCES}
"""
    return f"Folio language report, {datetime.now(LAGOS):%B %Y}", text


def _claim(month, now):
    """True if this call should send the month's report. Only one call can get True."""
    try:
        db.session.add(LanguageReport(month=month, started_at=now))
        db.session.commit()
        return True
    except IntegrityError:
        db.session.rollback()
    taken_over = LanguageReport.query.filter(
        LanguageReport.month == month, LanguageReport.sent_at.is_(None),
        LanguageReport.started_at < now - RETRY_AFTER,
    ).update({"started_at": now}, synchronize_session=False)
    db.session.commit()
    return bool(taken_over)


def _send(app, month, to):
    with app.app_context():
        report = LanguageReport.query.filter_by(month=month)
        try:
            with _open(PYPL_URL) as page:
                pypl_text = page.read().decode("utf-8")
            with _open(GITHUB_URL) as page:
                subject, text = write_report(pypl_text, io.TextIOWrapper(page, "utf-8"))
            send_email(to, subject, text)
            report.update({"sent_at": datetime.now(timezone.utc)}, synchronize_session=False)
            logging.warning("language report: sent for %s", month)
        except Exception as err:
            detail = err.read().decode("utf-8", "replace")[:300] if hasattr(err, "read") else ""
            logging.exception("language report: not sent: %s", detail)
            report.delete(synchronize_session=False)   # so the next call tries again
        db.session.commit()


def start_report(app):
    """Sends this month's report in the background, because the timer does not wait long.
    Returns False if it was already sent or is being sent."""
    now = datetime.now(timezone.utc)
    month = f"{now.astimezone(LAGOS):%Y-%m}"
    if not _claim(month, now):
        return False
    threading.Thread(target=_send, args=(app, month, os.environ["REPORT_EMAIL"].strip()), daemon=True).start()
    return True
