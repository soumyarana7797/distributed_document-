# Distributed Document Search Service

A production-ready prototype of a distributed document search service capable of searching through millions of documents with sub-second response times. Demonstrates enterprise-grade architectural patterns including multi-tenancy, fault tolerance, and horizontal scalability.

## Architecture Overview

```
┌─────────────┐     ┌─────────────┐     ┌──────────────────┐
│   Client    │────▶│  API Gateway │────▶│  FastAPI Instances│
│  (Tenants)  │     │  (Rate Limit)│     │  (Horizontal Scale)│
└─────────────┘     └─────────────┘     └────────┬─────────┘
                                                  │
                    ┌─────────────────────────────┼─────────────────────────────┐
                    ▼                             ▼                             ▼
            ┌───────────────┐             ┌───────────────┐             ┌───────────────┐
            │ Elasticsearch │             │  PostgreSQL   │             │     Redis     │
            │   (Search)    │             │  (Metadata)   │             │   (Cache/RL)  │
            └───────────────┘             └───────────────┘             └───────────────┘
                    │                             │                             │
                    └─────────────────────────────┼─────────────────────────────┘
                                                  ▼
                                        ┌───────────────────┐
                                        │   RabbitMQ        │
                                        │  (Async Queue)    │
                                        └───────────────────┘
```

## Features

- **Full-text Search**: Elasticsearch-powered with relevance ranking, fuzzy matching, highlighting
- **Multi-tenancy**: Header-based isolation (`X-Tenant-ID`) with row-level security
- **Async Processing**: RabbitMQ for indexing/deletion queues with worker scaling
- **Caching**: Redis for search results, documents, and rate limiting
- **Rate Limiting**: Per-tenant sliding window with configurable limits
- **Health Checks**: Liveness, readiness, and dependency status endpoints
- **Observability**: Structured JSON logging, Prometheus metrics ready

## Quick Start

### Prerequisites
- Docker & Docker Compose
- Git

### Running the Service

```bash
# Clone and navigate
git clone git@github.com:soumyarana7797/distributed_document-.git
cd distributed_document-

# Start all services
docker-compose up -d

# Verify services are healthy
curl http://localhost:8000/health

# Run benchmarks (optional)
python scripts/benchmark.py
```

### Service URLs

| Service | URL |
|---------|-----|
| API | http://localhost:8000 |
| API Docs (Swagger) | http://localhost:8000/docs |
| Elasticsearch | http://localhost:9200 |
| RabbitMQ Management | http://localhost:15672 (docsearch/docsearch_dev) |
| PostgreSQL | localhost:5432 (docsearch/docsearch_dev) |
| Redis | localhost:6379 |

## API Usage

### Authentication
All requests require the `X-Tenant-ID` header. For development, use `tenant_dev`.

```bash
# Set tenant header
export TENANT_ID=tenant_dev
```

### Index a Document

```bash
curl -X POST http://localhost:8000/documents \
  -H "X-Tenant-ID: tenant_dev" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Q4 Financial Report",
    "content": "Revenue increased by 15% YoY driven by strong cloud growth...",
    "metadata": {
      "author": "john.doe@company.com",
      "department": "finance",
      "tags": ["quarterly", "finance", "2024"]
    }
  }'
```

**Response (202 Accepted):**
```json
{
  "id": "doc_abc123def456",
  "status": "indexing",
  "message": "Document accepted for indexing"
}
```

### Search Documents

```bash
# Simple search
curl "http://localhost:8000/search?q=financial+report" \
  -H "X-Tenant-ID: tenant_dev"

# With pagination and filters
curl "http://localhost:8000/search?q=revenue&page=1&size=20&filters={\"department\":\"finance\"}" \
  -H "X-Tenant-ID: tenant_dev"
```

**Response (200 OK):**
```json
{
  "query": "financial report",
  "total_hits": 42,
  "page": 1,
  "size": 10,
  "took_ms": 38,
  "results": [
    {
      "id": "doc_abc123def456",
      "title": "Q4 Financial Report",
      "snippet": "Revenue increased by <em>15%</em> YoY driven by...",
      "score": 12.45,
      "metadata": {
        "author": "john.doe@company.com",
        "department": "finance"
      },
      "highlight": {
        "content": ["Revenue increased by <em>15%</em> YoY driven by..."]
      }
    }
  ]
}
```

