from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
import json

from app.services.database import get_db
from app.middleware.tenant import get_verified_tenant, verify_tenant
from app.models import DocumentCreate, DocumentResponse, DocumentIndexResponse
from app.services.document_service import DocumentService
from app.models.database import Document, DocumentStatus

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "",
    response_model=DocumentIndexResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Index a new document",
    description="Create a new document and queue it for indexing. Returns immediately with 202 Accepted."
)
async def create_document(
    request: Request,
    document: DocumentCreate,
    tenant_id: str = Depends(get_verified_tenant),
    db: AsyncSession = Depends(get_db)
):
    """Index a new document."""
    # Get document service from request state (set in main.py)
    doc_service: DocumentService = request.app.state.document_service

    response = await doc_service.create_document(db, tenant_id, document)

    # Add rate limit headers
    if hasattr(request.state, "rate_limit_headers"):
        for k, v in request.state.rate_limit_headers.items():
            request.state.rate_limit_headers[k] = v

    return response


@router.get(
    "/{doc_id}",
    response_model=DocumentResponse,
    summary="Retrieve document by ID",
    description="Get full document details including content from Elasticsearch."
)
async def get_document(
    request: Request,
    doc_id: str,
    tenant_id: str = Depends(get_verified_tenant),
    db: AsyncSession = Depends(get_db)
):
    """Retrieve a document by ID."""
    doc_service: DocumentService = request.app.state.document_service

    document = await doc_service.get_document(db, tenant_id, doc_id)
    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found"
        )

    return document


@router.delete(
    "/{doc_id}",
    response_model=DocumentIndexResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Delete a document",
    description="Queue a document for deletion. Returns immediately with 202 Accepted."
)
async def delete_document(
    request: Request,
    doc_id: str,
    tenant_id: str = Depends(get_verified_tenant),
    db: AsyncSession = Depends(get_db)
):
    """Delete a document."""
    doc_service: DocumentService = request.app.state.document_service

    response = await doc_service.delete_document(db, tenant_id, doc_id)
    return response


@router.get(
    "",
    response_model=List[DocumentResponse],
    summary="List documents",
    description="List documents for the current tenant with pagination."
)
async def list_documents(
    request: Request,
    page: int = 1,
    size: int = 20,
    tenant_id: str = Depends(get_verified_tenant),
    db: AsyncSession = Depends(get_db)
):
    """List documents for tenant."""
    from sqlalchemy import select
    doc_service: DocumentService = request.app.state.document_service

    result = await db.execute(
        select(Document)
        .where(Document.tenant_id == tenant_id)
        .order_by(Document.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    documents = result.scalars().all()

    responses = []
    for doc in documents:
        es_doc = await doc_service.search.get_document(tenant_id, doc.id)
        content = es_doc.get("content") if es_doc else None
        responses.append(DocumentResponse(
            id=doc.id,
            title=doc.title,
            content=content,
            metadata=doc.metadata,
            status=doc.status,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
            indexed_at=doc.indexed_at
        ))

    return responses