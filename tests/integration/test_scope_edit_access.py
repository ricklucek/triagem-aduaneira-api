import pytest

from app.extensions import db
from app.models import UserTag, UserTagAssignment
from tests.integration.test_scope_lifecycle_api import api  # noqa: F401


def _assign(http, users, headers, codes):
    admin = headers["admin"]
    tags = http.get("/users/tags", headers=admin).get_json()
    ids = {t["code"]: t["id"] for t in tags}
    result = http.put(
        f"/users/user/{users['owner'].id}",
        headers=admin,
        json={"role": "operacao", "tag_ids": [ids[code] for code in codes]},
    )
    assert result.status_code == 200
    assert result.get_json()["role"] == "operacao"
    return ids["comercial"]


@pytest.mark.parametrize("revoke", ["remove", "deactivate"])
def test_commercial_tag_grants_edit_without_changing_profile_or_session(api, revoke):
    http, scopes, users, headers, _ = api
    person = headers["owner"]
    published = scopes["published"]
    published.created_by_id = published.responsible_user_id = users["commercial"].id
    db.session.commit()
    path = f"/scopes/{published.id}"
    draft = f"/scopes/{scopes['draft'].id}"
    assert http.get(path, headers=person).json["can_edit"] is False
    assert http.put(path, headers=person, json={}).status_code == 403
    assert http.post(draft + "/publish", headers=person).status_code == 403

    tag = _assign(http, users, headers, ["operacao", "comercial"])
    for area in ("scopes", "mine", "clients"):
        rows = http.get("/directory/" + area, headers=person).json["items"]
        assert rows and all(row["canEdit"] for row in rows)
    for url in (path, draft):
        data = http.get(url, headers=person).json
        assert data["can_edit"] is True
        assert http.put(url, headers=person, json=data["draft"]).status_code == 200
    assert http.post(path + "/publish", headers=person).status_code == 200
    assert http.post(path + "/deactivate", headers=person).status_code == 403
    assert http.delete(path, headers=person).status_code == 403
    assert http.post("/scopes", headers=person, json={}).status_code == 403

    if revoke == "remove":
        _assign(http, users, headers, ["operacao"])
    else:
        assert http.patch(
            f"/users/tags/{tag}", headers=headers["admin"], json={"active": False}
        ).status_code == 200
    assert http.get(path, headers=person).json["can_edit"] is False
    assert http.put(path, headers=person, json={}).status_code == 403
    assert http.post(path + "/publish", headers=person).status_code == 403
    assert http.get(path, headers=headers["commercial"]).json["can_edit"] is True


def test_tag_never_overrides_visibility_or_archiving(api):
    http, scopes, users, headers, _ = api
    scopes["draft"].created_by_id = users["commercial"].id
    db.session.commit()
    _assign(http, users, headers, ["comercial"])
    draft = f"/scopes/{scopes['draft'].id}"
    published = f"/scopes/{scopes['published'].id}"
    assert http.get(draft, headers=headers["admin"]).json["can_edit"] is True
    for path, who in [(draft, "owner"), (published, "outsider")]:
        assert http.get(path, headers=headers[who]).status_code == 404
        assert http.put(path, headers=headers[who], json={}).status_code == 404
        assert http.post(path + "/publish", headers=headers[who]).status_code == 404
    assert http.post(published + "/deactivate", headers=headers["admin"]).status_code == 200
    assert http.get(published, headers=headers["admin"]).json["can_edit"] is False
    assert http.get(published, headers=headers["owner"]).status_code == 404


def test_other_organization_or_custom_name_cannot_grant_edit(api):
    http, scopes, users, headers, _ = api
    for org, code, system in [
        ("outsider", "comercial", True),
        ("owner", "vendas", False),
    ]:
        tag = UserTag(organization_id=users[org].organization_id, code=code,
                      name="Comercial", active=True, is_system=system, color="slate")
        db.session.add(UserTagAssignment(user=users["owner"], tag=tag))
    db.session.commit()
    path = f"/scopes/{scopes['published'].id}"
    assert http.get(path, headers=headers["owner"]).json["can_edit"] is False
    assert http.put(path, headers=headers["owner"], json={}).status_code == 403
