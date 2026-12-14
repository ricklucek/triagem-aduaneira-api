from flask import Blueprint, g, jsonify, request

from ..auth import admin_required, auth_required
from ..models import Organization, OrganizationSetting
from ..schemas import OrganizationFixedInfoSchema, OrganizationSchema
from ..services.organization_settings import FIXED_KEYS, get_fixed_info, save_fixed_info

organization_bp = Blueprint("organizations", __name__, url_prefix="/organizations")
organization_schema = OrganizationSchema()
fixed_info_schema = OrganizationFixedInfoSchema()


@organization_bp.get("/me")
@auth_required
def get_my_organization():
    if not g.current_user.organization_id:
        return jsonify({"error": "Usuário sem organização"}), 400

    org = Organization.query.get_or_404(g.current_user.organization_id)

    return jsonify(
        {
            "organization": organization_schema.dump(org),
            "fixedInfo": get_fixed_info(org.id),
        }
    )


@organization_bp.get("/me/settings")
@auth_required
def get_my_organization_settings():
    if not g.current_user.organization_id:
        return jsonify({"error": "Usuário sem organização"}), 400

    return jsonify(get_fixed_info(g.current_user.organization_id))


@organization_bp.get("/settings/<string:key>")
@auth_required
def get_my_organization_settings_by_key(key: str):
    if not g.current_user.organization_id:
        return jsonify({"error": "Usuário sem organização"}), 400

    if key in FIXED_KEYS:
        return jsonify(get_fixed_info(g.current_user.organization_id, key))

    settings = OrganizationSetting.query.filter_by(
        organization_id=g.current_user.organization_id, key=key
    ).one_or_none()

    if not settings:
        return jsonify({})

    return jsonify(settings.value_json)


@organization_bp.put("/me/settings")
@admin_required
def update_my_organization_settings():
    if not g.current_user.organization_id:
        return jsonify({"error": "Usuário sem organização"}), 400

    payload = fixed_info_schema.load(request.get_json(force=True))
    return jsonify(save_fixed_info(g.current_user, payload))
