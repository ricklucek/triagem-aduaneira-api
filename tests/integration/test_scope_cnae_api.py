from app.extensions import db
from app.models import ScopeVersion
from tests.integration.test_scope_lifecycle_api import api  # noqa: F401


def test_edit_and_publish_preserve_cnae_formats(api):
    http, scopes, _, headers, client = api
    actor = headers["admin"]
    scope = scopes["published"]
    path = f"/scopes/{scope.id}"
    draft = http.get(path, headers=actor).get_json()["draft"]
    principal = "46.23-1-09 - Comércio atacadista de alimentos para animais"
    secondary = (
        "4618499 - Representantes comerciais\n"
        "4520-0/07 | Serviços de manutenção\n"
        "Atividade sem código"
    )
    draft["sobreEmpresa"].update(cnaePrincipal=principal, cnaeSecundario=secondary)
    assert http.put(path, headers=actor, json=draft).status_code == 200
    saved = http.get(path, headers=actor).get_json()["draft"]
    assert saved["sobreEmpresa"]["cnaePrincipal"] == principal
    assert saved["sobreEmpresa"]["cnaeSecundario"] == secondary

    assert http.post(path + "/publish", headers=actor).status_code == 200
    db.session.expire_all()
    assert client.cnae_principal == principal
    assert client.cnae_secundario == secondary
    version = ScopeVersion.query.filter_by(scope_id=scope.id, version_number=4).one()
    for snapshot in (scope.published_snapshot, version.published_snapshot):
        assert snapshot["sobreEmpresa"]["cnaePrincipal"] == principal
        assert snapshot["sobreEmpresa"]["cnaeSecundario"] == secondary
