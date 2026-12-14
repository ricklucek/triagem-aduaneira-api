import pytest

from app import create_app
from app.auth import generate_tokens
from app.extensions import db
from app.models import Organization, OrganizationSetting, User


class Config:
    TESTING = True
    SECRET_KEY = "test-organization"
    JWT_ACCESS_EXPIRES_SECONDS = 3600
    JWT_REFRESH_EXPIRES_SECONDS = 604800
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False


@pytest.fixture
def api():
    app = create_app(Config)
    with app.app_context():
        db.create_all()
        org = Organization(nome="Empresa", slug="empresa")
        other = Organization(nome="Outra", slug="outra")
        db.session.add_all([org, other])
        db.session.flush()
        headers = {}
        for name, role, organization in [
            ("admin", "admin", org),
            ("operator", "operacao", org),
            ("outside", "admin", other),
        ]:
            user = User(
                nome=name, email=f"{name}@example.invalid", role=role,
                organization_id=organization.id, ativo=True, password_hash="unused",
            )
            db.session.add(user)
            db.session.flush()
            headers[name] = {"Authorization": "Bearer " + generate_tokens(user)["accessToken"]}
        yield app.test_client(), org.id, headers
        db.session.remove()
        db.drop_all()


SETTINGS = "/organizations/me/settings"
SALARY = "/organizations/settings/salario_minimo_vigente"
BANK = "/organizations/settings/dados_bancarios_casco"
PAYLOAD = {
    "salarioMinimoVigente": 1234.56,
    "dadosBancariosCasco": {"banco": "001", "agencia": "0123", "conta": "0009-0"},
}


def test_existing_scope_values_remain_visible_and_save_together(api):
    client, org_id, headers = api
    for key, value in (
        ("scope_fixed_info", {"salarioMinimoVigente": 50, "dadosBancariosCasco": {"conta": "antiga"}}),
        ("salario_minimo_vigente", {"valor": 1000, "origem": "manual"}),
        ("dados_bancarios_casco", {"banco": "001", "nome_banco": "Exemplo", "extra": 1}),
    ):
        db.session.add(OrganizationSetting(organization_id=org_id, key=key, value_json=value))
    db.session.commit()
    admin = headers["admin"]
    before = client.get("/organizations/me", headers=admin).get_json()
    assert before["organization"]["nome"] == "Empresa"
    assert before["fixedInfo"]["salarioMinimoVigente"] == 1000
    assert before["fixedInfo"]["dadosBancariosCasco"]["conta"] == ""
    assert client.put(SETTINGS, headers=headers["operator"], json=PAYLOAD).status_code == 403
    response = client.put(SETTINGS, headers=admin, json=PAYLOAD)
    assert response.status_code == 200
    assert client.get(SALARY, headers=admin).get_json() == {"valor": 1234.56, "origem": "manual"}
    bank = client.get(BANK, headers=admin).get_json()
    assert bank == {**PAYLOAD["dadosBancariosCasco"], "nome_banco": "Exemplo", "extra": 1}
    assert "extra" not in response.get_json()["dadosBancariosCasco"]
    assert client.get(SETTINGS, headers=admin).get_json() == response.get_json()
    assert client.get("/scopes/metadata", headers=headers["operator"]).get_json()["informacoesFixas"] == response.get_json()
    assert client.get(BANK, headers=headers["outside"]).get_json() == {}
    assert client.get(SALARY, headers=headers["outside"]).get_json() == {}


def test_new_settings_feed_scope_queries_without_creating_duplicate_rows(api):
    client, org_id, headers = api
    admin = headers["admin"]
    assert client.get(SETTINGS, headers=admin).get_json()["salarioMinimoVigente"] == 0
    assert OrganizationSetting.query.count() == 0
    assert client.put(SETTINGS, headers=admin, json=PAYLOAD).get_json() == PAYLOAD
    assert client.get(SALARY, headers=admin).get_json() == {"valor": 1234.56}
    assert client.get(BANK, headers=admin).get_json() == PAYLOAD["dadosBancariosCasco"]
    assert OrganizationSetting.query.filter_by(organization_id=org_id).count() == 1
