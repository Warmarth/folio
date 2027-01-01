from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from app.database import db
from app.models import Course, Payment, User
from app.services import billing_service, course_service, paystack_client
from app.storage import course_videos
from test_admin import emails, sign_in   # noqa: F401 (emails is a fixture)
from test_function_tests import account
from test_password_reset import app   # noqa: F401 (a fixture)

MB = 1024 * 1024
BANK = {"bank_code": "058", "account_number": "0123456789"}


@pytest.fixture
def paystack(monkeypatch):
    """Stands in for Paystack: remembers what was asked, and answers what a test sets."""
    class Fake:
        started, results, subaccounts, down, looked = {}, {}, [], False, 0

        def call(self, method, path, body=None):
            if self.down:
                raise paystack_client.PaystackError("Could not reach Paystack")
            if path == "/transaction/initialize":
                self.started[body["reference"]] = body
                self.last = body
                return {"authorization_url": "https://checkout.example/" + body["reference"]}
            if path.startswith("/transaction/verify/"):
                self.looked += 1
                reference = path.rsplit("/", 1)[1]
                return self.results.get(reference, {"status": "abandoned", "amount": 0, "currency": "NGN"})
            if path.startswith("/bank/resolve"):
                if "0000000000" in path:
                    raise paystack_client.PaystackError("no", 422)
                return {"account_name": "TUNDE SAMPLE"}
            if path.startswith("/bank"):
                return [{"code": "058", "name": "GTBank"}, {"code": "044", "name": "Access Bank"}]
            if method == "PUT":
                raise paystack_client.PaystackError("unknown", 404)
            self.subaccounts.append(body)
            return {"subaccount_code": f"ACCT_{len(self.subaccounts)}"}

        def money_arrives(self, **changes):
            self.results[self.last["reference"]] = {"status": "success", "amount": self.last["amount"],
                                                    "currency": "NGN", **changes}
            return self.last["reference"]

    fake = Fake()
    fake.started, fake.results, fake.subaccounts = {}, {}, []
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(paystack_client, "_call", fake.call)
    monkeypatch.setattr(course_service, "name_checks", course_service.GuessLimit(10, 900))
    monkeypatch.setattr(course_service, "_banks", {"at": 0, "list": []})
    return fake


@pytest.fixture
def storage(monkeypatch):
    files = {}
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "COURSES_BUCKET_NAME"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setattr(course_videos, "stored_size", files.get)
    monkeypatch.setattr(course_videos, "delete", lambda key: files.pop(key, None))
    return files


def ok(response, want=200):
    assert response.status_code == want, response.get_json()
    return response.get_json()


def prices(app, emails, price, cut=10, want=200):   # noqa: F811
    headers = {"Authorization": f"Bearer {sign_in(app, emails)}"}
    return ok(app.test_client().put("/api/admin/billing", headers=headers,
                                    json={"playground_price": price, "course_cut": cut}), want), headers


def key_of(url):
    return urlparse(url).path.split("/", 2)[2]


def add_video(mentor, storage, course, title="Intro", size=5 * MB):
    made = ok(mentor("post", f"/api/courses/mine/{course}/lessons", title=title, type="video/mp4", size=size), 201)
    storage[key_of(made["upload_url"])] = size
    ok(mentor("post", f"/api/courses/mine/{course}/lessons/{made['id']}/finish"))
    return made["id"]


def course_on_sale(mentor, storage, price=10_000):
    course = ok(mentor("post", "/api/courses/mine", title="Go basics", description="Start here.", price=price), 201)["id"]
    lesson = add_video(mentor, storage, course)
    if price:
        ok(mentor("put", "/api/courses/payout", **BANK))
    ok(mentor("patch", f"/api/courses/mine/{course}", is_published=True))
    return course, lesson


