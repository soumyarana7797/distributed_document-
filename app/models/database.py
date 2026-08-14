from sqlalchemy import Column, String, DateTime, JSON, Text, Index, ForeignKey, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import declarative_base, relationship
from datetime import datetime
import enum
import uuid

Base = declarative_base()


class DocumentStatus(str, enum.Enum):
    INDEXING = "indexing"
    INDEXED = "indexed"
    FAILED = "failed"
    DELETING = "deleting"
    DELETED = "deleted"


class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(String(100), primary_key=True)
    name = Column(String(255), nullable=False)
    api_key_hash = Column(String(255), nullable=False)
    is_active = Column(String(10), default="true")  # Using string for simplicity
    rate_limit_requests = Column(String(10), default="100")
    rate_limit_window = Column(String(10), default="60")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    documents = relationship("Document", back_populates="tenant", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(100), primary_key=True)
    tenant_id = Column(String(100), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    content_hash = Column(String(64), nullable=False)  # SHA256
    metadata = Column(JSON, default=dict)
    status = Column(SQLEnum(DocumentStatus), default=DocumentStatus.INDEXING, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    indexed_at = Column(DateTime, nullable=True)

    tenant = relationship("Tenant", back_populates="documents")

    __table_args__ = (
        Index('idx_documents_tenant_status', 'tenant_id', 'status'),
        Index('idx_documents_tenant_created', 'tenant_id', 'created_at'),
    )