
"""Persistent telemetry for browser-based ML inference."""

from app.extensions import db


ML_EVENT_TYPES = (
    "prediction",
    "model_load_success",
    "model_load_failure",
    "prediction_error",
)

ML_CATEGORIES = (
    "Software",
    "Hardware",
    "Network",
    "Login",
    "VPN",
    "Access",
)


class MLTtelemetryEvent(db.Model):
    """One browser ML event, associated with its authenticated user."""

    __tablename__ = "ml_telemetry_events"

    __table_args__ = (
        db.CheckConstraint(
            "event_type IN "
            "('prediction', 'model_load_success', "
            "'model_load_failure', 'prediction_error')",
            name="ck_ml_telemetry_event_type",
        ),
        db.CheckConstraint(
            "category IS NULL OR category IN "
            "('Software', 'Hardware', 'Network', 'Login', 'VPN', 'Access')",
            name="ck_ml_telemetry_category",
        ),
        db.CheckConstraint(
            "confidence IS NULL OR "
            "(confidence >= 0 AND confidence <= 1)",
            name="ck_ml_telemetry_confidence",
        ),
        db.CheckConstraint(
            "inference_ms IS NULL OR inference_ms >= 0",
            name="ck_ml_telemetry_inference_ms",
        ),
        db.Index("ix_ml_telemetry_created_at", "created_at"),
        db.Index("ix_ml_telemetry_event_type", "event_type"),
        db.Index("ix_ml_telemetry_user_created", "user_id", "created_at"),
        db.Index("ix_ml_telemetry_category", "category"),
    )

    id = db.Column(db.Integer, primary_key=True)

    # Browser-generated UUID prevents duplicate event submissions.
    event_id = db.Column(db.String(36), nullable=False, unique=True)

    # The user is identified by the backend JWT, never by browser input.
    # SET NULL preserves telemetry if a user account is later deleted.
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    event_type = db.Column(db.String(30), nullable=False)

    category = db.Column(db.String(30), nullable=True)
    confidence = db.Column(db.Float, nullable=True)
    inference_ms = db.Column(db.Float, nullable=True)

    model_name = db.Column(
        db.String(120),
        nullable=False,
        default="autodesk-ticket-classifier-onnx-int8",
    )

    runtime = db.Column(
        db.String(50),
        nullable=True,
        default="transformers.js-onnxruntime-web",
    )

    execution_provider = db.Column(
        db.String(30),
        nullable=True,
        default="wasm",
    )

    error_code = db.Column(db.String(100), nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "event_id": self.event_id,
            "user_id": self.user_id,
            "event_type": self.event_type,
            "category": self.category,
            "confidence": self.confidence,
            "inference_ms": self.inference_ms,
            "model_name": self.model_name,
            "runtime": self.runtime,
            "execution_provider": self.execution_provider,
            "error_code": self.error_code,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
