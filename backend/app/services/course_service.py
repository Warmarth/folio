"""Mentors' video courses: making them, finding them, and who may watch."""
import logging
import os
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import func

from app.database import db
from app.models import Course, CourseLesson, MentorPayout, Payment, User, _iso_utc
from app.services import billing_service, paystack_client
from app.services.admin_service import GuessLimit
from app.storage import course_videos as videos

GB = 1024 ** 3
MAX_VIDEO, MAX_PER_MENTOR = 1 * GB, 3 * GB
MIN_PRICE, MAX_PRICE = 500, 1_000_000
MAX_LESSONS = 100

# Looking up whose account a number is must not become a way to look up strangers.
name_checks = GuessLimit(limit=10, window=15 * 60)
_banks = {"at": 0, "list": []}


class Problem(Exception):
    """Something the person can read and fix."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _text(value, name, limit):
    if not isinstance(value, str) or not value.strip():
        raise Problem(f"Write a {name}")
    if len(value.strip()) > limit:
        raise Problem(f"Keep the {name} under {limit:,} characters")
    return value.strip()


def _max_total():
    try:
        return float(os.getenv("COURSES_MAX_GB", "")) * GB
    except ValueError:
        return 9 * GB   # R2 gives 10 GB for free, and profile photos need a little


# --- Reading ---------------------------------------------------------------------------------

def _mentor_name(course):
    return course.mentor.profile.name if course.mentor and course.mentor.profile else None


def _summary(course, lessons):
    return {
        "id": course.id,
        "title": course.title,
        "description": course.description,
        "price": course.price,
        "mentor_name": _mentor_name(course),
        "lesson_count": lessons,
    }


def _ready_lessons(course_ids):
    return dict(db.session.query(CourseLesson.course_id, func.count(CourseLesson.id))
                .filter(CourseLesson.course_id.in_(course_ids), CourseLesson.uploaded_at.isnot(None))
                .group_by(CourseLesson.course_id).all())


def _on_sale():
    return Course.query.join(User, Course.mentor_id == User.id).filter(
        Course.is_published.is_(True), User.suspended_at.is_(None))


def shop(user):
    """Every course on sale, and the ones this person bought even if they are hidden now."""
    bought = {row[0] for row in db.session.query(Payment.course_id).filter(
        Payment.user_id == user.id, Payment.course_id.isnot(None), Payment.paid_at.isnot(None))}
    found = {c.id: c for c in _on_sale().order_by(Course.created_at.desc()).limit(200)}
    found.update({c.id: c for c in Course.query.filter(Course.id.in_(bought - found.keys()))})
    lessons = _ready_lessons(found)
    return [{**_summary(c, lessons.get(c.id, 0)), "owned": c.id in bought}
            for c in found.values() if lessons.get(c.id)]


def _visible(course_id, user):
    """(course, may they watch it)"""
    course = db.session.get(Course, course_id)
    if course is not None:
        if course.mentor_id == user.id or billing_service.owns(user.id, course.id):
            return course, True
        if _on_sale().filter(Course.id == course.id).first():
            return course, course.price == 0
    raise Problem("Course not found", 404)


def for_learner(course_id, user):
    course, can_watch = _visible(course_id, user)
    ready = [{"id": row.id, "title": row.title} for row in course.lessons if row.uploaded_at]
    return {**_summary(course, len(ready)), "owned": can_watch, "lessons": ready}


def watch(course_id, lesson_id, user):
    course, can_watch = _visible(course_id, user)
    if not can_watch:
        raise Problem("Buy this course to watch it", 402)
    lesson = next((row for row in course.lessons if row.id == lesson_id and row.uploaded_at), None)
    if lesson is None:
        raise Problem("Lesson not found", 404)
    return videos.watch_link(lesson.video_key)


def pay(course_id, user):
    """Returns Paystack's page, or None if it turns out to be theirs already."""
    course, can_watch = _visible(course_id, user)
    if can_watch:
        raise Problem("You can already watch this course", 409)
    payout = db.session.get(MentorPayout, course.mentor_id)
    if payout is None or not paystack_client.is_configured():
        raise Problem("This course cannot be bought right now", 503)
    return billing_service.start(user, course.price, course, payout.subaccount)


