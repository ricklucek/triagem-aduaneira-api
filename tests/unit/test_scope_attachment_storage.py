import base64
import json
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask
from google.cloud import storage
from google.oauth2.service_account import Credentials

from app.services.scope_attachment_storage import GCSAttachmentStorage


def test_real_sdk_generates_constrained_post_policy_and_generation_pinned_download():
    # Local signing only: exercise the actual SDK without a Google account or network.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    credentials = Credentials.from_service_account_info(
        {
            "type": "service_account",
            "project_id": "attachments-test",
            "private_key_id": "local-test-key",
            "client_email": "test@attachments-test.iam.gserviceaccount.com",
            "token_uri": "https://oauth2.googleapis.com/token",
            "private_key": key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
        }
    )
    backend = GCSAttachmentStorage.__new__(GCSAttachmentStorage)
    backend.credentials = credentials
    backend.client = storage.Client(project="attachments-test", credentials=credentials)
    row = SimpleNamespace(
        bucket="private-test-bucket",
        upload_key="pending/org/scope/id.pdf",
        object_key="scopes/org/scope/id.pdf",
        content_type="application/pdf",
        size_bytes=123,
        original_name="Declaração.pdf",
        generation="42",
    )
    app = Flask(__name__)
    with app.app_context():
        grant = backend.upload_grant(row)
        assert grant["url"].startswith("https://")
        policy = json.loads(base64.b64decode(grant["fields"]["policy"]))
        assert ["content-length-range", 123, 123] in policy["conditions"]
        assert {"key": row.upload_key} in policy["conditions"]
        assert {"Content-Type": "application/pdf"} in policy["conditions"]
        assert grant["fields"]["Content-Type"] == "application/pdf"
        assert grant["fields"]["Cache-Control"] == "private, no-store"
        url = backend.download_grant(row)
        query = parse_qs(urlparse(url).query)
        assert query["generation"] == ["42"]
        assert query["X-Goog-Expires"] == ["300"]
        assert query["response-content-disposition"][0].startswith("attachment;")
        assert "scopes/org/scope/id.pdf" in urlparse(url).path
        assert "pending/" not in url


def test_metadata_credentials_use_iam_signing_without_private_key():
    backend = GCSAttachmentStorage.__new__(GCSAttachmentStorage)
    backend.credentials = SimpleNamespace(
        valid=True, token="test-token", service_account_email="runtime@example.invalid"
    )
    app = Flask(__name__)
    with app.app_context():
        assert backend._signing() == {
            "service_account_email": "runtime@example.invalid",
            "access_token": "test-token",
        }


def test_streamed_validation_reads_bounded_chunks_from_the_pinned_generation():
    backend = GCSAttachmentStorage.__new__(GCSAttachmentStorage)
    backend.client = Mock()
    content = b"<documento>" + b"a" * (150 * 1024) + b"</documento>"
    blob = backend.client.bucket.return_value.blob.return_value
    blob.open.return_value = BytesIO(content)
    row = SimpleNamespace(bucket="private-bucket", upload_key="pending/file.xml")
    chunks = list(backend.read_chunks(row, "123"))
    assert b"".join(chunks) == content
    assert len(chunks) > 1 and max(map(len, chunks)) <= 64 * 1024
    backend.client.bucket.return_value.blob.assert_called_once_with(
        "pending/file.xml", generation=123
    )
    assert blob.open.call_args.kwargs["if_generation_match"] == 123
