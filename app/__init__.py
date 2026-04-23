import os
from logging.config import dictConfig

from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, url_for
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix

from app.extensions import cache, db, jwt, migrate
from app.services.alert_worker import start_background_alert_worker
from app.services.notifications import unread_notification_count

# Import routes
from app.routes.ai_routes import ai_bp
from app.routes.main_routes import main_bp
from app.routes.portfolio_routes import portfolio_bp

load_dotenv()

DEFAULT_DATABASE_URL = "postgresql+psycopg://ai_analyst:change_me_now@db:5432/ai_analyst"
PLACEHOLDER_VALUES = {
    "",
    "CHANGE_THIS_TO_A_RANDOM_VALUE",
    "<CHANGE_THIS_TO_A_LONG_RANDOM_SECRET>",
    "<CHANGE_THIS_TO_A_LONG_RANDOM_JWT_SECRET>",
    "change_me_now",
}


def normalize_database_url(database_url):
    if not database_url:
        return DEFAULT_DATABASE_URL
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgresql://") and "+psycopg" not in database_url:
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return database_url


def validate_database_url(database_url):
    if database_url.startswith("sqlite:") and database_url != "sqlite:///:memory:":
        raise RuntimeError(
            "Persistent SQLite is no longer supported. Use PostgreSQL via DATABASE_URL, "
            "or keep SQLite only for tests with sqlite:///:memory:."
        )


def _bool_env(name, default=False):
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _app_env():
    return (os.getenv("APP_ENV") or os.getenv("FLASK_ENV") or "production").strip().lower()


def _is_production():
    return _app_env() == "production"


def _configure_logging():
    dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "standard": {
                "format": "[%(asctime)s] %(levelname)s in %(module)s: %(message)s",
            }
        },
        "handlers": {
            "default": {
                "class": "logging.StreamHandler",
                "formatter": "standard",
            }
        },
        "root": {
            "level": os.getenv("LOG_LEVEL", "INFO").upper(),
            "handlers": ["default"],
        },
    })


def _validate_runtime_config(app):
    database_url = app.config["SQLALCHEMY_DATABASE_URI"]
    errors = []
    warnings = []

    if _is_production():
        if app.config["SECRET_KEY"] in PLACEHOLDER_VALUES:
            errors.append("SECRET_KEY must be set to a long random value in production.")
        if app.config["JWT_SECRET_KEY"] in PLACEHOLDER_VALUES:
            errors.append("JWT_SECRET_KEY must be set to a long random value in production.")
        if database_url == DEFAULT_DATABASE_URL or "change_me_now" in database_url:
            errors.append("DATABASE_URL still appears to use placeholder PostgreSQL credentials.")

    llm_provider = (os.getenv("LLM_PROVIDER") or "gemini").strip().lower()
    gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    alpha_key = (os.getenv("ALPHA_VANTAGE_API_KEY") or "").strip()
    if llm_provider == "gemini" and (not gemini_key or gemini_key.startswith("<")):
        warnings.append("GEMINI_API_KEY is missing, so AI responses will fall back.")
    if not alpha_key or alpha_key.startswith("<"):
        warnings.append("ALPHA_VANTAGE_API_KEY is missing, so market data will rely on fallback providers and cache.")

    if errors:
        raise RuntimeError("Production configuration invalid:\n- " + "\n- ".join(errors))

    for warning in warnings:
        app.logger.warning(warning)


def create_app():
    _configure_logging()
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    is_production = _is_production()

    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "CHANGE_THIS_TO_A_RANDOM_VALUE")
    app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", app.config["SECRET_KEY"])
    app.config["JWT_TOKEN_LOCATION"] = ["headers", "cookies"]
    app.config["JWT_COOKIE_CSRF_PROTECT"] = False
    app.config["JWT_COOKIE_SECURE"] = is_production
    app.config["JWT_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = is_production
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PREFERRED_URL_SCHEME"] = "https" if is_production else "http"
    app.config["PROPAGATE_EXCEPTIONS"] = not is_production
    app.config["SQLALCHEMY_DATABASE_URI"] = normalize_database_url(
        os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
    )
    validate_database_url(app.config["SQLALCHEMY_DATABASE_URI"])
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    _validate_runtime_config(app)

    db.init_app(app)
    cache.init_app(app)
    jwt.init_app(app)
    migrate.init_app(app, db)

    if _bool_env("USE_PROXY_FIX", default=is_production):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)  # type: ignore[assignment]

    @jwt.unauthorized_loader
    def handle_missing_token(reason):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication required", "details": reason}), 401
        return redirect(url_for("ai.login"))

    @jwt.invalid_token_loader
    def handle_invalid_token(reason):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Invalid token", "details": reason}), 401
        return redirect(url_for("ai.login"))

    @jwt.expired_token_loader
    def handle_expired_token(jwt_header, jwt_payload):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Token expired"}), 401
        return redirect(url_for("ai.login"))

    @app.context_processor
    def inject_auth_state():
        try:
            verify_jwt_in_request(optional=True)
            current_user = get_jwt_identity()
        except Exception:
            current_user = None
        return {
            "current_user": current_user,
            "is_logged_in": current_user is not None,
            "unread_notifications": unread_notification_count(current_user) if current_user else 0,
        }

    @app.get("/health/live")
    def health_live():
        return jsonify({"ok": True, "status": "live", "environment": _app_env()})

    @app.get("/health/ready")
    def health_ready():
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify({"ok": True, "status": "ready"})
        except Exception as exc:
            app.logger.exception("Readiness check failed")
            return jsonify({"ok": False, "status": "degraded", "error": str(exc)}), 503

    app.register_blueprint(main_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(portfolio_bp)

    start_background_alert_worker(app)

    return app
