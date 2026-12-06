from copy import deepcopy
from datetime import datetime, timedelta
from uuid import UUID

import jwt
import pytest
from google.api_core.exceptions import ServiceUnavailable

from app import create_app
from app.extensions import db
from app.models import (
    AuditEvent,
    AuditEventChange,
    Organization,
    Scope,
    ScopeAttachment,
    ScopeVersion,
    User,
)
from app.services.scope_attachment_storage import AttachmentError


class Config:
    TESTING = True
    SECRET_KEY = "attachments-test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SCOPE_ATTACHMENTS_BUCKET = "test-private-bucket"
    SCOPE_ATTACHMENTS_MAX_FILES = 100
    CORS_ORIGINS = ["https://www.portalcl.online", "http://localhost:3000"]


class FakeStorage:
    def __init__(self):
        self.pending = {}
        self.final = {}
        self.fail = False

    def upload_grant(self, row):
        if self.fail:
            raise ServiceUnavailable("storage unavailable")
        return {
            "url": "https://storage.example.invalid/",
            "fields": {"key": row.upload_key},
        }

    def inspect(self, row):
        if row.upload_key not in self.pending:
            raise AttachmentError("Upload ausente", "upload_missing", 409)
        return self.pending[row.upload_key]

    def promote(self, row, generation):
        self.final[row.object_key] = deepcopy(self.pending[row.upload_key])
        return "321"

    def read_chunks(self, row, generation):
        content = self.pending[row.upload_key]["content"]
        for start in range(0, len(content), 17):
            yield content[start : start + 17]

    def delete_pending(self, row):
        self.pending.pop(row.upload_key, None)

    def purge(self, row):
        if self.fail:
            raise ServiceUnavailable("storage unavailable")
        self.delete_pending(row)
        self.final.pop(row.object_key, None)

    def download_grant(self, row, *, preview=False):
        assert row.object_key in self.final
        return f"https://storage.example.invalid/file?generation={row.generation}&preview={preview}"


@pytest.fixture
def api():
    app = create_app(Config)
    storage = app.extensions["scope_attachment_storage"] = FakeStorage()
    with app.app_context():
        db.create_all()
        org, other = Organization(nome="Attachments", slug="attachments"), Organization(
            nome="Other", slug="other-attachments"
        )
        db.session.add_all([org, other])
        db.session.flush()
        users = {}
        for name, role, organization in [
            ("admin", "admin", org),
            ("commercial", "comercial", org),
            ("operator", "operacao", org),
            ("credential", "credenciamento", org),
            ("outsider", "admin", other),
        ]:
            user = User(
                nome=name,
                email=f"{name}@example.invalid",
                role=role,
                organization_id=organization.id,
                ativo=True,
            )
            user.set_password("test")
            db.session.add(user)
            users[name] = user
        db.session.flush()
        scopes = {}
        for status in ("draft", "published", "archived"):
            row = Scope(
                organization_id=org.id,
                created_by_id=users["commercial"].id,
                status=status,
                draft={"sobreEmpresa": {"razaoSocial": "Files"}},
                published_snapshot={},
                version=2,
            )
            db.session.add(row)
            scopes[status] = row
        db.session.flush()
        db.session.add(
            ScopeVersion(
                scope_id=scopes["published"].id,
                version_number=2,
                draft_snapshot={},
                created_by_id=users["commercial"].id,
            )
        )
        db.session.commit()
        headers = {
            name: {
                "Authorization": "Bearer "
                + jwt.encode(
                    {
                        "sub": str(user.id),
                        "type": "access",
                        "exp": datetime.utcnow() + timedelta(hours=1),
                    },
                    Config.SECRET_KEY,
                    algorithm="HS256",
                )
            }
            for name, user in users.items()
        }
        yield app, app.test_client(), storage, scopes, users, headers
        db.session.remove()
        db.drop_all()


def start(api, *, role="commercial", status="published", name="test.pdf", size=10):
    _, http, _, scopes, _, headers = api
    return http.post(
        f"/scopes/{scopes[status].id}/attachments/uploads",
        headers=headers[role],
        json={"files": [{"name": name, "size": size}]},
    )


