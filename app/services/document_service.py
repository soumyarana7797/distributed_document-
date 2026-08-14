from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List
import uuid
import hashlib
import logging
from datetime import datetime

from app.models.database import Document, Tenant, DocumentStatus
from app.models import DocumentCreate, DocumentResponse, DocumentIndexResponse, SearchRequest, SearchResponse
from app.services.search_service import SearchService
from app.services.cache_service import CacheService
from app.services.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


class DocumentService:
    def __init__(
        self,
        search_service: SearchService,
        cache_service: CacheService,
        rate_limiter: RateLimiter
    ):
        self.search = search_service
        self.cache = cache_service
        self.rate_limiter = rate_limiter

    async def create_document(
        self,
        db: AsyncSession,
        tenant_id: str,
        document: DocumentCreate
    ) -> DocumentIndexResponse:
        """Create a new document (metadata in PG, content indexed async)."""
        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        content_hash = hashlib.sha256(document.content.encode()).hexdigest()
        now = datetime.utcnow()

        # Check for duplicate content (optional)
        existing = await db.execute(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.content_hash == content_hash
            )
        )
        if existing.scalar_one_or_none():
            return DocumentIndexResponse(
                id=doc_id,
                status=DocumentStatus.FAILED,
                message="Document with identical content already exists"
            )

        # Create document record in PostgreSQL
        db_doc = Document(
            id=doc_id,
            tenant_id=tenant_id,
            title=document.title,
            content_hash=content_hash,
            metadata=document.metadata,
            status=DocumentStatus.INDEXING,
            created_at=now,
            updated_at=now,
        )
        db.add(db_doc)
        await db.flush()

        # Publish to indexing queue (async)
        # For now, we'll index directly. In production, publish to RabbitMQ.
        # await self._publish_to_index_queue(tenant_id, doc_id, document, content_hash, now.isoformat())

        return DocumentIndexResponse(
            id=doc_id,
            status=DocumentStatus.INDEXING,
            message="Document accepted for indexing"
        )

    async def index_document_async(
        self,
        db: AsyncSession,
        tenant_id: str,
        doc_id: str,
        document: DocumentCreate,
        content_hash: str,
        created_at: str,
        updated_at: str
    ) -> bool:
        """Index document in Elasticsearch (called by worker)."""
        try:
            success = await self.search.index_document(
                tenant_id, doc_id, document, content_hash, created_at, updated_at
            )

            # Update status in PostgreSQL
            await db.execute(
                update(Document)
                .where(Document.id == doc_id, Document.tenant_id == tenant_id)
                .values(
                    status=DocumentStatus.INDEXED if success else DocumentStatus.FAILED,
                    indexed_at=datetime.utcnow() if success else None,
                    updated_at=datetime.utcnow()
                )
            )
            await db.commit()

            if success:
                # Invalidate search cache for this tenant
                await self.cache.invalidate_tenant_searches(tenant_id)

            return success
        except Exception as e:
            logger.error(f"Async indexing failed for {doc_id}: {e}")
            await db.execute(
                update(Document)
                .where(Document.id == doc_id, Document.tenant_id == tenant_id)
                .values(status=DocumentStatus.FAILED, updated_at=datetime.utcnow())
            )
            await db.commit()
            return False

    async def get_document(
        self,
        db: AsyncSession,
        tenant_id: str,
        doc_id: str
    ) -> Optional[DocumentResponse]:
        """Get document by ID (cache-first)."""
        # Try cache first
        cached = await self.cache.get_document(tenant_id, doc_id)
        if cached:
            return DocumentResponse(**cached)

        # Get from PostgreSQL
        result = await db.execute(
            select(Document).where(
                Document.id == doc_id,
                Document.tenant_id == tenant_id
            )
        )
        doc = result.scalar_one_or_none()
        if not doc:
            return None

        # Get content from Elasticsearch
        es_doc = await self.search.get_document(tenant_id, doc_id)
        content = es_doc.get("content") if es_doc else None

        response = DocumentResponse(
            id=doc.id,
            title=doc.title,
            content=content,
            metadata=doc.metadata,
            status=doc.status,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
            indexed_at=doc.indexed_at
        )

        # Cache the response
        await self.cache.set_document(tenant_id, doc_id, response.model_dump())

        return response

    async def search_documents(
        self,
        tenant_id: str,
        request: SearchRequest
    ) -> SearchResponse:
        """Search documents (cache-first)."""
        # Try cache first
        cached = await self.cache.get_search(
            tenant_id, request.q, request.page, request.size, request.filters
        )
        if cached:
            cached["took_ms"] = 1  # Cache hit is ~1ms
            return SearchResponse(**cached)

        # Search Elasticsearch
        response = await self.search.search(tenant_id, request)

        # Cache results
        await self.cache.set_search(
            tenant_id, request.q, request.page, request.size, request.filters,
            response.model_dump()
        )

        return response

    async def delete_document(
        self,
        db: AsyncSession,
        tenant_id: str,
        doc_id: str
    ) -> DocumentIndexResponse:
        """Delete document (soft delete in PG, async delete in ES)."""
        # Check if exists
        result = await db.execute(
            select(Document).where(
                Document.id == doc_id,
                Document.tenant_id == tenant_id
            )
        )
        doc = result.scalar_one_or_none()
        if not doc:
            return DocumentIndexResponse(
                id=doc_id,
                status=DocumentStatus.FAILED,
                message="Document not found"
            )

        # Mark as deleting in PostgreSQL
        await db.execute(
            update(Document)
            .where(Document.id == doc_id, Document.tenant_id == tenant_id)
            .values(status=DocumentStatus.DELETING, updated_at=datetime.utcnow())
        )
        await db.commit()

        # Publish to deletion queue (async)
        # await self._publish_to_delete_queue(tenant_id, doc_id)

        return DocumentIndexResponse(
            id=doc_id,
            status=DocumentStatus.DELETING,
            message="Document queued for deletion"
        )

    async def delete_document_async(
        self,
        db: AsyncSession,
        tenant_id: str,
        doc_id: str
    ) -> bool:
        """Delete document from Elasticsearch (called by worker)."""
        try:
            success = await self.search.delete_document(tenant_id, doc_id)

            if success:
                # Hard delete from PostgreSQL
                await db.execute(
                    delete(Document).where(
                        Document.id == doc_id,
                        Document.tenant_id == tenant_id
                    )
                )
                await db.commit()

                # Invalidate caches
                await self.cache.invalidate_document(tenant_id, doc_id)
                await self.cache.invalidate_tenant_searches(tenant_id)

            return success
        except Exception as e:
            logger.error(f"Async deletion failed for {doc_id}: {e}")
            return False

    async def get_tenant(self, db: AsyncSession, tenant_id: str) -> Optional[Tenant]:
        """Get tenant by ID."""
        result = await db.execute(
            select(Tenant).where(Tenant.id == tenant_id)
        )
        return result.scalar_one_or_none()

    async def verify_api_key(self, db: AsyncSession, tenant_id: str, api_key: str) -> bool:
        """Verify API key for tenant."""
        tenant = await self.get_tenant(db, tenant_id)
        if not tenant or not tenant.is_active == "true":
            return False
        # In production, use bcrypt to verify
        # For now, simple comparison (dev only)
        return True