from elasticsearch import AsyncElasticsearch
from elasticsearch.exceptions import NotFoundError, RequestError
from app.config import get_settings
from app.models import DocumentCreate, DocumentResponse, SearchRequest, SearchHit, SearchResponse
from typing import Optional, Dict, Any, List
import hashlib
import logging
import time

logger = logging.getLogger(__name__)
settings = get_settings()


class SearchService:
    def __init__(self):
        self.client: Optional[AsyncElasticsearch] = None
        self.index_prefix = "tenant_"

    async def initialize(self):
        """Initialize Elasticsearch client."""
        self.client = AsyncElasticsearch(
            settings.elasticsearch_url,
            request_timeout=30,
            max_retries=3,
            retry_on_timeout=True,
        )
        # Test connection
        await self.client.info()
        logger.info("Elasticsearch connected")

    async def close(self):
        """Close Elasticsearch client."""
        if self.client:
            await self.client.close()

    def _get_index_name(self, tenant_id: str) -> str:
        """Get index name for tenant."""
        return f"{self.index_prefix}{tenant_id}_documents"

    def _get_content_hash(self, content: str) -> str:
        """Generate SHA256 hash of content."""
        return hashlib.sha256(content.encode()).hexdigest()

    async def _ensure_index(self, tenant_id: str):
        """Create index if it doesn't exist."""
        index_name = self._get_index_name(tenant_id)
        if not await self.client.indices.exists(index=index_name):
            mapping = {
                "settings": {
                    "number_of_shards": settings.es_shards,
                    "number_of_replicas": settings.es_replicas,
                    "refresh_interval": "1s",
                    "analysis": {
                        "analyzer": {
                            "default": {
                                "type": "standard",
                                "stopwords": "_english_"
                            }
                        }
                    }
                },
                "mappings": {
                    "properties": {
                        "title": {
                            "type": "text",
                            "analyzer": "standard",
                            "fields": {
                                "keyword": {"type": "keyword"}
                            }
                        },
                        "content": {
                            "type": "text",
                            "analyzer": "standard"
                        },
                        "metadata": {
                            "type": "object",
                            "dynamic": True
                        },
                        "created_at": {
                            "type": "date"
                        },
                        "updated_at": {
                            "type": "date"
                        }
                    }
                }
            }
            await self.client.indices.create(index=index_name, body=mapping)
            logger.info(f"Created index: {index_name}")

    async def index_document(
        self,
        tenant_id: str,
        doc_id: str,
        document: DocumentCreate,
        content_hash: str,
        created_at: str,
        updated_at: str
    ) -> bool:
        """Index a document in Elasticsearch."""
        await self._ensure_index(tenant_id)
        index_name = self._get_index_name(tenant_id)

        doc_body = {
            "title": document.title,
            "content": document.content,
            "metadata": document.metadata,
            "created_at": created_at,
            "updated_at": updated_at
        }

        try:
            await self.client.index(
                index=index_name,
                id=doc_id,
                document=doc_body,
                refresh="wait_for"  # Wait for refresh to make it searchable immediately
            )
            return True
        except Exception as e:
            logger.error(f"Failed to index document {doc_id}: {e}")
            return False

    async def search(
        self,
        tenant_id: str,
        request: SearchRequest
    ) -> SearchResponse:
        """Search documents."""
        start_time = time.time()
        index_name = self._get_index_name(tenant_id)

        # Check if index exists
        if not await self.client.indices.exists(index=index_name):
            return SearchResponse(
                query=request.q,
                total_hits=0,
                page=request.page,
                size=request.size,
                took_ms=int((time.time() - start_time) * 1000),
                results=[]
            )

        # Build query
        must_queries = [
            {
                "multi_match": {
                    "query": request.q,
                    "fields": ["title^3", "content"],
                    "type": "best_fields",
                    "fuzziness": "AUTO",
                    "minimum_should_match": "75%"
                }
            }
        ]

        # Add filters if provided
        filter_queries = []
        if request.filters:
            for key, value in request.filters.items():
                filter_queries.append({"term": {f"metadata.{key}": value}})

        body = {
            "query": {
                "bool": {
                    "must": must_queries,
                    "filter": filter_queries
                }
            },
            "from": (request.page - 1) * request.size,
            "size": request.size,
            "highlight": {
                "fields": {
                    "content": {"fragment_size": 150, "number_of_fragments": 3},
                    "title": {"fragment_size": 150, "number_of_fragments": 1}
                },
                "pre_tags": ["<em>"],
                "post_tags": ["</em>"]
            },
            "_source": ["title", "metadata", "created_at"]
        }

        try:
            response = await self.client.search(index=index_name, body=body)
            took_ms = int((time.time() - start_time) * 1000)

            hits = response["hits"]["hits"]
            total = response["hits"]["total"]["value"]

            results = []
            for hit in hits:
                source = hit["_source"]
                highlight = hit.get("highlight", {})
                snippet = ""
                if "content" in highlight:
                    snippet = " ... ".join(highlight["content"][:2])
                elif "title" in highlight:
                    snippet = " ... ".join(highlight["title"][:1])
                else:
                    # Fallback to first 200 chars of content
                    content = source.get("content", "")
                    snippet = content[:200] + "..." if len(content) > 200 else content

                results.append(SearchHit(
                    id=hit["_id"],
                    title=source["title"],
                    snippet=snippet,
                    score=hit["_score"],
                    metadata=source.get("metadata", {}),
                    highlight=highlight if highlight else None
                ))

            return SearchResponse(
                query=request.q,
                total_hits=total,
                page=request.page,
                size=request.size,
                took_ms=took_ms,
                results=results
            )

        except Exception as e:
            logger.error(f"Search failed: {e}")
            return SearchResponse(
                query=request.q,
                total_hits=0,
                page=request.page,
                size=request.size,
                took_ms=int((time.time() - start_time) * 1000),
                results=[]
            )

    async def get_document(self, tenant_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
        """Get document from Elasticsearch."""
        index_name = self._get_index_name(tenant_id)
        try:
            response = await self.client.get(index=index_name, id=doc_id)
            return response["_source"]
        except NotFoundError:
            return None
        except Exception as e:
            logger.error(f"Failed to get document {doc_id}: {e}")
            return None

    async def delete_document(self, tenant_id: str, doc_id: str) -> bool:
        """Delete document from Elasticsearch."""
        index_name = self._get_index_name(tenant_id)
        try:
            await self.client.delete(index=index_name, id=doc_id, refresh="wait_for")
            return True
        except NotFoundError:
            return True  # Already deleted
        except Exception as e:
            logger.error(f"Failed to delete document {doc_id}: {e}")
            return False

    async def health_check(self) -> Dict[str, Any]:
        """Check Elasticsearch health."""
        try:
            start = time.time()
            health = await self.client.cluster.health()
            latency = int((time.time() - start) * 1000)
            return {
                "status": "healthy" if health["status"] in ["green", "yellow"] else "unhealthy",
                "latency_ms": latency,
                "cluster_status": health["status"]
            }
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}