def uploaded(api, **kwargs):
    _, _, storage, _, _, _ = api
    response = start(api, **kwargs)
    assert response.status_code == 201, response.get_json()
    upload = response.get_json()["uploads"][0]
    row = db.session.get(
        ScopeAttachment,
        UUID(upload["id"]),
    )
    storage.pending[row.upload_key] = {
        "size": row.size_bytes,
        "content_type": row.content_type,
        "generation": "123",
        "head": b"%PDF-1.7\n",
    }
    return row


def complete(api, row, role="commercial"):
    _, http, _, _, _, headers = api
    return http.post(
        f"/scopes/{row.scope_id}/attachments/{row.id}/complete", headers=headers[role]
    )


@pytest.mark.parametrize("role", ["admin", "commercial"])
def test_multiple_uploads_scope_data_unchanged_and_idempotent_confirmation(api, role):
    _, http, storage, scopes, users, headers = api
    scope = scopes["published"]
    before = deepcopy(scope.draft), scope.version, scope.last_published_at
    response = http.post(
        f"/scopes/{scope.id}/attachments/uploads",
        headers=headers[role],
        json={
            "files": [
                {"name": "documento.pdf", "size": 10},
                {"name": "tabela.csv", "size": 8},
            ]
        },
    )
    assert response.status_code == 201
    assert len(response.get_json()["uploads"]) == 2
    for row in ScopeAttachment.query.all():
        storage.pending[row.upload_key] = {
            "size": row.size_bytes,
            "content_type": row.content_type,
            "generation": "123",
            "head": (
                b"%PDF-1.7\n" if row.original_name.endswith("pdf") else b"a,b\n1,2\n"
            ),
        }
        assert complete(api, row, role).status_code == 200
        assert complete(api, row, role).status_code == 200
        assert row.generation == "321" and row.upload_key not in storage.pending
    assert (scope.draft, scope.version, scope.last_published_at) == before
    assert ScopeVersion.query.count() == 1
    assert AuditEvent.query.filter_by(action="scope.attachment_uploaded").count() == 2
    assert all(
        change.entity_type == "scope_attachment"
        for change in AuditEventChange.query.all()
    )
    result = http.get(
        f"/scopes/{scope.id}/attachments", headers=headers["operator"]
    ).get_json()
    assert len(result["items"]) == 2 and result["can_manage"] is False
    assert all(
        "object_key" not in item and "bucket" not in item for item in result["items"]
    )
    assert result["items"][0]["uploaded_by"]["id"] == str(users[role].id)


@pytest.mark.parametrize("role", ["operator", "credential", "outsider"])
def test_unauthorized_users_cannot_create_confirm_or_delete(api, role):
    _, http, _, _, _, headers = api
    row = uploaded(api)
    path = f"/scopes/{row.scope_id}/attachments/{row.id}"
    expected = 404 if role == "outsider" else 403
    assert start(api, role=role).status_code == expected
    assert http.post(path + "/complete", headers=headers[role]).status_code == expected
    assert http.delete(path, headers=headers[role]).status_code == expected
    assert row.status == "pending"


def test_draft_visibility_cross_scope_and_cross_organization(api):
    _, http, _, scopes, _, headers = api
    row = uploaded(api)
    assert complete(api, row).status_code == 200
    path = f"/scopes/{row.scope_id}/attachments/{row.id}/download"
    assert http.get(path, headers=headers["outsider"]).status_code == 404
    assert (
        http.get(
            f"/scopes/{scopes['draft'].id}/attachments/{row.id}/download",
            headers=headers["admin"],
        ).status_code
        == 404
    )
    assert (
        http.get(
            f"/scopes/{scopes['draft'].id}/attachments", headers=headers["operator"]
        ).status_code
        == 404
    )
    assert start(api, status="draft").status_code == 201


def test_inactive_scope_keeps_admin_download_but_blocks_writes(api):
    _, http, _, scopes, _, headers = api
    row = uploaded(api)
    assert complete(api, row).status_code == 200
    scope_id = row.scope_id
    assert (
        http.post(
            f"/scopes/{scope_id}/deactivate", headers=headers["admin"]
        ).status_code
        == 200
    )
    base = f"/scopes/{scope_id}/attachments"
    assert http.get(base, headers=headers["admin"]).get_json()["can_manage"] is False
    assert (
        http.get(f"{base}/{row.id}/download", headers=headers["admin"]).status_code
        == 200
    )
    assert http.get(base, headers=headers["commercial"]).status_code == 404
    for method, path in [
        ("post", "/uploads"),
        ("post", f"/{row.id}/complete"),
        ("delete", f"/{row.id}"),
    ]:
        assert (
            getattr(http, method)(
                base + path, json={}, headers=headers["admin"]
            ).status_code
            == 409
        )


