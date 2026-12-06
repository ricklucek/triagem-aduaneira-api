from uuid import UUID

from flask import Blueprint, abort, current_app, g, jsonify, request
from google.api_core.exceptions import GoogleAPIError
from google.auth.exceptions import GoogleAuthError
from marshmallow import Schema, fields, validate

from app.auth import auth_required
from app.extensions import db
from app.models import ScopeAttachment
from app.scope_permissions import can_maintain_scope
from app.services.scope_processor import ScopeDataProcessor
from app.services.scope_lifecycle import ScopeLifecycleError, ensure_scope_writable
from app.services.scope_attachment_storage import AttachmentError, attachment_storage
from app.services import scope_attachments as service

scope_attachment_bp = Blueprint(
    "scope_attachments", __name__, url_prefix="/scopes/<scope_id>/attachments"
)


@scope_attachment_bp.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response


class UploadFileSchema(Schema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=255))
    size = fields.Integer(required=True, strict=True, validate=validate.Range(min=1))


class UploadBatchSchema(Schema):
    files = fields.List(
        fields.Nested(UploadFileSchema),
        required=True,
        validate=validate.Length(min=1, max=100),
    )


@scope_attachment_bp.errorhandler(AttachmentError)
def attachment_error(exc):
    db.session.rollback()
    return jsonify({"error": exc.code, "message": str(exc)}), exc.status


@scope_attachment_bp.errorhandler(ScopeLifecycleError)
def inactive_error(exc):
    db.session.rollback()
    return jsonify({"error": exc.code, "message": str(exc)}), 409


@scope_attachment_bp.errorhandler(GoogleAuthError)
@scope_attachment_bp.errorhandler(GoogleAPIError)
def storage_error(exc):
    db.session.rollback()
    current_app.logger.warning("Attachment storage unavailable: %s", type(exc).__name__)
    return (
        jsonify(
            {
                "error": "storage_unavailable",
                "message": "Não foi possível acessar os anexos. Tente novamente.",
            }
        ),
        503,
    )


def _scope(scope_id, *, write=False):
    scope = ScopeDataProcessor(current_user=g.current_user).get_scope_for_current_user(
        scope_id, for_update=write
    )
    if write:
        if not can_maintain_scope(g.current_user):
            abort(403)
        ensure_scope_writable(scope)
    return scope


def _attachment(scope, attachment_id, *, write=False):
    try:
        attachment_id = UUID(attachment_id)
    except (ValueError, TypeError):
        abort(404)
    query = ScopeAttachment.query.filter_by(
        id=attachment_id, scope_id=scope.id, organization_id=scope.organization_id
    )
    if write:
        query = query.populate_existing().with_for_update()
    return query.first_or_404()


@scope_attachment_bp.get("")
@auth_required
def list_attachments(scope_id):
    scope = _scope(scope_id)
    rows = (
        ScopeAttachment.query.filter_by(
            scope_id=scope.id, organization_id=scope.organization_id, status="ready"
        )
        .order_by(ScopeAttachment.uploaded_at.desc())
        .all()
    )
    return jsonify(
        {
            "items": [service.serialize(row) for row in rows],
            "enabled": service.enabled(),
            "can_manage": service.can_manage(scope, g.current_user),
            "limits": service.limits(),
        }
    )


@scope_attachment_bp.post("/uploads")
@auth_required
def create_uploads(scope_id):
    scope = _scope(scope_id, write=True)
    payload = UploadBatchSchema().load(request.get_json())
    uploads = service.create_uploads(scope, g.current_user, payload["files"])
    db.session.commit()
    return jsonify({"uploads": uploads}), 201


@scope_attachment_bp.post("/<attachment_id>/complete")
@auth_required
def complete_upload(scope_id, attachment_id):
    scope = _scope(scope_id, write=True)
    row = service.complete_upload(
        scope, _attachment(scope, attachment_id, write=True), g.current_user
    )
    db.session.commit()
    data = service.serialize(row)
    service.try_cleanup(row, pending_only=True)
    return jsonify(data)


@scope_attachment_bp.get("/<attachment_id>/download")
@auth_required
def download_attachment(scope_id, attachment_id):
    scope = _scope(scope_id)
    row = _attachment(scope, attachment_id)
    if row.status != "ready":
        abort(404)
    preview = request.args.get("preview") == "true"
    if preview and not row.content_type.startswith("image/"):
        abort(400)
    url = attachment_storage().download_grant(row, preview=preview)
    response = jsonify({"url": url, "expires_in": 300})
    response.headers["Cache-Control"] = "no-store"
    return response


@scope_attachment_bp.delete("/<attachment_id>")
@auth_required
def delete_attachment(scope_id, attachment_id):
    scope = _scope(scope_id, write=True)
    row = _attachment(scope, attachment_id, write=True)
    service.remove_attachment(scope, row, g.current_user)
    db.session.commit()
    service.try_cleanup(row)
    return "", 204