# --- The mentor's side -----------------------------------------------------------------------

def _mine(course_id, mentor):
    course = Course.query.filter_by(id=course_id, mentor_id=mentor.id).first()
    if course is None:
        raise Problem("Course not found", 404)
    return course


def _for_mentor(course):
    sales = Payment.query.filter(Payment.course_id == course.id, Payment.paid_at.isnot(None))
    count, earned = sales.with_entities(
        func.count(Payment.id), func.coalesce(func.sum(Payment.amount * (100 - Payment.cut)), 0)).one()
    return {
        **_summary(course, len(course.lessons)),
        "is_published": course.is_published,
        "sales": count,
        "earned": float(earned) / 100,
        "lessons": [{"id": row.id, "title": row.title, "size": row.size, "uploaded_at": _iso_utc(row.uploaded_at)}
                    for row in course.lessons],
    }


def mine(mentor):
    payout = db.session.get(MentorPayout, mentor.id)
    return {
        "courses": [_for_mentor(c) for c in
                    Course.query.filter_by(mentor_id=mentor.id).order_by(Course.created_at.desc())],
        "payout": payout and {"bank_name": payout.bank_name, "account_name": payout.account_name,
                              "last_digits": payout.last_digits},
        "cut": billing_service.settings().course_cut,
        "videos_ready": videos.is_configured(),
        "payments_ready": paystack_client.is_configured(),
    }


def one_of_mine(course_id, mentor):
    return _for_mentor(_mine(course_id, mentor))


def save(data, mentor, course_id=None):
    """Makes a course, or changes the parts that were sent."""
    course = _mine(course_id, mentor) if course_id else Course(mentor_id=mentor.id, is_published=False)
    if "title" in data or not course_id:
        course.title = _text(data.get("title"), "title", 200)
    if "description" in data or not course_id:
        course.description = _text(data.get("description"), "description", 5000)
    if "price" in data or not course_id:
        price = data.get("price")
        if price != 0 and not billing_service.is_whole(price, MIN_PRICE, MAX_PRICE) or isinstance(price, bool):
            raise Problem(f"The price must be 0, or a whole number from {MIN_PRICE:,} to {MAX_PRICE:,} naira")
        course.price = price
    if "is_published" in data:
        if not isinstance(data["is_published"], bool):
            raise Problem("is_published must be true or false")
        course.is_published = data["is_published"]
    if course.is_published:
        if not any(row.uploaded_at for row in course.lessons):
            raise Problem("Add at least one video before you publish")
        if course.price and db.session.get(MentorPayout, mentor.id) is None:
            raise Problem("Add the bank account you want to be paid into before you sell a course")
    db.session.add(course)
    db.session.commit()
    return _for_mentor(course)


def _delete_video(key):
    try:
        videos.delete(key)
    except videos.StorageError as err:   # the course is right either way; only the file is left behind
        logging.error("course video %s was not deleted: %s", key, err)


def delete(course_id, mentor):
    course = _mine(course_id, mentor)
    if Payment.query.filter_by(course_id=course.id).first():
        raise Problem("Learners have paid, or started to pay, for this course. Hide it instead.", 409)
    keys = [row.video_key for row in course.lessons]
    db.session.delete(course)
    db.session.commit()
    for key in keys:
        _delete_video(key)


