
"""
AutoDesk - System routes
========================

Health and readiness endpoints.

The application uses browser-based ONNX DistilBERT for ticket
classification. The backend may use a keyword fallback when the
PyTorch checkpoint is intentionally not loaded.
"""

from __future__ import annotations

import logging
import os
import platform
import sys
import time
from datetime import datetime, timezone

from flask import Blueprint
from sqlalchemy import text

from app.extensions import db
from app.models.ticket import CATEGORIES, PRIORITIES, STATUSES
from app.services.routing_engine import TEAM_DESCRIPTIONS, load_routing_table
from app.services.sla_service import sla_config
from app.utils.responses import error_response, success_response

logger = logging.getLogger(__name__)

bp = Blueprint("system", __name__, url_prefix="/api")

_STARTED_AT = time.time()


@bp.get("/health")
def health():
    """Liveness probe."""
    return success_response(
        {
            "status": "ok",
            "service": "autodesk-api",
            "version": "1.0.0",
            "uptime_seconds": round(time.time() - _STARTED_AT, 1),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
        message="AutoDesk API is running.",
    )


@bp.get("/health/ready")
def ready():
    """
    Readiness probe.

    Checks PostgreSQL and reports both inference environments.
    Browser ONNX inference is the primary classification engine.
    """

    checks = {}
    database_ok = True

    # Database connectivity
    try:
        db.session.execute(text("SELECT 1"))
        checks["database"] = "ok"

    except Exception as exc:
        database_ok = False
        checks["database"] = f"error: {type(exc).__name__}"
        logger.error("Readiness check: database unreachable (%s)", exc)
        db.session.rollback()

    # Backend classifier status
    skip_model = os.getenv("ML_SKIP_MODEL_LOAD", "").lower() in {
        "1", "true", "yes", "on"
    }

    if skip_model:
        backend_ml_engine = "keyword-fallback"
        backend_ml_ready = "skipped"

    else:
        try:
            from app.ml import predictor

            classifier = predictor.get_classifier()

            if classifier is None:
                classifier = predictor.load_model()

            backend_ml_engine = (
                "distilbert" if classifier.is_ready else "keyword-fallback"
            )

            backend_ml_ready = (
                "ok" if classifier.is_ready else "degraded"
            )

        except Exception as exc:
            backend_ml_engine = "unavailable"
            backend_ml_ready = "error"
            logger.error("Backend ML readiness check failed (%s)", exc)

    checks["backend_ml_engine"] = backend_ml_engine
    checks["backend_ml_ready"] = backend_ml_ready

    # Backward-compatible field used by existing health checks.
    checks["ml_engine"] = backend_ml_engine

    # Browser-based classifier configuration
    checks["browser_ml_engine"] = "distilbert-onnx-int8"
    checks["browser_ml_model"] = "autodesk-ticket-classifier-onnx-int8"
    checks["browser_ml_runtime"] = "transformers.js-onnxruntime-web"
    checks["browser_ml_execution"] = "wasm"
    checks["browser_ml_enabled"] = "true"

    # Overall readiness depends on the database,
    # not on whether the unused PyTorch checkpoint is loaded.
    payload = {
        "readiness": "ready" if database_ok else "degraded",
        "checks": checks,
        "runtime": {
            "python": sys.version.split()[0],
            "platform": platform.system(),
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if database_ok:
        return success_response(
            payload,
            message=(
                "Database reachable; browser-based ONNX "
                "classification is configured."
            ),
        )

    return error_response(
        "The database is not reachable.",
        error="database_unavailable",
        status=503,
        **payload,
    )


@bp.get("/meta")
def meta():
    """Public application metadata."""

    routing_table = load_routing_table()
    sla = sla_config()

    return success_response(
        {
            "categories": list(CATEGORIES),
            "priorities": list(PRIORITIES),
            "statuses": list(STATUSES),
            "routing_table": routing_table,
            "teams": [
                {
                    "name": team,
                    "description": TEAM_DESCRIPTIONS.get(team, ""),
                }
                for team in sorted(set(routing_table.values()))
            ],
            "ticket_status_flow": [
                "Open",
                "In Progress",
                "Resolved",
            ],
            "sla_hours": sla["hours"],
            "sla_near_threshold": sla["near_threshold"],
        },
        message="Metadata loaded.",
    )
