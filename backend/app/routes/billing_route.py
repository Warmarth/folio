"""Paying for the playgrounds, and finding out whether a payment went through."""
from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.database import db
from app.models import Payment, User
from app.services import billing_service as service
from app.services.paystack_client import PaystackError

billing = Blueprint("billing", __name__)


@billing.errorhandler(PaystackError)
def paystack_failed(err):
    return jsonify({"message": str(err)}), 502


@billing.get("/playground")
@jwt_required()
def see_playground():
    user = db.session.get(User, get_jwt_identity())
    if user is None:
        return jsonify({"message": "Sign in as a learner or a mentor"}), 403
    return jsonify(service.playground(user)), 200


@billing.post("/playground")
@jwt_required()
def pay_for_playground():
    user = db.session.get(User, get_jwt_identity())
    price = service.playground(user)["price"] if user else None
    if price is None:
        return jsonify({"message": "There is nothing to pay: the playgrounds are free for you"}), 409
    return jsonify({"url": service.start(user, price)}), 200


@billing.post("/check/<payment_id>")
@jwt_required()
def check_payment(payment_id):
    """Where learners land after paying."""
    payment = Payment.query.filter_by(id=payment_id, user_id=get_jwt_identity()).first()
    if payment is None:
        return jsonify({"message": "Payment not found"}), 404
    return jsonify({"status": service.check(payment), "course_id": payment.course_id}), 200


@billing.post("/webhook")
def webhook():
    """Paystack calls this after a payment, in case the learner closed the page too early. Nothing in
    the message is believed: it only names a payment that Folio then looks up at Paystack itself. So a
    made-up message can do nothing, and there is no signature to check."""
    body = request.get_json(silent=True)
    data = body.get("data") if isinstance(body, dict) else None
    reference = data.get("reference") if isinstance(data, dict) else None
    payment = db.session.get(Payment, reference) if isinstance(reference, str) else None
    if payment:
        service.check(payment)   # an error here makes Paystack try again later
    return jsonify({"status": "ok"}), 200
