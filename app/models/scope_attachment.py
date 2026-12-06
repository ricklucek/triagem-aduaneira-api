from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.dialects.postgresql import UUID

from app.extensions import Base
from app.models.utils import uuid_pk


class ScopeAttachment(Base):
    __tablename__ = "scope_attachments"

    id = uuid_pk()
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    # Keep the storage tombstone after scope deletion, until cleanup succeeds.
    scope_id = Column(
        UUID(as_uuid=True), ForeignKey("scopes.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_by_name = Column(String(255), nullable=False)
    original_name = Column(String(255), nullable=False)
    content_type = Column(String(128), nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    bucket = Column(String(255), nullable=False)
    upload_key = Column(String(1024), nullable=False, unique=True)
    object_key = Column(String(1024), nullable=False, unique=True)
    generation = Column(String(32), nullable=True)
    status = Column(String(16), nullable=False, default="pending")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    uploaded_at = Column(DateTime, nullable=True)
    deleted_at = Column(DateTime, nullable=True)
    purged_at = Column(DateTime, nullable=True)

    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_scope_attachment_size"),
        CheckConstraint(
            "status IN ('pending', 'ready', 'deleted')",
            name="ck_scope_attachment_status",
        ),
        Index("ix_scope_attachments_scope_status", "scope_id", "status"),
        Index("ix_scope_attachments_cleanup", "status", "expires_at", "purged_at"),
    )
