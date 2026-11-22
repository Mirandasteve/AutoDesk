
"""
AutoDesk - Application configuration
====================================

Every setting is read from the environment (.env in backend/) so that
secrets never live in source control.

Configuration is grouped into four classes:

BaseConfig
    Shared by every environment.
DevelopmentConfig
    Local development settings.
TestingConfig
    Isolated test database settings.
ProductionConfig
    Production deployment settings.

The active config is chosen by get_config() and bound to the Flask app
by the application factory in backend/app/__init__.py.
"""

from __future__ import annotations

import os
from datetime import timedelta
from typing import Any, Dict, List

from dotenv import load_dotenv
from sqlalchemy.engine import make_url


# Load backend/.env once, at import time.
_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(_ENV_PATH, override=False)


def _as_bool(value: str | None, default: bool = False) -> bool:
    """Parse a permissive truthy string into a bool."""
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _as_int(value: str | None, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_float(value: str | None, default: float) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_list(value: str | None, default: List[str]) -> List[str]:
    if not value:
        return list(default)
    return [item.strip() for item in str(value).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Base configuration
# ---------------------------------------------------------------------------

class BaseConfig:
    """Settings shared by all environments."""

    # --- Flask core -------------------------------------------------------
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-flask-secret")
    JSON_SORT_KEYS = False

    # --- Database ---------------------------------------------------------
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://postgres:postgres@localhost:5432/autodesk_db"
    )

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_size": 10,
        "max_overflow": 20,
        "pool_recycle": 1800,
    }

    # --- JWT --------------------------------------------------------------
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-only-jwt-secret")

    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=_as_int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES_MINUTES"), 480)
    )

    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"

    JWT_DECODE_LEEWAY = _as_int(os.getenv("JWT_DECODE_LEEWAY"), 10)

    # --- CORS -------------------------------------------------------------
    CORS_ORIGINS = _as_list(
        os.getenv("CORS_ORIGINS"),
        ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # --- Flask-Mail -------------------------------------------------------
    MAIL_ENABLED = _as_bool(os.getenv("MAIL_ENABLED"), False)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = _as_int(os.getenv("MAIL_PORT"), 587)
    MAIL_USE_TLS = _as_bool(os.getenv("MAIL_USE_TLS"), True)
    MAIL_USE_SSL = _as_bool(os.getenv("MAIL_USE_SSL"), False)

    MAIL_USERNAME = os.getenv("MAIL_USERNAME")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD")

    MAIL_DEFAULT_SENDER = os.getenv(
        "MAIL_DEFAULT_SENDER",
        "AutoDesk IT Helpdesk <no-reply@autodesk.local>"
    )

    MAIL_ADMIN_RECIPIENTS = _as_list(
        os.getenv("MAIL_ADMIN_RECIPIENTS"), []
    )

    MAIL_FAIL_SILENTLY = True

    # --- Machine Learning -------------------------------------------------
    ML_MODEL_PATH = os.getenv("ML_MODEL_PATH", "app/ml/saved_model")
    ML_MAX_LENGTH = _as_int(os.getenv("ML_MAX_LENGTH"), 256)

    ML_ALLOW_FALLBACK = _as_bool(
        os.getenv("ML_ALLOW_FALLBACK"), True
    )

    ML_LABELS_PATH = os.getenv(
        "ML_LABELS_PATH",
        "app/ml/label_mappings.json"
    )

    # --- SLA --------------------------------------------------------------
    SLA_HOURS: Dict[str, int] = {
        "Low": _as_int(os.getenv("SLA_LOW_HOURS"), 24),
        "Medium": _as_int(os.getenv("SLA_MEDIUM_HOURS"), 8),
        "High": _as_int(os.getenv("SLA_HIGH_HOURS"), 4),
        "Critical": _as_int(os.getenv("SLA_CRITICAL_HOURS"), 2),
    }

    SLA_NEAR_THRESHOLD = _as_float(
        os.getenv("SLA_NEAR_THRESHOLD"), 0.8
    )

    # --- Validation limits -----------------------------------------------
    NAME_MAX_LENGTH = 120
    EMAIL_MAX_LENGTH = 255
    PASSWORD_MIN_LENGTH = 8
    PASSWORD_MAX_LENGTH = 128
    TICKET_TITLE_MAX_LENGTH = 200
    TICKET_DESCRIPTION_MAX_LENGTH = 5000
    RESOLUTION_NOTES_MAX_LENGTH = 5000

    # --- Pagination -------------------------------------------------------
    DEFAULT_PAGE_SIZE = 20
    MAX_PAGE_SIZE = 100

    # --- Seed credentials -------------------------------------------------
    SEED_ADMIN_EMAIL = os.getenv(
        "SEED_ADMIN_EMAIL",
        "admin@autodesk.local"
    )

    SEED_ADMIN_PASSWORD = os.getenv(
        "SEED_ADMIN_PASSWORD",
        "Admin@123"
    )

    SEED_DEFAULT_PASSWORD = os.getenv(
        "SEED_DEFAULT_PASSWORD",
        "Employee@123"
    )

    # --- Registration policy ---------------------------------------------
    ALLOW_SELF_REGISTER_ROLE = _as_bool(
        os.getenv("ALLOW_SELF_REGISTER_ROLE"), False
    )

    @classmethod
    def as_dict(cls) -> Dict[str, Any]:
        return {
            key: getattr(cls, key)
            for key in dir(cls)
            if key.isupper() and not key.startswith("_")
        }


# ---------------------------------------------------------------------------
# Development configuration
# ---------------------------------------------------------------------------

class DevelopmentConfig(BaseConfig):
    DEBUG = True
    TESTING = False


# ---------------------------------------------------------------------------
# Testing configuration
# ---------------------------------------------------------------------------

class TestingConfig(BaseConfig):
    DEBUG = False
    TESTING = True
    WTF_CSRF_ENABLED = False

    # This is assigned and validated by get_config().
    # Tests cannot use the normal DATABASE_URL setting.
    SQLALCHEMY_DATABASE_URI = None

    MAIL_ENABLED = False
    ML_ALLOW_FALLBACK = True

    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 5,
    }


