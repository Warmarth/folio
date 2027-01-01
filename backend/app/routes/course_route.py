"""Video courses, under /api/courses. Learners find, buy and watch; mentors make and sell."""
from functools import wraps

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

from app.database import db
from app.models import RoleEnum, User
from app.services import course_service as service
from app.services.paystack_client import PaystackError
from app.storage.course_videos import StorageError

courses = Blueprint("courses", __name__)


def signed_in(role=None):
    """Gives the view the person who is asking, once their role is right."""
    def wrap(view):
        @wraps(view)
        def checked(*args, **kwargs):
            verify_jwt_in_request()
            user = db.session.get(User, get_jwt_identity())
            if user is None or (role and user.role != role):
                return jsonify({"message": f"Only a {role.value if role else 'learner or mentor'} can do this"}), 403
            return view(user, *args, **kwargs)
        return checked
    return wrap


as_mentor, as_learner = signed_in(RoleEnum.mentor), signed_in(RoleEnum.learner)


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@courses.errorhandler(service.Problem)
def problem(err):
    db.session.rollback()
    return jsonify({"message": str(err)}), err.status


@courses.errorhandler(PaystackError)
def paystack_failed(err):
    db.session.rollback()
    return jsonify({"message": str(err)}), 502


for _error in StorageError:
    @courses.errorhandler(_error)
    def storage_failed(err):
        db.session.rollback()
        service.logging.error("course videos: %s", err)
        return jsonify({"message": "Could not reach the video storage. Try again in a minute."}), 502


# --- Learners ---

@courses.get("")
@signed_in()
def shop(user):
    return jsonify({"courses": service.shop(user)}), 200


@courses.get("/<course_id>")
@signed_in()
def one(user, course_id):
    return jsonify(service.for_learner(course_id, user)), 200


@courses.post("/<course_id>/pay")
@as_learner
def pay(user, course_id):
    return jsonify({"url": service.pay(course_id, user)}), 200


@courses.get("/<course_id>/lessons/<lesson_id>/video")
@signed_in()
def watch(user, course_id, lesson_id):
    return jsonify({"url": service.watch(course_id, lesson_id, user)}), 200


# --- Mentors ---

@courses.get("/mine")
@as_mentor
def mine(user):
    return jsonify(service.mine(user)), 200


@courses.post("/mine")
@as_mentor
def create(user):
    return jsonify(service.save(body(), user)), 201


@courses.get("/mine/<course_id>")
@as_mentor
def one_of_mine(user, course_id):
    return jsonify(service.one_of_mine(course_id, user)), 200


@courses.patch("/mine/<course_id>")
@as_mentor
def change(user, course_id):
    return jsonify(service.save(body(), user, course_id)), 200


@courses.delete("/mine/<course_id>")
@as_mentor
def delete(user, course_id):
    service.delete(course_id, user)
    return jsonify({"message": "Deleted"}), 200


@courses.post("/mine/<course_id>/lessons")
@as_mentor
def add_lesson(user, course_id):
    return jsonify(service.add_lesson(course_id, body(), user)), 201


@courses.post("/mine/<course_id>/lessons/<lesson_id>/finish")
@as_mentor
def finish_lesson(user, course_id, lesson_id):
    return jsonify(service.finish_lesson(course_id, lesson_id, user)), 200


@courses.delete("/mine/<course_id>/lessons/<lesson_id>")
@as_mentor
def delete_lesson(user, course_id, lesson_id):
    return jsonify(service.delete_lesson(course_id, lesson_id, user)), 200


@courses.get("/banks")
@as_mentor
def banks(_user):
    return jsonify({"banks": service.banks()}), 200


@courses.post("/payout/name")
@as_mentor
def payout_name(user):
    return jsonify({"account_name": service.account_name(body(), user)}), 200


@courses.put("/payout")
@as_mentor
def save_payout(user):
    service.save_payout(body(), user)
    return jsonify(service.mine(user)), 200
