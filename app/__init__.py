from flask import Flask, redirect, request, url_for

from config import config_by_name

from .extensions import csrf, db, login_manager, migrate
from .models import User
from .routes.admin import admin_bp
from .routes.auth import auth_bp
from .routes.student import student_bp
from .routes.teacher import teacher_bp
from .routes.eva import eva_bp
from .services.seed import seed_demo_data
from .services.eva_service import prewarm_history_compressor
from .utils.display import register_display_filters


def create_app(config_name=None):
    app = Flask(__name__)
    app.config.from_object(config_by_name.get(config_name or "default"))

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    register_display_filters(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(eva_bp)

    if not app.config.get("TESTING"):
        prewarm_history_compressor()

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.route("/")
    def index():
        return redirect(url_for("auth.login"))

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'self'; "
            "object-src 'none'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self'; "
            "connect-src 'self'",
        )
        if request.is_secure and app.config.get("ENABLE_HSTS", True):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    @app.cli.command("seed-demo")
    def seed_demo_command():
        seed_demo_data()
        print("Demo accounts seeded.")

    return app