### Get Document

```bash
curl http://localhost:8000/documents/doc_abc123def456 \
  -H "X-Tenant-ID: tenant_dev"
```

### Delete Document

```bash
curl -X DELETE http://localhost:8000/documents/doc_abc123def456 \
  -H "X-Tenant-ID: tenant_dev"
```

### Health Checks

```bash
# Full health check
curl http://localhost:8000/health

# Readiness probe (for Kubernetes)
curl http://localhost:8000/health/ready

# Liveness probe (for Kubernetes)
curl http://localhost:8000/health/live
```

## Project Structure

```
.
├── docker-compose.yml          # Multi-service orchestration
├── Dockerfile                  # API service image
├── Dockerfile.worker           # Worker image
├── requirements.txt            # Python dependencies
├── scripts/
│   ├── init-db.sql            # Database schema
│   └── benchmark.py           # Performance benchmark
├── docs/
│   ├── ARCHITECTURE.md        # Architecture design document
│   ├── PRODUCTION_READINESS.md # Production readiness analysis
│   └── EXPERIENCE.md          # Experience showcase
└── app/
    ├── main.py                # FastAPI application
    ├── config.py              # Configuration
    ├── models/                # Pydantic & SQLAlchemy models
    ├── services/
    │   ├── search_service.py  # Elasticsearch operations
    │   ├── cache_service.py   # Redis caching
    │   ├── rate_limiter.py    # Rate limiting
    │   ├── document_service.py # Business logic
    │   └── database.py        # Database session
    ├── api/
    │   ├── documents.py       # Document CRUD endpoints
    │   ├── search.py          # Search endpoints
    │   └── health.py          # Health check endpoints
    ├── middleware/
    │   └── tenant.py          # Tenant extraction & validation
    └── workers/
        ├── indexer.py         # Async indexing worker
        └── deleter.py         # Async deletion worker
```

## Configuration

Key environment variables (in `docker-compose.yml`):

| Variable | Default | Description |
|----------|---------|-------------|
| `RATE_LIMIT_REQUESTS` | 100 | Requests per window per tenant |
| `RATE_LIMIT_WINDOW` | 60 | Rate limit window (seconds) |
| `CACHE_TTL_SEARCH` | 60 | Search cache TTL (seconds) |
| `CACHE_TTL_DOCUMENT` | 300 | Document cache TTL (seconds) |
| `ES_SHARDS` | 5 | Elasticsearch primary shards per index |
| `ES_REPLICAS` | 1 | Elasticsearch replicas per index |

## Scaling

### Horizontal Scaling
- **API**: Increase `deploy.replicas` in docker-compose or use Kubernetes HPA
- **Indexers**: Scale `indexer` service replicas based on queue depth
- **Elasticsearch**: Add data nodes, increase shards per index
- **Redis**: Use Redis Cluster for sharding
- **PostgreSQL**: Read replicas for search metadata queries

### Tenant Isolation
- Each tenant gets dedicated Elasticsearch index: `tenant_{tenant_id}_documents`
- PostgreSQL Row-Level Security enforces tenant boundaries
- Redis keys prefixed with `tenant:{tenant_id}:`
- Rate limits configured per tenant in database

## Testing

```bash
# Run unit tests
docker-compose exec api pytest tests/ -v

# Run benchmark
python scripts/benchmark.py
```

## Production Readiness

See [PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md) for detailed analysis covering:
- Scalability (100x growth)
- Resilience (circuit breakers, retries, failover)
- Security (auth, encryption, API security)
- Observability (metrics, logging, tracing)
- Performance optimization
- Operations (deployment, backup, SLA)

## Experience Showcase

See [EXPERIENCE.md](docs/EXPERIENCE.md) for enterprise experience examples.

## License

MIT License - See LICENSE file for details.