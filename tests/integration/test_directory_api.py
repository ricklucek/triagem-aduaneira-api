import pytest

from app.extensions import db
from app.models import Client, ScopeAssignment
from tests.integration.test_scope_lifecycle_api import api  # noqa: F401


@pytest.mark.parametrize("value", ["TRANSFERECIA", "TRANSFERENCIA", "Transferência"])
def test_directory_payment_and_visibility(api, value):
    http, scopes, users, headers, client = api
    published = scopes["published"]
    client.nome_resumido = "Unidade de negócios internacionais"
    published.draft = {"financeiro": {"preferencia": value, "conta": "private-account"}}
    for role in ("ANALISTA_DA_IMPORT", "ANALISTA_DA_EXPORT"):
        db.session.add(ScopeAssignment(scope_id=published.id, user_id=users["commercial"].id, role=role))
    db.session.commit()

    assert http.get("/directory/scopes").status_code == 401
    assert http.get("/directory/scopes", headers=headers["outsider"]).json["items"] == []
    assert len(http.get("/directory/scopes", headers=headers["owner"]).json["items"]) == 2
    for area in ("scopes", "mine", "clients"):
        result = http.get("/directory/" + area, headers=headers["commercial"])
        assert result.status_code == 200
        assert b"private-account" not in result.data
        row, = result.json["items"]
        assert row["alias"] == client.nome_resumido
        assert row["payment"] == "TRANSFERENCIA"
        assert row["mine"] == ["assigned"]
        assert list(row["da"].values()) == ["commercial"]
        assert row["date"].endswith("Z")


def test_unlinked_is_not_the_same_as_restricted(api):
    http, scopes, _, headers, client = api
    scope = scopes["published"]
    db.session.add(Client(organization_id=client.organization_id, razao_social="Sem vínculo", cnpj="00000000000000"))
    db.session.commit()
    assert http.post(f"/scopes/{scope.id}/deactivate", headers=headers["admin"]).status_code == 200
    rows = http.get("/directory/clients", headers=headers["owner"]).json["items"]
    assert [r["client"] for r in rows if not r["linked"]] == ["Sem vínculo"]
    restricted, = [r for r in rows if r["linked"]]
    assert not ({"scopeId", "payment", "status", "manager"} & restricted.keys())
    assert all(r["status"] != "archived" for r in http.get("/directory/scopes", headers=headers["owner"]).json["items"])
    assert "archived" in {r["status"] for r in http.get("/directory/scopes", headers=headers["admin"]).json["items"]}


def test_preferences_are_personal_scoped_and_versioned(api):
    http, _, users, headers, _ = api
    path = "/directory/scopes/preferences"
    auth = headers["owner"]
    payload = {
        "columns": ["client", "date"], "cards": ["six", "year"], "compact": False,
        "revision": 0, "defaultId": "transfer",
        "views": [{"name": "Débito", "id": "transfer", "filters": {"payment": "TRANSFERENCIA", "age": "6"},
                   "columns": ["client", "payment"], "sort": "date", "direction": "desc"}],
    }
    assert http.put(path, headers=auth, json={**payload, "user_id": str(users["admin"].id)}).status_code == 400
    assert http.put(path, headers=auth, json={**payload, "defaultId": "other"}).status_code == 400
    assert http.put(path, headers=auth, json={**payload, "cards": ["archived"]}).status_code == 400
    saved = http.put(path, headers=auth, json=payload)
    assert saved.json == {**payload, "revision": 1}
    assert http.get(path, headers=auth).json == saved.json
    assert http.put(path, headers=auth, json=payload).status_code == 409
    assert http.get(path, headers=headers["admin"]).json is None
    assert http.get("/directory/clients/preferences", headers=auth).json is None
    updated = http.put(path, headers=auth, json={**saved.json, "compact": True})
    assert updated.json["revision"] == 2
    users["owner"].role = "comercial"
    db.session.commit()
    assert http.get(path, headers=auth).json is None