def add_lesson(course_id, data, mentor):
    """Returns the lesson, and a link that the browser sends the video to."""
    course = _mine(course_id, mentor)
    title, kind, size = _text(data.get("title"), "lesson title", 200), data.get("type"), data.get("size")
    if not videos.is_configured():
        raise Problem("Video storage is not set up yet", 503)
    if kind not in videos.VIDEO_TYPES:
        raise Problem("Choose an MP4 or WebM video")
    if not billing_service.is_whole(size, 1, MAX_VIDEO):
        raise Problem("A video can be up to 1 GB")
    if len(course.lessons) >= MAX_LESSONS:
        raise Problem(f"A course can have up to {MAX_LESSONS} lessons")
    used = db.session.query(func.coalesce(func.sum(CourseLesson.size), 0))
    if used.join(Course).filter(Course.mentor_id == mentor.id).scalar() + size > MAX_PER_MENTOR:
        raise Problem("Your videos would pass 3 GB in total. Remove one, or make this one smaller.")
    if used.scalar() + size > _max_total():
        logging.error("course videos: the storage limit is reached (COURSES_MAX_GB)")
        raise Problem("Folio has no room for more videos right now. Contact Folio for help.", 507)
    lesson = CourseLesson(course=course, title=title, size=size,
                          video_key=f"courses/{course.id}/{uuid.uuid4()}.{videos.VIDEO_TYPES[kind]}")
    db.session.add(lesson)
    db.session.commit()
    return {"id": lesson.id, "upload_url": videos.upload_link(lesson.video_key, kind, size)}


def _lesson(course_id, lesson_id, mentor):
    lesson = CourseLesson.query.filter_by(id=lesson_id, course_id=_mine(course_id, mentor).id).first()
    if lesson is None:
        raise Problem("Lesson not found", 404)
    return lesson


def finish_lesson(course_id, lesson_id, mentor):
    """Called once the browser has sent the video. Makes sure that it is really there."""
    lesson = _lesson(course_id, lesson_id, mentor)
    if videos.stored_size(lesson.video_key) != lesson.size:
        raise Problem("The video did not arrive completely. Remove it and try again.", 409)
    lesson.uploaded_at = datetime.now(timezone.utc)
    db.session.commit()
    return _for_mentor(lesson.course)


def delete_lesson(course_id, lesson_id, mentor):
    lesson = _lesson(course_id, lesson_id, mentor)
    course = lesson.course
    if lesson.uploaded_at:
        if Payment.query.filter_by(course_id=course.id).first():
            raise Problem("Learners have paid, or started to pay, for this lesson, so it has to stay.", 409)
        if course.is_published and sum(1 for row in course.lessons if row.uploaded_at) == 1:
            raise Problem("This is the only lesson. Hide the course before you remove it.", 409)
    key = lesson.video_key
    course.lessons.remove(lesson)
    db.session.commit()
    _delete_video(key)
    return _for_mentor(course)


# --- Where the mentor is paid ----------------------------------------------------------------

def banks():
    if not _banks["list"] or time.monotonic() - _banks["at"] > 24 * 3600:
        _banks.update(list=paystack_client.banks(), at=time.monotonic())
    return _banks["list"]


def _account(data):
    bank = next((b for b in banks() if b["code"] == data.get("bank_code")), None)
    number = data.get("account_number")
    if bank is None:
        raise Problem("Choose your bank")
    if not isinstance(number, str) or not (number.isascii() and number.isdigit() and len(number) == 10):
        raise Problem("An account number has 10 digits")
    return bank, number


def account_name(data, mentor):
    """Whose account it is, so that the mentor can check it before saving."""
    bank, number = _account(data)
    if not name_checks.allow(mentor.id):
        raise Problem("Too many tries. Wait 15 minutes.", 429)
    try:
        return paystack_client.account_name(bank["code"], number)
    except paystack_client.PaystackError as err:
        if err.status in (400, 404, 422):
            raise Problem("No account with that number at that bank. Check both.")
        raise


def save_payout(data, mentor):
    name = account_name(data, mentor)
    bank, number = _account(data)
    payout = db.session.get(MentorPayout, mentor.id) or MentorPayout(user_id=mentor.id)
    payout.subaccount = paystack_client.save_subaccount(
        payout.subaccount, name, bank["code"], number, billing_service.settings().course_cut)
    payout.bank_name, payout.account_name, payout.last_digits = bank["name"], name[:200], number[-4:]
    db.session.add(payout)
    db.session.commit()
    logging.warning("mentor %s changed their payout account", mentor.id)
