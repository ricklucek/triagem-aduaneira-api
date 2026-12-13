from flask import Blueprint, abort, g, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from ..auth import auth_required
from ..extensions import db
from ..models import DirectoryPreference
from ..schemas.directory import Preferences
from ..services.directory import directory_rows

directory_bp = Blueprint("directory", __name__, url_prefix="/directory")
schema = Preferences()


def _account(area):
    user = g.current_user
    if area not in ("clients", "scopes", "mine"):
        abort(404)
    if not user.organization_id:
        abort(403)
    return dict(organization_id=user.organization_id, user_id=user.id, role=user.role, area=area)


@directory_bp.get("/<area>")
@auth_required
def directory(area):
    _account(area)
    response = jsonify(items=list(directory_rows(g.current_user, area)))
    response.cache_control.no_store = True
    return response


@directory_bp.route("/<area>/preferences", methods=["GET", "PUT"])
@auth_required
def preferences(area):
    account = _account(area)
    row = db.session.get(DirectoryPreference, account)
    if request.method == "PUT":
        if request.content_length and request.content_length > 128 * 1024:
            abort(413)
        payload = schema.dump(schema.load(request.get_json()))
        revision = payload.pop("revision")
        conflict = {"message": "As preferências foram alteradas em outra aba. Recarregue a página."}
        if revision != (row.revision if row else 0):
            return jsonify(conflict), 409
        if g.current_user.role != "admin" and (
            "archived" in payload["cards"] or
            any(view["filters"].get("status") == "archived" for view in payload["views"])
        ):
            raise ValidationError("Apenas administradores podem consultar inativos.")
        try:
            if row is None:
                row = DirectoryPreference(**account)
                db.session.add(row)
            row.settings = payload
            db.session.commit()
        except (StaleDataError, IntegrityError):
            db.session.rollback()
            return jsonify(conflict), 409
    response = jsonify({**row.settings, "revision": row.revision} if row else None)
    response.cache_control.no_store = True
    return response
