from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import Enum


class DocumentStatus(str, Enum):
    INDEXING = "indexing"
    INDEXED = "indexed"
    FAILED = "failed"
    DELETING = "deleting"
    DELETED = "deleted"


class DocumentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    content: str = Field(..., min_length=1)
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class DocumentResponse(BaseModel):
    id: str
    title: str
    content: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    status: DocumentStatus
    created_at: datetime
    updated_at: datetime
    indexed_at: Optional[datetime] = None


class DocumentIndexResponse(BaseModel):
    id: str
    status: DocumentStatus
    message: str


class SearchRequest(BaseModel):
    q: str = Field(..., min_length=1, description="Search query")
    page: int = Field(default=1, ge=1)
    size: int = Field(default=10, ge=1, le=100)
    filters: Optional[Dict[str, Any]] = None


class SearchHit(BaseModel):
    id: str
    title: str
    snippet: str
    score: float
    metadata: Dict[str, Any] = Field(default_factory=dict)
    highlight: Optional[Dict[str, List[str]]] = None


class SearchResponse(BaseModel):
    query: str
    total_hits: int
    page: int
    size: int
    took_ms: int
    results: List[SearchHit]


class HealthDependency(BaseModel):
    status: str
    latency_ms: Optional[int] = None
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    timestamp: datetime
    version: str
    dependencies: Dict[str, HealthDependency]


class TenantInfo(BaseModel):
    id: str
    name: str
    is_active: bool
    rate_limit_requests: int
    rate_limit_window: int
    created_at: datetime