@pytest.mark.parametrize(
    "files",
    [
        [],
        [{"name": "script.html", "size": 10}],
        [{"name": "file.pdf", "size": 0}],
        [{"name": "file.pdf", "size": 26 * 1024 * 1024}],
        [{"name": "file.pdf", "size": True}],
        [{"name": "file.pdf", "size": 1.5}],
        [{"name": "file.pdf", "size": 1}] * 11,
    ],
)
def test_input_validation_does_not_reserve_partial_batches(api, files):
    _, http, _, scopes, _, headers = api
    response = http.post(
        f"/scopes/{scopes['published'].id}/attachments/uploads",
        headers=headers["admin"],
        json={"files": files},
    )
    assert response.status_code == 400
    assert ScopeAttachment.query.count() == 0


def test_missing_mismatched_invalid_and_expired_uploads_stay_hidden(api):
    _, http, storage, _, _, headers = api
    row = uploaded(api)
    info = storage.pending.pop(row.upload_key)
    assert complete(api, row).status_code == 409
    storage.pending[row.upload_key] = {**info, "size": 11}
    assert complete(api, row).get_json()["error"] == "upload_mismatch"
    storage.pending[row.upload_key] = {**info, "head": b"not a pdf"}
    assert complete(api, row).get_json()["error"] == "invalid_file_content"
    assert (
        http.get(
            f"/scopes/{row.scope_id}/attachments", headers=headers["admin"]
        ).get_json()["items"]
        == []
    )
    row.expires_at = datetime.utcnow() - timedelta(seconds=1)
    db.session.commit()
    assert complete(api, row).status_code == 410


def test_private_download_and_idempotent_delete_with_deferred_cleanup(api):
    app, http, storage, _, _, headers = api
    row = uploaded(api)
    assert complete(api, row).status_code == 200
    path = f"/scopes/{row.scope_id}/attachments/{row.id}"
    response = http.get(path + "/download", headers=headers["operator"])
    assert (
        response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    )
    assert "generation=321" in response.get_json()["url"]
    assert (
        http.get(
            path + "/download?preview=true", headers=headers["operator"]
        ).status_code
        == 400
    )
    storage.fail = True
    assert http.delete(path, headers=headers["commercial"]).status_code == 204
    assert row.status == "deleted" and row.purged_at is None
    assert http.get(path + "/download", headers=headers["admin"]).status_code == 404
    assert http.delete(path, headers=headers["admin"]).status_code == 204
    assert AuditEvent.query.filter_by(action="scope.attachment_deleted").count() == 1
    storage.fail = False
    preview = app.test_cli_runner().invoke(args=["scope-attachments", "cleanup"])
    assert preview.exit_code == 0 and row.object_key in storage.final
    result = app.test_cli_runner().invoke(
        args=["scope-attachments", "cleanup", "--apply"]
    )
    assert result.exit_code == 0, result.output
    assert row.object_key not in storage.final and row.purged_at


def test_storage_disabled_outage_and_quota(api):
    app, http, storage, scopes, _, headers = api
    app.config["SCOPE_ATTACHMENTS_BUCKET"] = ""
    response = http.get(
        f"/scopes/{scopes['published'].id}/attachments", headers=headers["admin"]
    )
    assert response.status_code == 200 and response.get_json()["enabled"] is False
    assert start(api).status_code == 503
    app.config["SCOPE_ATTACHMENTS_BUCKET"] = "test-private-bucket"
    storage.fail = True
    assert start(api).status_code == 503 and ScopeAttachment.query.count() == 0
    storage.fail = False
    app.config["SCOPE_ATTACHMENTS_MAX_FILES"] = 1
    assert start(api).status_code == 201
    assert start(api).status_code == 409