def test_playground_subscription(app, emails, paystack, monkeypatch):   # noqa: F811
    learner, mentor = account(app, "learner"), account(app, "mentor")
    query = {"tables": "", "code": "SELECT 1"}
    ok(learner("post", "/playground/sql", **query))   # free until an admin sets a price
    ok(learner("post", "/api/billing/playground"), 409)

    _, headers = prices(app, emails, 2000)
    state = ok(learner("get", "/api/billing/playground"))
    assert state["locked"] and state["price"] == 2000 and state["until"] is None
    ok(learner("post", "/playground/sql", **query), 402)
    ok(learner("post", "/playground/run", lang="python", code="print(1)"), 402)
    ok(mentor("post", "/playground/sql", **query))
    assert ok(mentor("get", "/api/billing/playground"))["price"] is None

    # Exercises stay free, but only for the language of a real one
    made = ok(mentor("post", "/api/exercises/create_exercise", title="A", description="B", level="easy", language="python",
                     test_cases=[{"stdin": "", "expected_output": "1"}]), 201)
    exercise = (made.get("data") or made.get("exercise") or made)["id"]
    monkeypatch.setattr("app.routes.run_routes.run_code", lambda *a: {"stdout": "1"})
    ok(learner("post", "/playground/run", lang="python", code="print(1)", exercise_id=exercise))
    ok(learner("post", "/playground/run", lang="go", code="x", exercise_id=exercise), 402)
    ok(learner("post", "/playground/run", lang="python", code="x", exercise_id="made-up"), 402)
    ok(learner("post", "/playground/run", lang="python", code="x", exercise_id=["x"]), 402)

    assert "checkout" in ok(learner("post", "/api/billing/playground"))["url"]
    assert paystack.last["amount"] == 200_000 and "subaccount" not in paystack.last
    reference = paystack.last["reference"]
    assert ok(learner("post", f"/api/billing/check/{reference}"))["status"] == "failed"
    ok(mentor("post", f"/api/billing/check/{reference}"), 404)   # someone else's

    for lie in ({"amount": 100}, {"currency": "GHS"}, {"status": "ongoing"}):
        paystack.money_arrives(**lie)
        assert ok(learner("post", f"/api/billing/check/{reference}"))["status"] != "paid"
    ok(learner("post", "/playground/sql", **query), 402)

    paystack.money_arrives()
    hook = {"event": "charge.success", "data": {"reference": reference}}
    for _ in range(2):   # Paystack may say it more than once
        ok(app.test_client().post("/api/billing/webhook", json=hook))
    assert ok(learner("post", f"/api/billing/check/{reference}"))["status"] == "paid"
    ok(learner("post", "/playground/sql", **query))
    user = User.query.filter_by(email="learner@example.com").one()
    db.session.refresh(user)
    left = user.playground_until - billing_service._utcnow()
    assert timedelta(days=29, hours=23) < left <= timedelta(days=30)

    # Paying early adds to what is left; running out locks again
    ok(learner("post", "/api/billing/playground"))
    ok(learner("post", f"/api/billing/check/{paystack.money_arrives()}"))
    db.session.refresh(user)
    assert user.playground_until - billing_service._utcnow() > timedelta(days=59)
    seen = ok(app.test_client().get("/api/admin/billing", headers=headers))
    assert seen["subscribers"] == 1 and seen["month"]["playgrounds"] == 4000 and len(seen["latest"]) == 2
    user.playground_until = billing_service._utcnow() - timedelta(minutes=1)
    db.session.commit()
    ok(learner("post", "/playground/sql", **query), 402)

    monkeypatch.delenv("PAYSTACK_SECRET_KEY")   # nobody can pay, so nobody is locked out
    ok(learner("post", "/playground/sql", **query))


def test_webhook_believes_nothing(app, paystack):   # noqa: F811
    client = app.test_client()
    for body in ({"data": {"reference": "made-up"}}, {"data": {"reference": {"a": 1}}}, {"data": []}, ["x"], None):
        ok(client.post("/api/billing/webhook", json=body))
    ok(client.post("/api/billing/webhook", data="not json"))
    assert paystack.looked == 0


