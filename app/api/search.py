from fastapi import APIRouter, Depends, Request, Query
from typing import Optional, Dict, Any
import json

from app.middleware.tenant import get_verified_tenant
from app.models import SearchRequest, SearchResponse
from app.services.document_service import DocumentService

router = APIRouter(prefix="/search", tags=["search"])


@router.get(
    "",
    response_model=SearchResponse,
    summary="Search documents",
    description="Full-text search across tenant's documents with relevance ranking, highlighting, and filtering."
)
async def search_documents(
    request: Request,
    q: str = Query(..., min_length=1, description="Search query string"),
    page: int = Query(default=1, ge=1, description="Page number"),
    size: int = Query(default=10, ge=1, le=100, description="Results per page"),
    filters: Optional[str] = Query(default=None, description="JSON filter object, e.g. '{\"department\": \"finance\"}'"),
    tenant_id: str = Depends(get_verified_tenant)
):
    """Search documents."""
    doc_service: DocumentService = request.app.state.document_service

    # Parse filters
    filter_dict = None
    if filters:
        try:
            filter_dict = json.loads(filters)
        except json.JSONDecodeError:
            from fastapi import HTTPException
            raise HTTPException(
                status_code=400,
                detail="Invalid filters JSON"
            )

    search_request = SearchRequest(
        q=q,
        page=page,
        size=size,
        filters=filter_dict
    )

    response = await doc_service.search_documents(tenant_id, search_request)
    return response


@router.post(
    "",
    response_model=SearchResponse,
    summary="Search documents (POST)",
    description="Full-text search with complex filters via POST body."
)
async def search_documents_post(
    request: Request,
    search_request: SearchRequest,
    tenant_id: str = Depends(get_verified_tenant)
):
    """Search documents via POST."""
    doc_service: DocumentService = request.app.state.document_service

    response = await doc_service.search_documents(tenant_id, search_request)
    return response