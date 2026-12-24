"""Feedback for answers whose sources are still accessible."""

from datetime import UTC, datetime

from flask import Blueprint, Response, jsonify, request
from pydantic import ValidationError

from app.core.database import db
from app.models import FeedbackType, User
from app.schemas import FeedbackRequest
from app.services.chat_history import require_visible_answer
from app.services.permissions import require_document_user

feedback_bp = Blueprint("feedback", __name__)


@feedback_bp.route("/feedback", methods=["POST"])
@require_document_user
def submit_feedback(actor: User) -> tuple[Response, int]:
    try:
        data = FeedbackRequest.model_validate(request.get_json(silent=True))
    except ValidationError as error:
        return jsonify(
            {
                "error": "Validation Error",
                "message": "Invalid input data",
                "details": error.errors(
                    include_input=False, include_context=False, include_url=False
                ),
            }
        ), 400

    turn = require_visible_answer(actor.id, data.qa_id)
    turn.feedback = FeedbackType(data.thumb.value)
    turn.feedback_comment = data.comment
    turn.feedback_at = datetime.now(UTC).replace(tzinfo=None)
    db.session.commit()
    return jsonify({"success": True, "message": "Feedback submitted successfully"}), 200


@feedback_bp.route("/feedback/<qa_id>", methods=["GET"])
@require_document_user
def get_feedback(actor: User, qa_id: str) -> tuple[Response, int]:
    turn = require_visible_answer(actor.id, qa_id)
    response = jsonify(
        {
            "qa_id": turn.id,
            "feedback": turn.feedback.value if turn.feedback else None,
            "comment": turn.feedback_comment,
            "feedback_at": turn.feedback_at.isoformat() if turn.feedback_at else None,
        }
    )
    response.cache_control.no_store = True
    return response, 200


@feedback_bp.route("/feedback/<qa_id>", methods=["DELETE"])
@require_document_user
def delete_feedback(actor: User, qa_id: str) -> tuple[Response, int]:
    turn = require_visible_answer(actor.id, qa_id)
    turn.feedback = None
    turn.feedback_comment = None
    turn.feedback_at = None
    db.session.commit()
    return jsonify({"message": "Feedback deleted successfully"}), 200
