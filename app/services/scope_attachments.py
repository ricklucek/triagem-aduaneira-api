from datetime import datetime, timedelta
from pathlib import PurePosixPath
import unicodedata
from uuid import uuid4

from flask import current_app
from lxml import etree
from sqlalchemy import or_

from app.extensions import db
from app.models import ScopeAttachment
from app.scope_permissions import can_maintain_scope
from .audit_service import add_audit_change, record_audit_event
from .scope_attachment_storage import AttachmentError, attachment_storage

FILE_TYPES = {
    ".pdf": "application/pdf",
    ".xml": "application/xml",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def enabled():
    return bool(current_app.config.get("SCOPE_ATTACHMENTS_BUCKET"))


def limits():
    return {
        "max_bytes": current_app.config.get(
            "SCOPE_ATTACHMENTS_MAX_BYTES", 25 * 1024 * 1024
        ),
        "max_batch": current_app.config.get("SCOPE_ATTACHMENTS_MAX_BATCH", 10),
        "max_files": current_app.config.get("SCOPE_ATTACHMENTS_MAX_FILES", 100),
        "extensions": list(FILE_TYPES),
    }


def can_manage(scope, user):
    return enabled() and can_maintain_scope(user) and scope.status != "archived"


def serialize(row):
    return {
        "id": str(row.id),
        "name": row.original_name,
        "content_type": row.content_type,
        "size_bytes": row.size_bytes,
        "uploaded_at": row.uploaded_at.isoformat() + "Z" if row.uploaded_at else None,
        "uploaded_by": {
            "id": str(row.uploaded_by_id) if row.uploaded_by_id else None,
            "name": row.uploaded_by_name,
        },
    }


def create_uploads(scope, user, files):
    if not enabled():
        raise AttachmentError(
            "Envio de anexos indisponível no momento.", "storage_unavailable", 503
        )
    rules = limits()
    if not 1 <= len(files) <= rules["max_batch"]:
        raise AttachmentError(
            f"Selecione de 1 a {rules['max_batch']} arquivos por envio."
        )
    now = datetime.utcnow()
    count = ScopeAttachment.query.filter(
        ScopeAttachment.scope_id == scope.id,
        or_(
            ScopeAttachment.status == "ready",
            (ScopeAttachment.status == "pending") & (ScopeAttachment.expires_at > now),
        ),
    ).count()
    if count + len(files) > rules["max_files"]:
        raise AttachmentError(
            f"O escopo permite até {rules['max_files']} anexos, incluindo envios em andamento.",
            "attachment_limit",
            409,
        )
    prepared = []
    for item in files:
        name = PurePosixPath(
            unicodedata.normalize("NFC", item["name"]).replace("\\", "/")
        ).name.strip()
        if (
            not name
            or len(name) > 255
            or any(unicodedata.category(char).startswith("C") for char in name)
        ):
            raise AttachmentError("Nome de arquivo inválido.")
        extension = PurePosixPath(name).suffix.lower()
        if extension not in FILE_TYPES:
            raise AttachmentError(
                f"Formato não permitido: {extension or name}.", "unsupported_file_type"
            )
        if not 1 <= item["size"] <= rules["max_bytes"]:
            raise AttachmentError(
                f"Cada arquivo deve ter de 1 byte a {rules['max_bytes'] // (1024 * 1024)} MB.",
                "file_too_large",
            )
        prepared.append((name, extension, item["size"]))
    result = []
    for name, extension, size in prepared:
        attachment_id = uuid4()
        suffix = f"{scope.organization_id}/{scope.id}/{attachment_id}{extension}"
        row = ScopeAttachment(
            id=attachment_id,
            organization_id=scope.organization_id,
            scope_id=scope.id,
            uploaded_by_id=user.id,
            uploaded_by_name=user.nome,
            original_name=name,
            content_type=FILE_TYPES[extension],
            size_bytes=size,
            bucket=current_app.config["SCOPE_ATTACHMENTS_BUCKET"],
            upload_key="pending/" + suffix,
            object_key="scopes/" + suffix,
            status="pending",
            expires_at=now + timedelta(minutes=15),
        )
        grant = attachment_storage().upload_grant(row)
        db.session.add(row)
        result.append({"id": str(row.id), "name": name, "upload": grant})
    return result


def _validate_content(row, info):
    if info["size"] != row.size_bytes or info["content_type"] != row.content_type:
        raise AttachmentError(
            "O arquivo recebido não corresponde ao envio autorizado.", "upload_mismatch"
        )
    head = info["head"]
    extension = PurePosixPath(row.original_name).suffix.lower()
    if extension == ".xml":
        # XML has multiple valid encodings and may omit its declaration.
        # Validate the entire pinned object below, not just the first 512 bytes.
        return
    signatures = {
        ".pdf": head.startswith(b"%PDF-"),
        ".png": head.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": head.startswith(b"\xff\xd8\xff"),
        ".jpeg": head.startswith(b"\xff\xd8\xff"),
        ".webp": head.startswith(b"RIFF") and head[8:12] == b"WEBP",
        ".xls": head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
        ".doc": head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
        ".ppt": head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
        ".xlsx": head.startswith(b"PK\x03\x04"),
        ".docx": head.startswith(b"PK\x03\x04"),
        ".pptx": head.startswith(b"PK\x03\x04"),
        ".txt": b"\x00" not in head or head.startswith((b"\xff\xfe", b"\xfe\xff")),
        ".csv": b"\x00" not in head or head.startswith((b"\xff\xfe", b"\xfe\xff")),
    }
    if not signatures.get(extension, False):
        raise AttachmentError(
            "O conteúdo do arquivo não corresponde ao formato informado.",
            "invalid_file_content",
        )


class _XMLAttachmentTarget:
    """Validate syntax without constructing a document tree in memory."""

    def start(self, tag, attributes):
        pass

    def end(self, tag):
        pass

    def data(self, data):
        pass

    def doctype(self, name, public_id, system_id):
        raise ValueError("DTD is not supported for attachments")

    def close(self):
        pass


def _validate_xml(chunks, expected_size):
    parser = etree.XMLParser(
        target=_XMLAttachmentTarget(),
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        huge_tree=False,
        recover=False,
    )
    total = 0
    try:
        for chunk in chunks:
            total += len(chunk)
            if total > expected_size:
                raise AttachmentError(
                    "O arquivo recebido não corresponde ao envio autorizado.",
                    "upload_mismatch",
                )
            parser.feed(chunk)
        parser.close()
    except (etree.XMLSyntaxError, ValueError) as exc:
        if isinstance(exc, AttachmentError):
            raise
        raise AttachmentError(
            "Arquivo XML inválido. Envie um XML bem formado, sem declaração DTD.",
            "invalid_file_content",
        ) from None
    if total != expected_size:
        raise AttachmentError(
            "O arquivo recebido não corresponde ao envio autorizado.", "upload_mismatch"
        )


def audit_attachment(scope, row, user, *, deleted=False):
    data = serialize(row)
    event = record_audit_event(
        actor=user,
        module="scopes",
        action="scope.attachment_deleted" if deleted else "scope.attachment_uploaded",
        entity_type="scope",
        entity_id=scope.id,
        title="Anexo removido" if deleted else "Anexo adicionado",
        summary=row.original_name,
        details={"attachment": data},
    )
    # Different entity type prevents an unrelated scope-history reversal restoring files.
    add_audit_change(
        event,
        entity_type="scope_attachment",
        entity_id=row.id,
        scope_id=scope.id,
        client_id=scope.client_id,
        before_state=data if deleted else None,
        after_state=None if deleted else data,
    )


def complete_upload(scope, row, user):
    if row.status == "ready":
        return row
    if row.status != "pending" or row.expires_at <= datetime.utcnow():
        raise AttachmentError(
            "Este envio expirou ou foi cancelado. Selecione o arquivo novamente.",
            "upload_expired",
            410,
        )
    storage = attachment_storage()
    info = storage.inspect(row)
    _validate_content(row, info)
    if PurePosixPath(row.original_name).suffix.lower() == ".xml":
        _validate_xml(storage.read_chunks(row, info["generation"]), row.size_bytes)
    row.generation = storage.promote(row, info["generation"])
    row.status, row.uploaded_at = "ready", datetime.utcnow()
    audit_attachment(scope, row, user)
    return row


def remove_attachment(scope, row, user):
    if row.status == "deleted":
        return
    if row.status == "ready":
        audit_attachment(scope, row, user, deleted=True)
    row.status, row.deleted_at = "deleted", datetime.utcnow()


def detach_scope_attachments(scope):
    for row in ScopeAttachment.query.filter_by(scope_id=scope.id).all():
        row.scope_id = None
        row.status, row.deleted_at = "deleted", datetime.utcnow()


def try_cleanup(row, *, pending_only=False):
    try:
        storage = attachment_storage()
        if pending_only:
            storage.delete_pending(row)
        else:
            storage.purge(row)
            row.purged_at = datetime.utcnow()
            db.session.commit()
        return True
    except Exception:
        db.session.rollback()
        current_app.logger.warning("Attachment cleanup deferred: %s", row.id)
        return False