def test_settings(app, emails, paystack, monkeypatch):   # noqa: F811
    for price, cut in ((50, 10), ("2000", 10), (2000.5, 10), (True, 10), (2000, 0), (2000, 60), (2000, None)):
        db.session.query(billing_service.BillingSettings).delete()
        User.query.delete()
        from app.models import Admin
        Admin.query.delete()
        db.session.commit()
        prices(app, emails, price, cut, 400)
    learner = account(app, "learner")
    ok(learner("get", "/api/admin/billing"), 401)
    ok(learner("put", "/api/admin/billing", playground_price=None, course_cut=5), 401)
    monkeypatch.delenv("PAYSTACK_SECRET_KEY")
    Admin.query.delete()
    db.session.commit()
    assert "PAYSTACK_SECRET_KEY" in prices(app, emails, 2000, 10, 400)[0]["message"]


def test_selling_a_course(app, emails, paystack, storage):   # noqa: F811
    mentor, learner = account(app, "mentor"), account(app, "learner")
    prices(app, emails, None, 20)
    new = {"title": "Go basics", "description": "Start here.", "price": 10_000}
    ok(learner("post", "/api/courses/mine", **new), 403)
    for wrong in ({"title": " "}, {"price": 499}, {"price": "500"}, {"price": False}, {"price": -1}, {"description": 3}):
        ok(mentor("post", "/api/courses/mine", **{**new, **wrong}), 400)
    course = ok(mentor("post", "/api/courses/mine", **new), 201)["id"]
    assert "video" in ok(mentor("patch", f"/api/courses/mine/{course}", is_published=True), 400)["message"]

    # A video counts only once it has really arrived
    lessons = f"/api/courses/mine/{course}/lessons"
    for wrong in ({"type": "text/html"}, {"size": 2 * 1024 * MB}, {"size": "5"}, {"title": ""}):
        ok(mentor("post", lessons, **{"title": "One", "type": "video/mp4", "size": MB, **wrong}), 400)
    made = ok(mentor("post", lessons, title="One", type="video/mp4", size=MB), 201)
    link = parse_qs(urlparse(made["upload_url"]).query)
    assert {"content-length", "content-type"} <= set(link["X-Amz-SignedHeaders"][0].split(";"))
    ok(mentor("post", f"{lessons}/{made['id']}/finish"), 409)
    storage[key_of(made["upload_url"])] = MB
    ok(mentor("post", f"{lessons}/{made['id']}/finish"))

    assert "bank account" in ok(mentor("patch", f"/api/courses/mine/{course}", is_published=True), 400)["message"]
    assert ok(mentor("post", "/api/courses/payout/name", **BANK))["account_name"] == "TUNDE SAMPLE"
    ok(mentor("post", "/api/courses/payout/name", bank_code="058", account_number="0000000000"), 400)
    ok(mentor("post", "/api/courses/payout/name", bank_code="058", account_number="12"), 400)
    ok(mentor("post", "/api/courses/payout/name", bank_code="999", account_number="0123456789"), 400)
    saved = ok(mentor("put", "/api/courses/payout", **BANK))
    assert saved["payout"] == {"bank_name": "GTBank", "account_name": "TUNDE SAMPLE", "last_digits": "6789"}
    ok(mentor("put", "/api/courses/payout", **BANK))   # unknown to Paystack now, so made again
    assert len(paystack.subaccounts) == 2

    assert ok(learner("get", "/api/courses"))["courses"] == []
    ok(learner("get", f"/api/courses/{course}"), 404)
    ok(mentor("patch", f"/api/courses/mine/{course}", is_published=True))
    assert ok(learner("get", "/api/courses"))["courses"][0]["owned"] is False

    seen = ok(learner("get", f"/api/courses/{course}"))
    assert seen["lessons"] == [{"id": made["id"], "title": "One"}] and not seen["owned"]
    video = f"/api/courses/{course}/lessons/{made['id']}/video"
    ok(learner("get", video), 402)
    ok(mentor("post", f"/api/courses/{course}/pay"), 403)

    ok(learner("post", f"/api/courses/{course}/pay"))
    assert paystack.last["amount"] == 1_000_000 and paystack.last["subaccount"] == "ACCT_2"
    assert paystack.last["transaction_charge"] == 200_000 and paystack.last["bearer"] == "account"
    ok(learner("get", video), 402)
    paystack.money_arrives()
    # They closed the page and press Buy again: the first payment is found, and there is no second one
    assert ok(learner("post", f"/api/courses/{course}/pay")) == {"url": None}
    assert len(paystack.started) == 1
    assert ok(learner("get", video))["url"].startswith("https://x.r2.cloudflarestorage.com/")
    ok(learner("post", f"/api/courses/{course}/pay"), 409)
    earned = ok(mentor("get", "/api/courses/mine"))["courses"][0]
    assert earned["sales"] == 1 and earned["earned"] == 8000

    # What was bought stays
    ok(mentor("delete", f"{lessons}/{made['id']}"), 409)
    ok(mentor("delete", f"/api/courses/mine/{course}"), 409)
    ok(mentor("patch", f"/api/courses/mine/{course}", is_published=False, price=50_000))
    ok(learner("get", video))
    assert ok(learner("get", "/api/courses"))["courses"][0]["owned"] is True