# ---------------------------------------------------------------------------
# Production configuration
# ---------------------------------------------------------------------------

class ProductionConfig(BaseConfig):
    DEBUG = False
    TESTING = False

    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True


# ---------------------------------------------------------------------------
# Configuration selection
# ---------------------------------------------------------------------------

_CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}


def get_config(name: str | None = None) -> type[BaseConfig]:
    """
    Return the configuration class for the requested environment.

    Testing is strictly restricted to the local autodesk_test_db database.
    """

    key = (
        name or os.getenv("FLASK_ENV") or "development"
    ).strip().lower()

    config_class = _CONFIG_MAP.get(key, DevelopmentConfig)

    if key == "testing":
        test_database_url = os.getenv("TEST_DATABASE_URL")

        if not test_database_url:
            raise RuntimeError(
                "TEST_DATABASE_URL is missing. "
                "Set it to the local autodesk_test_db database before "
                "running tests."
            )

        try:
            parsed_url = make_url(test_database_url)
        except Exception as exc:
            raise RuntimeError(
                "TEST_DATABASE_URL is not a valid database URL."
            ) from exc

        if (
            parsed_url.host not in ("localhost", "127.0.0.1")
            or parsed_url.database != "autodesk_test_db"
        ):
            raise RuntimeError(
                "Unsafe test database configuration. "
                "Tests are allowed to connect only to localhost/"
                "autodesk_test_db."
            )

        TestingConfig.SQLALCHEMY_DATABASE_URI = test_database_url

    return config_class


# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

DEFAULT_ADMIN_EMAIL = BaseConfig.SEED_ADMIN_EMAIL
