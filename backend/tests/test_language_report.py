import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.database import db
from app.evaluator import ai_evaluator
from app.models import LanguageReport
from app.services import language_report_service as service
from test_password_reset import app, wait_for_background   # noqa: F401 (app is a fixture)

NAMES = ["C#", "Dart", "PHP", "Ruby", "Go", "Python", "JavaScript", "TypeScript", "Rust", "Zig"]


def pypl():
    rows = [f"[new Date({2025 + i // 12},{i % 12},1)," + ",".join([str(round(0.01 + i / 1000, 4))] * len(NAMES)) + "]"
            for i in range(11, 24)]
    names = ", ".join(f"'{n}'" for n in NAMES)
    return f"graphData = [\n['Date', // begin section languages\n{names}\n// end section languages\n],\n" + ",\n".join(rows) + "\n];"


def github():
    lines = ["num_pushers,language,language_type,iso2_code,year,quarter"]
    for name in ["PLpgSQL", "Dockerfile", *NAMES]:
        size = 100 if name == "Zig" else 100_000
        grown = {"PLpgSQL": 1.5, "Rust": 1.3, "Dockerfile": 9, "Zig": 9, "Ruby": 0.9}.get(name, 1.2)
        for place, share in (("US", 1), ("NG", 0.1)):
            lines += [f"{int(size * share)},{name},programming,{place},2026,1",
                      f"{int(size * share * grown)},{name},programming,{place},2026,2"]
    return "\n".join(lines)


@pytest.fixture
def ready(monkeypatch):
    sent = []
    monkeypatch.setenv("REPORT_EMAIL", "owner@example.com")
    monkeypatch.setenv("TASK_KEY", "secret")
    monkeypatch.setattr(service, "_open", lambda url: io.BytesIO((pypl() if "pypl" in url else github()).encode()))
    monkeypatch.setattr(service, "send_email", lambda *email: sent.append(email))
    monkeypatch.setattr(ai_evaluator, "next_language_ai", lambda report, choices: {
        "language": choices[0], "why": "It grew 50%.", "exercise": "List unpaid invoices."})
    return sent


def ping(app, want, key="secret"):   # noqa: F811
    response = app.test_client().get("/tasks/language-report", headers={"X-Task-Key": key} if key else {})
    assert response.status_code == want, response.get_json()
    wait_for_background()


def test_sent_once_a_month_and_only_with_the_key(app, ready, monkeypatch):   # noqa: F811
    ping(app, 401, key=None)
    ping(app, 401, key="wrong")
    assert not ready
    ping(app, 202)
    ping(app, 200)
    assert len(ready) == 1 and ready[0][0] == "owner@example.com"
    monkeypatch.delenv("TASK_KEY")
    ping(app, 503)


def test_other_ways_to_send_the_key(app, ready):   # noqa: F811
    client = app.test_client()
    path = "/tasks/language-report"
    assert "No key arrived" in client.get(path).get_json()["message"]
    wrong = client.get(path, headers={"X-Task-Key": "wrong"})
    assert wrong.status_code == 401 and "5 characters" in wrong.get_json()["message"]
    assert client.get(path, auth=("folio", "wrong")).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer secret"}).status_code == 401
    assert client.get(path, auth=("folio", "secret")).status_code == 202
    wait_for_background()
    assert client.get(path, headers={"X-Task-Key": ' "secret". '}).status_code == 200
    assert len(ready) == 1


def test_a_failure_is_tried_again(app, ready, monkeypatch):   # noqa: F811
    good = service.send_email

    def broken(*_):
        raise OSError("Brevo is down")

    monkeypatch.setattr(service, "send_email", broken)
    ping(app, 202)
    monkeypatch.setattr(service, "send_email", good)
    ping(app, 202)
    assert len(ready) == 1

    # A server that stopped halfway leaves a report that was started but never sent
    LanguageReport.query.update({"sent_at": None})
    db.session.commit()
    ping(app, 200)   # could still be running
    LanguageReport.query.update({"started_at": datetime.now(timezone.utc) - timedelta(minutes=11)})
    db.session.commit()
    ping(app, 202)
    assert len(ready) == 2


def test_the_numbers(ready):
    subject, text = service.write_report(pypl(), io.StringIO(github()))
    assert subject.startswith("Folio language report, ")
    assert "SQL (Postgres). It grew 50%." in text and "Exercise idea: List unpaid invoices." in text
    assert "Google, December 2026." in text and "April to June 2026" in text
    assert "- C#: 3.3% (last month 3.2%, last year 2.1%)" in text
    assert "- SQL (Postgres): not measured here" in text
    assert "- SQL (Postgres): 165,000 people, up 50%. Nigeria: 15,000, up 50%" in text
    assert "- Ruby: 99,000 people, down 10%" in text
    assert "about 20% was typical" in text
    assert "outside your list:\n- Rust:" in text   # not Dockerfile, and not tiny Zig


def test_works_without_the_ai(ready, monkeypatch):
    monkeypatch.setattr(ai_evaluator, "next_language_ai", lambda *_: 1 / 0)
    _, text = service.write_report(pypl(), io.StringIO(github()))
    assert "SQL (Postgres). It is growing fastest among your planned languages (up 50%)." in text


@pytest.mark.parametrize("language, ok", [("SQL (Postgres)", True), ("COBOL", False)])
def test_the_ai_must_pick_from_the_choices(monkeypatch, language, ok):
    class Fake:
        def __getattr__(self, _):
            return self

        def with_options(self, **_):
            return self

        def create(self, **_):
            self.content = json.dumps({"language": language, "why": "w", "exercise": "e"})
            return self

        def __getitem__(self, _):
            return self

    monkeypatch.setattr(ai_evaluator, "client", Fake())
    if ok:
        assert ai_evaluator.next_language_ai("report", service.PLANNED)["language"] == language
    else:
        with pytest.raises(ValueError):
            ai_evaluator.next_language_ai("report", service.PLANNED)
