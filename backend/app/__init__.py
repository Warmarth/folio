import logging
import os
from flask import Flask, jsonify
from sqlalchemy.exc import DataError
from app.database import add_new_columns, db, database_uri, engine_options, use_utc
from app.routes.users_route import api
from app.auth.routes import auth
from app.routes.exercise_route import exercise
from app.routes.submit_route import submitted
from app.routes.mentor_learner_route import mentor_learner_bp
from app.routes.run_routes import run_bp
from app.routes.task_routes import tasks
from app.routes.admin_route import admin
from app.routes.billing_route import billing
from app.routes.course_route import courses
from app.models import User
from flask_jwt_extended import JWTManager
from flask_cors import CORS
from datetime import timedelta
from app.keep import start_keep_alive
from app.services import old_secrets

def create_app(config_name='development'):
    app = Flask(__name__,instance_relative_config=True)
    uri = database_uri()
    app.config['SQLALCHEMY_DATABASE_URI'] = uri
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = engine_options(uri)
    if uri.startswith("sqlite") and os.getenv("RENDER"):
        logging.warning("DATABASE_URL is not set: Render deletes the local database on every restart and deploy")
    app.config['MAX_CONTENT_LENGTH'] = 3 * 1024 * 1024   # a 2 MB picture is the biggest thing anyone sends
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['JSON_SORT_KEYS'] = False
    app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')
    app.config['JWT_SECRET_KEY'] =  os.getenv('JWT_SECRET_KEY')
    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(minutes=59)
    app.config["JWT_REFRESH_TOKEN_EXPIRES"] = timedelta(days=30)
    
    jwt = JWTManager(app)

    def account(token):
        """(when it was suspended, its session), or None: admins are checked in admin_route."""
        return db.session.query(User.suspended_at, User.session).filter(User.id == token["sub"]).first()

    # A suspended account is out at once, and so is every sign-in from before a new password.
    @jwt.token_in_blocklist_loader
    def is_over(_header, token):
        found = account(token)
        return found is not None and (found.suspended_at is not None or found.session != token.get("session", 0))

    @jwt.revoked_token_loader
    def over(_header, token):
        found = account(token)
        message = ("This account is suspended. Contact Folio for help." if found and found.suspended_at
                   else "Your password was changed. Sign in again.")
        return jsonify({"msg": message, "message": message}), 401
    
    CORS(
    app,
    resources={
        r"/*": {
            "origins": [
                "http://localhost:3000",
                "http://127.0.0.1:3000",
                
                "https://folio-frontend-chi.vercel.app"
            ]
            
        }
    },
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    supports_credentials=True
)

    
    db.init_app(app)
    app.register_blueprint(auth,url_prefix='/auth')
    app.register_blueprint(api,url_prefix='/api')
    app.register_blueprint(exercise,url_prefix='/api/exercises')
    app.register_blueprint(submitted,url_prefix='/api/submit')
    app.register_blueprint(mentor_learner_bp, url_prefix='/api/mentor')
    app.register_blueprint(run_bp)
    app.register_blueprint(tasks)
    app.register_blueprint(admin, url_prefix='/api/admin')
    app.register_blueprint(billing, url_prefix='/api/billing')
    app.register_blueprint(courses, url_prefix='/api/courses')

    # For uptime checks. It leaves the database alone so that it can still sleep.
    @app.get('/health')
    def health():
        return jsonify({"status": "ok"}), 200

    # Postgres refuses text that is longer than its column; SQLite does not.
    @app.errorhandler(DataError)
    def value_refused(_error):
        db.session.rollback()
        message = "One of the values is too long or not valid"
        return jsonify({"message": message, "error": message}), 400
    
    @app.errorhandler(413)
    def too_large(_error):
        message = "That is too large to send"
        return jsonify({"message": message, "error": message}), 413

    @app.after_request
    def protect(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    old_secrets.warn()
    start_keep_alive()
    
    with app.app_context():
        use_utc(db.engine)
        db.create_all()
        add_new_columns()
    return app