def test_free_courses_and_removing(app, paystack, storage):   # noqa: F811
    mentor, learner = account(app, "mentor"), account(app, "learner")
    course, lesson = course_on_sale(mentor, storage, price=0)
    ok(learner("get", f"/api/courses/{course}/lessons/{lesson}/video"))
    ok(learner("post", f"/api/courses/{course}/pay"), 409)
    assert "Hide the course" in ok(mentor("delete", f"/api/courses/mine/{course}/lessons/{lesson}"), 409)["message"]
    add_video(mentor, storage, course, "Two")
    assert ok(mentor("delete", f"/api/courses/mine/{course}/lessons/{lesson}"))["lesson_count"] == 1
    assert len(storage) == 1
    ok(mentor("delete", f"/api/courses/mine/{course}"))
    assert storage == {} and Course.query.count() == 0


def test_suspended_mentors_sell_nothing(app, paystack, storage):   # noqa: F811
    mentor, learner = account(app, "mentor"), account(app, "learner")
    course, _ = course_on_sale(mentor, storage)
    User.query.filter_by(email="mentor@example.com").update({"suspended_at": billing_service._utcnow()})
    db.session.commit()
    assert ok(learner("get", "/api/courses"))["courses"] == []
    ok(learner("post", f"/api/courses/{course}/pay"), 404)


def test_room_for_videos(app, storage, monkeypatch):   # noqa: F811
    mentor = account(app, "mentor")
    course = ok(mentor("post", "/api/courses/mine", title="A", description="B", price=0), 201)["id"]
    big = {"title": "Big", "type": "video/mp4", "size": 1024 * MB}
    for _ in range(3):
        ok(mentor("post", f"/api/courses/mine/{course}/lessons", **big), 201)
    ok(mentor("post", f"/api/courses/mine/{course}/lessons", **big), 400)
    monkeypatch.setenv("COURSES_MAX_GB", "3")
    monkeypatch.setattr(course_service, "MAX_PER_MENTOR", 100 * 1024 * MB)
    ok(mentor("post", f"/api/courses/mine/{course}/lessons", **big), 507)


def test_when_others_are_down(app, paystack, storage, monkeypatch):   # noqa: F811
    mentor, learner = account(app, "mentor"), account(app, "learner")
    course, lesson = course_on_sale(mentor, storage)
    paystack.down = True
    ok(learner("post", f"/api/courses/{course}/pay"), 502)
    assert Payment.query.count() == 0
    paystack.down = False
    ok(learner("post", f"/api/courses/{course}/pay"))
    paystack.down = True
    hook = {"data": {"reference": paystack.last["reference"]}}
    ok(app.test_client().post("/api/billing/webhook", json=hook), 502)   # so Paystack tries again
    paystack.down = False

    def broken(_key):
        raise course_videos.ClientError({"Error": {}, "ResponseMetadata": {"HTTPStatusCode": 500}}, "HeadObject")
    monkeypatch.setattr(course_videos, "stored_size", broken)
    ok(mentor("post", f"/api/courses/mine/{course}/lessons/{lesson}/finish"), 502)
