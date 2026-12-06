"""Private GCS storage. Upload grants can only write disposable staging objects."""

from datetime import timedelta
from urllib.parse import quote

import google.auth
from flask import current_app
from google.api_core.exceptions import NotFound, PreconditionFailed
from google.auth.credentials import Signing
from google.auth.transport.requests import Request
from google.cloud import storage


class AttachmentError(ValueError):
    def __init__(self, message, code="invalid_attachment", status=400):
        super().__init__(message)
        self.code, self.status = code, status


class GCSAttachmentStorage:
    def __init__(self):
        self.credentials, project = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        self.client = storage.Client(project=project, credentials=self.credentials)

    def _signing(self):
        if isinstance(self.credentials, Signing):
            return {}
        if not self.credentials.valid:
            self.credentials.refresh(Request())
        email = current_app.config.get("SCOPE_ATTACHMENTS_SIGNER_EMAIL") or getattr(
            self.credentials, "service_account_email", None
        )
        if not email or email == "default":
            raise AttachmentError(
                "Envio de anexos indisponível no momento.", "storage_unavailable", 503
            )
        return {"service_account_email": email, "access_token": self.credentials.token}

    def upload_grant(self, row):
        # GCS enforces the file size/type before accepting the multipart upload.
        return self.client.generate_signed_post_policy_v4(
            row.bucket,
            row.upload_key,
            expiration=timedelta(minutes=10),
            fields={
                "Content-Type": row.content_type,
                "Cache-Control": "private, no-store",
                "success_action_status": "201",
            },
            conditions=[
                {"Content-Type": row.content_type},
                {"Cache-Control": "private, no-store"},
                {"success_action_status": "201"},
                ["content-length-range", row.size_bytes, row.size_bytes],
            ],
            **self._signing(),
        )

    def inspect(self, row):
        source = self.client.bucket(row.bucket).blob(row.upload_key)
        try:
            source.reload(timeout=20, retry=None)
            head = source.download_as_bytes(
                start=0,
                end=511,
                if_generation_match=source.generation,
                timeout=20,
                retry=None,
            )
        except NotFound:
            raise AttachmentError(
                "O envio ainda não foi concluído. Tente novamente.",
                "upload_missing",
                409,
            )
        return {
            "size": source.size,
            "content_type": source.content_type,
            "generation": str(source.generation),
            "head": head,
        }

    def read_chunks(self, row, generation):
        blob = self.client.bucket(row.bucket).blob(
            row.upload_key, generation=int(generation)
        )
        with blob.open(
            "rb",
            chunk_size=64 * 1024,
            if_generation_match=int(generation),
            raw_download=True,
            timeout=20,
            retry=None,
        ) as stream:
            while chunk := stream.read(64 * 1024):
                yield chunk

    def promote(self, row, generation):
        bucket = self.client.bucket(row.bucket)
        source = bucket.blob(row.upload_key, generation=int(generation))
        try:
            target = bucket.copy_blob(
                source,
                bucket,
                row.object_key,
                preserve_acl=False,
                if_generation_match=0,
                if_source_generation_match=int(generation),
                timeout=30,
                retry=None,
            )
        except PreconditionFailed:
            # A previous request may have copied the file but lost its DB commit.
            source.reload(timeout=20, retry=None)
            target = bucket.blob(row.object_key)
            target.reload(timeout=20, retry=None)
            if (source.crc32c, source.size, source.content_type) != (
                target.crc32c,
                target.size,
                target.content_type,
            ):
                raise AttachmentError(
                    "Não foi possível confirmar o arquivo. Reenvie-o.",
                    "upload_conflict",
                    409,
                )
        return str(target.generation)

    def download_grant(self, row, *, preview=False):
        filename = quote(row.original_name, safe="")
        disposition = "inline" if preview else "attachment"
        return (
            self.client.bucket(row.bucket)
            .blob(row.object_key)
            .generate_signed_url(
                version="v4",
                expiration=timedelta(minutes=5),
                method="GET",
                generation=row.generation,
                response_type=row.content_type,
                response_disposition=f"{disposition}; filename*=UTF-8''{filename}",
                **self._signing(),
            )
        )

    def delete_pending(self, row):
        try:
            self.client.bucket(row.bucket).blob(row.upload_key).delete(
                timeout=20, retry=None
            )
        except NotFound:
            pass

    def purge(self, row):
        self.delete_pending(row)
        # A failed confirmation can leave a promoted object without a DB generation.
        try:
            target = self.client.bucket(row.bucket).blob(row.object_key)
            if row.generation:
                target.delete(
                    if_generation_match=int(row.generation), timeout=20, retry=None
                )
            else:
                target.delete(timeout=20, retry=None)
        except NotFound:
            pass


def attachment_storage():
    key = "scope_attachment_storage"
    if key not in current_app.extensions:
        current_app.extensions[key] = GCSAttachmentStorage()
    return current_app.extensions[key]
