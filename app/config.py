import os
from pathlib import Path

from .database_config import database_settings

DEFAULT_NFE_XSD_PATH = (
    Path(__file__).resolve().parent
    / "resources"
    / "nfe_schemas"
    / "PL_010e_v1.02"
    / "nfe_v4.00.xsd"
)


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "supersecretkey")
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "https://www.portalcl.online").split(",")
        if origin.strip()
    ]
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SQLALCHEMY_DATABASE_URI, SQLALCHEMY_ENGINE_OPTIONS = database_settings()

    JWT_ACCESS_EXPIRES_SECONDS = int(os.getenv("JWT_ACCESS_EXPIRES_SECONDS", "3600"))
    JWT_REFRESH_EXPIRES_SECONDS = int(os.getenv("JWT_REFRESH_EXPIRES_SECONDS", "604800"))
    NFE_XSD_PATH = os.getenv("NFE_XSD_PATH", str(DEFAULT_NFE_XSD_PATH))
    SCOPE_ATTACHMENTS_BUCKET = os.getenv("SCOPE_ATTACHMENTS_BUCKET", "")
    SCOPE_ATTACHMENTS_SIGNER_EMAIL = os.getenv("SCOPE_ATTACHMENTS_SIGNER_EMAIL", "")
    SCOPE_ATTACHMENTS_MAX_BYTES = int(
        os.getenv("SCOPE_ATTACHMENTS_MAX_BYTES", str(25 * 1024 * 1024))
    )
    SCOPE_ATTACHMENTS_MAX_BATCH = int(os.getenv("SCOPE_ATTACHMENTS_MAX_BATCH", "10"))
    SCOPE_ATTACHMENTS_MAX_FILES = int(os.getenv("SCOPE_ATTACHMENTS_MAX_FILES", "100"))