def test_scope_deletion_preserves_cleanup_tombstones(api):
    app, http, storage, scopes, _, headers = api
    row = uploaded(api)
    assert complete(api, row).status_code == 200
    assert (
        http.delete(
            f"/scopes/{scopes['published'].id}", headers=headers["admin"]
        ).status_code
        == 204
    )
    assert row.scope_id is None and row.status == "deleted"
    result = app.test_cli_runner().invoke(
        args=["scope-attachments", "cleanup", "--apply"]
    )
    assert result.exit_code == 0 and row.object_key not in storage.final


def test_expired_upload_cleanup_does_not_delete_ready_files(api):
    app, _, storage, _, _, _ = api
    ready, pending = uploaded(api), uploaded(api)
    assert complete(api, ready).status_code == 200
    pending.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.session.commit()
    result = app.test_cli_runner().invoke(
        args=["scope-attachments", "cleanup", "--apply"]
    )
    assert result.exit_code == 0
    assert (
        ready.object_key in storage.final
        and pending.status == "deleted"
        and pending.purged_at
    )


def test_configured_api_cors_allows_local_upload_but_not_unlisted_origins(api):
    _, http, _, scopes, _, _ = api
    path = f"/scopes/{scopes['published'].id}/attachments/uploads"
    headers = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Authorization,Content-Type",
    }
    response = http.options(path, headers=headers)
    assert (
        response.headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"
    )
    assert (
        http.options(
            path, headers={**headers, "Origin": "https://other.example.invalid"}
        ).headers.get("Access-Control-Allow-Origin")
        is None
    )


@pytest.mark.parametrize(
    "content",
    [
        b'<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe/></nfeProc>',
        "<documento><descricao>Importação</descricao></documento>".encode(),
        b"\xef\xbb\xbf<documento/>",
        '<?xml version="1.0" encoding="UTF-16"?><documento>Importação</documento>'.encode(
            "utf-16"
        ),
        '<?xml version="1.0" encoding="ISO-8859-1"?><documento>Importação</documento>'.encode(
            "iso-8859-1"
        ),
    ],
)
def test_xml_upload_accepts_namespaces_encodings_and_case_insensitive_extension(
    api, content
):
    _, http, storage, _, _, headers = api
    row = uploaded(api, name="Nota Fiscal.XML", size=len(content))
    storage.pending[row.upload_key].update(head=content[:512], content=content)
    assert row.content_type == "application/xml"
    assert complete(api, row).status_code == 200
    assert row.status == "ready" and row.generation == "321"
    assert storage.final[row.object_key]["content"] == content
    path = f"/scopes/{row.scope_id}/attachments"
    result = http.get(path, headers=headers["operator"]).get_json()
    assert ".xml" in result["limits"]["extensions"]
    assert result["items"][0]["content_type"] == "application/xml"
    assert (
        http.get(f"{path}/{row.id}/download", headers=headers["operator"]).status_code
        == 200
    )
    assert (
        http.get(
            f"{path}/{row.id}/download?preview=true", headers=headers["operator"]
        ).status_code
        == 400
    )


@pytest.mark.parametrize(
    "content",
    [
        b"not an XML file",
        b"<documento><item></documento>",
        b"<documento>" + b"a" * 1024 + b"</invalido>",
        b'<!DOCTYPE documento SYSTEM "https://example.invalid/external.dtd"><documento/>',
        b'<!DOCTYPE documento [<!ENTITY secret SYSTEM "file:///etc/passwd">]><documento>&secret;</documento>',
        b'<!DOCTYPE documento [<!ENTITY nested "content">]><documento>&nested;</documento>',
    ],
)
def test_invalid_xml_and_dtd_are_rejected_without_confirming_attachment(api, content):
    _, http, storage, _, _, headers = api
    row = uploaded(api, name="arquivo.xml", size=len(content))
    storage.pending[row.upload_key].update(head=content[:512], content=content)
    response = complete(api, row)
    assert response.status_code == 400
    assert response.get_json()["error"] == "invalid_file_content"
    assert row.status == "pending" and row.generation is None
    assert not storage.final
    assert (
        http.get(
            f"/scopes/{row.scope_id}/attachments", headers=headers["admin"]
        ).get_json()["items"]
        == []
    )
