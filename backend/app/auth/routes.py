import bcrypt
from flask import request,jsonify,Blueprint
from app.database import db
from app.models import User, RoleEnum
from app.services import email_client
from app.services.password_reset_service import request_reset, reset_password
from flask_jwt_extended import create_access_token

auth = Blueprint("auth",__name__)

@auth.route("/register", methods=["POST"])
def register():
    user_data = request.get_json()

    if not user_data:
        return jsonify({
            "message": "request body is required"
        }), 400

    email = user_data.get("email")
    password = user_data.get("password")
    role = user_data.get("role")

    if not email or not password or not role:
        return jsonify({
            "message": "email, password and role are required"
        }), 400

    email = email.strip()

    if role not in ["learner", "mentor"]:
        return jsonify({
            "message": "Invalid role"
        }), 400

    already_exist = User.query.filter_by(email=email).first()

    if already_exist:
        return jsonify({
            "message": "user already exists"
        }), 409

    password_hash = bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt()
    ).decode("utf-8")

    user = User(
        email=email,
        password_hash=password_hash,
        role=RoleEnum(role)
    )

    db.session.add(user)
    db.session.commit()

    return jsonify({
        "message": f"{role} successfully created!"
    }), 201
    
    
@auth.route("/login",methods=['POST'])
def login():
    user_data = request.get_json()
    
    if not user_data:
        return jsonify({
            "message":"email and password required"
        }),400
    
    email = user_data.get('email')
    password = user_data.get('password')
    
    if not email or not password:
        return jsonify({
            "message":"email and password are required"
        }),400
        
    email = email.strip()
            
    already_exist = User.query.filter_by(email=email).first()
    
    if not already_exist:
        return jsonify({
            "message": "invalid email or password"
        }),401
        
    valid_password = bcrypt.checkpw(password.encode('utf-8'),already_exist.password_hash.encode('utf-8'))
    
    if not valid_password:
        return jsonify({
            "message": "invalid email or password"
        }),401
    # Said only to someone who knows the password
    if already_exist.suspended_at:
        return jsonify({
            "message": "This account is suspended. Contact Folio for help."
        }),403
    role = already_exist.role.value
    access_token = create_access_token(
        identity= already_exist.id
    )
    
    return jsonify({
        "message":"login successful !!",
        "access_token": access_token,
        "role": role
    }),200


@auth.route("/forgot-password", methods=["POST"])
def forgot_password():
    data = request.get_json(silent=True)
    email = data.get("email") if isinstance(data, dict) else None
    if not isinstance(email, str) or not email.strip():
        return jsonify({"message": "email is required"}), 400

    if not email_client.is_configured():
        return jsonify({"message": "Password reset is not available right now"}), 503

    request_reset(email.strip())
    return jsonify({"message": "If that email has an account, a link is on its way."}), 200


@auth.route("/reset-password", methods=["POST"])
def set_new_password():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    token, password = data.get("token"), data.get("password")
    if not isinstance(token, str) or not token or not isinstance(password, str):
        return jsonify({"message": "token and password are required"}), 400
    # bcrypt uses at most 72 bytes
    if len(password) < 8 or len(password.encode("utf-8")) > 72:
        return jsonify({"message": "Use a password of 8 to 72 characters"}), 400

    if not reset_password(token, password):
        return jsonify({"message": "This link has expired or was already used. Ask for a new one."}), 400
    return jsonify({"message": "Your password has been changed."}), 200
