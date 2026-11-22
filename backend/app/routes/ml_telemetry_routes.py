
"""Authenticated API for browser ML telemetry."""

from uuid import UUID

from flask import Blueprint, request
from sqlalchemy import select

from app.extensions import db
from app.models.ml_telemetry import (
    MLTtelemetryEvent,
    ML_CATEGORIES,
    ML_EVENT_TYPES,
)
from app.utils.decorators import current_user_or_none, role_required
from app.utils.responses import error_response, success_response


bp = Blueprint(
    "ml_telemetry",
    __name__,
    url_prefix="/api/ml-telemetry",
)

MAX_BATCH_SIZE = 50

DEFAULT_MODEL = "autodesk-ticket-classifier-onnx-int8"
DEFAULT_RUNTIME = "transformers.js-onnxruntime-web"
DEFAULT_PROVIDER = "wasm"


def _optional_string(value, field, max_length):
    """Validate and normalize an optional string."""
    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string.")

    value = value.strip()

    if len(value) > max_length:
        raise ValueError(f"{field} must not exceed {max_length} characters.")

    return value or None


def _optional_number(value, field, minimum=0, maximum=None):
    """Validate an optional finite numeric value."""
    if value is None:
        return None

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number.")

    number = float(value)

    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{field} must be finite.")

    if number < minimum:
        raise ValueError(f"{field} must be at least {minimum}.")

    if maximum is not None and number > maximum:
        raise ValueError(f"{field} must not exceed {maximum}.")

    return number


@bp.post("/events")
@role_required("employee", "agent", "admin")
def record_events():
    """Store a batch of browser inference and model lifecycle events."""

    payload = request.get_json(silent=True)

    if not isinstance(payload, dict):
        return error_response(
            "A JSON request body is required.",
            error="invalid_payload",
            status=400,
        )

    events = payload.get("events")

    if not isinstance(events, list) or not events:
        return error_response(
            "The events field must be a non-empty array.",
            error="invalid_events",
            status=400,
        )

    if len(events) > MAX_BATCH_SIZE:
        return error_response(
            f"A maximum of {MAX_BATCH_SIZE} events can be submitted at once.",
            error="batch_too_large",
            status=400,
        )

    user = current_user_or_none()

    if user is None:
        return error_response(
            "Your account could not be identified.",
            error="account_not_found",
            status=401,
        )

    prepared = []
    seen_ids = set()

    try:
        for item in events:
            if not isinstance(item, dict):
                raise ValueError("Every event must be a JSON object.")

            try:
                event_id = str(UUID(str(item.get("event_id", ""))))
            except (ValueError, TypeError, AttributeError):
                raise ValueError("Every event must contain a valid event_id UUID.")

            if event_id in seen_ids:
                continue

            seen_ids.add(event_id)

            event_type = item.get("event_type")

            if event_type not in ML_EVENT_TYPES:
                raise ValueError("An event contains an unsupported event_type.")

            category = item.get("category")

            if category is not None and category not in ML_CATEGORIES:
                raise ValueError("An event contains an unsupported category.")

            confidence = _optional_number(
                item.get("confidence"),
                "confidence",
                minimum=0,
                maximum=1,
            )

            inference_ms = _optional_number(
                item.get("inference_ms"),
                "inference_ms",
            )

            model_name = (
                _optional_string(item.get("model_name"), "model_name", 120)
                or DEFAULT_MODEL
            )

            runtime = _optional_string(
                item.get("runtime"), "runtime", 50
            ) or DEFAULT_RUNTIME

            provider = _optional_string(
                item.get("execution_provider"), "execution_provider", 30
            ) or DEFAULT_PROVIDER

            error_code = _optional_string(
                item.get("error_code"), "error_code", 100
            )

            if event_type == "prediction":
                if category is None or confidence is None or inference_ms is None:
                    raise ValueError(
                        "Prediction events require category, confidence and inference_ms."
                    )

            prepared.append({
                "event_id": event_id,
                "event_type": event_type,
                "category": category,
                "confidence": confidence,
                "inference_ms": inference_ms,
                "model_name": model_name,
                "runtime": runtime,
                "execution_provider": provider,
                "error_code": error_code,
            })

    except ValueError as exc:
        return error_response(
            str(exc),
            error="invalid_event",
            status=400,
        )

    if not prepared:
        return success_response(
            {
                "created": 0,
                "duplicates": len(events),
            },
            message="No new telemetry events to record.",
        )

    event_ids = [item["event_id"] for item in prepared]

    existing_result = db.session.execute(
        select(MLTtelemetryEvent.event_id).where(
            MLTtelemetryEvent.event_id.in_(event_ids)
        )
    )

    existing_ids = set(existing_result.scalars().all())

    new_records = [
        MLTtelemetryEvent(
            user_id=user.id,
            **item,
        )
        for item in prepared
        if item["event_id"] not in existing_ids
    ]

    try:
        db.session.add_all(new_records)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return success_response(
        {
            "created": len(new_records),
            "duplicates": len(events) - len(new_records),
        },
        message="ML telemetry recorded.",
    )
