# Distributed Document Search Service - Architecture Design

## 1. High-Level System Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              CLIENT LAYER                                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐       │
│  │  Tenant A   │  │  Tenant B   │  │  Tenant C   │  │  Tenant N   │       │
│  │  (Apps)     │  │  (Apps)     │  │  (Apps)     │  │  (Apps)     │       │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘       │
└─────────┼────────────────┼────────────────┼────────────────┼───────────────┘
          │                │                │                │
          ▼                ▼                ▼                ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           API GATEWAY / LOAD BALANCER                       │
│                    (NGINX / AWS ALB / Kong)                                 │
│         ┌─────────────────────────────────────────────────────┐             │
│         │  Rate Limiting | Auth | Tenant Routing | SSL Term   │             │
│         └─────────────────────────────────────────────────────┘             │
└─────────────────────────────────┬───────────────────────────────────────────┘
                                  │
          ┌───────────────────────┼───────────────────────┐
          ▼                       ▼                       ▼
┌─────────────────┐   ┌─────────────────┐   ┌─────────────────┐
│  API Instance 1 │   │  API Instance 2 │   │  API Instance N │  ◄── Horizontal Scaling
│  (FastAPI)      │   │  (FastAPI)      │   │  (FastAPI)      │
│  ┌───────────┐  │   │  ┌───────────┐  │   │  ┌───────────┐  │
│  │ Middleware│  │   │  │ Middleware│  │   │  │ Middleware│  │
│  │ - Tenant  │  │   │  │ - Tenant  │  │   │  │ - Tenant  │  │
│  │ - Rate    │  │   │  │ - Rate    │  │   │  │ - Rate    │  │
│  │ - Auth    │  │   │  │ - Auth    │  │   │  │ - Auth    │  │
│  └───────────┘  │   │  └───────────┘  │   │  └───────────┘  │
│  ┌───────────┐  │   │  ┌───────────┐  │   │  ┌───────────┐  │
│  │ Services  │  │   │  │ Services  │  │   │  │ Services  │  │
│  │ - Search  │  │   │  │ - Search  │  │   │  │ - Search  │  │
│  │ - Document│  │   │  │ - Document│  │   │  │ - Document│  │
│  │ - Cache   │  │   │  │ - Cache   │  │   │  │ - Cache   │  │
│  └───────────┘  │   │  └───────────┘  │   │  └───────────┘  │
└────────┬────────┘   └────────┬────────┘   └────────┬────────┘
         │                     │                     │
         └─────────────────────┼─────────────────────┘
                               │
        ┌──────────────────────┼──────────────────────┐
        ▼                      ▼                      ▼
┌───────────────┐    ┌───────────────┐    ┌───────────────┐
│  Elasticsearch│    │  PostgreSQL   │    │    Redis      │
│   Cluster     │    │   (Primary)   │    │   Cluster     │
│  ┌─────────┐  │    │  ┌─────────┐  │    │  ┌─────────┐  │
│  │ Index   │  │    │  │ Tenants │  │    │  │ Cache   │  │
│  │ per     │  │    │  │ Docs    │  │    │  │ Rate    │  │
│  │ Tenant  │  │    │  │ Metadata│  │    │  │ Limit   │  │
│  └─────────┘  │    │  └─────────┘  │    │  └─────────┘  │
│  ┌─────────┐  │    │  ┌─────────┐  │    │  ┌─────────┐  │
│  │ Shards  │  │    │  │ Replicas│  │    │  │ Session │  │
│  │ + Repl  │  │    │  │ (Async) │  │    │  │ Pub/Sub │  │
│  └─────────┘  │    │  └─────────┘  │    │  └─────────┘  │
└───────────────┘    └───────────────┘    └───────────────┘
        │                      │                      │
        └──────────────────────┼──────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                        MESSAGE QUEUE (RabbitMQ / Kafka)                     │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐             │
│  │ Index Queue     │  │ Delete Queue    │  │ Analytics Queue │             │
│  │ (Async indexing)│  │ (Async deletion)│  │ (Usage metrics) │             │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘             │
└─────────────────────────────────────────────────────────────────────────────┘
```

## 2. Data Flow Diagrams

### 2.1 Document Indexing Flow

```
Client                    API Gateway              API Service              PostgreSQL           Elasticsearch          Message Queue
  │                         │                        │                        │                    │                     │
  │ POST /documents         │                        │                        │                    │                     │
  │────────────────────────▶│                        │                        │                    │                     │
  │                         │───────────────────────▶│                        │                    │                     │
  │                         │                        │                        │                    │                     │
  │                         │                        │ 1. Validate tenant     │                    │                     │
  │                         │                        │ 2. Save metadata       │                    │                     │
  │                         │                        │──────────────────────▶│                    │                     │
  │                         │                        │                        │                    │                     │
  │                         │                        │ 3. Return doc_id       │                    │                     │
  │                         │                        │◀───────────────────────│                    │                     │
  │                         │                        │                        │                    │                     │
  │                         │                        │ 4. Publish to queue    │                    │                     │
  │                         │                        │────────────────────────────────────────────▶│                     │
  │                         │                        │                        │                    │                     │
  │  202 Accepted           │                        │                        │                    │                     │
  │◀────────────────────────│                        │                        │                    │                     │
  │                         │                        │                        │                    │                     │
  │                         │                        │                    Worker consumes queue      │                     │
  │                         │                        │                        │                    │                     │
  │                         │                        │                        │                    │ 5. Index document │
  │                         │                        │                        │                    │──────────────────▶│
  │                         │                        │                        │                    │                    │
  │                         │                        │                        │                    │ 6. Acknowledge     │
  │                         │                        │                        │                    │◀──────────────────│
  │                         │                        │                        │                    │                    │
```

### 2.2 Search Flow

```
Client                    API Gateway              API Service              Redis Cache          Elasticsearch
  │                         │                        │                        │                    │
  │ GET /search?q=...       │                        │                        │                    │
  │────────────────────────▶│                        │                        │                    │
  │                         │───────────────────────▶│                        │                    │
  │                         │                        │                        │                    │
  │                         │                        │ 1. Check cache         │                    │
  │                         │                        │───────────────────────▶│                    │
  │                         │                        │                        │                    │
  │                         │                        │ 2. Cache hit?          │                    │
  │                         │                        │◀───────────────────────│                    │
  │                         │                        │                        │                    │
  │                         │                        │ 3a. Return cached      │                    │
  │                         │                        │    results             │                    │
  │                         │                        │                        │                    │
  │                         │                        │ 3b. Cache miss         │                    │
  │                         │                        │    Search ES           │                    │
  │                         │                        │──────────────────────────────────────────▶│
  │                         │                        │                        │                    │
  │                         │                        │ 4. Rank & filter       │                    │
  │                         │                        │◀──────────────────────────────────────────│
  │                         │                        │                        │                    │
  │                         │                        │ 5. Store in cache      │                    │
  │                         │                        │───────────────────────▶│                    │
  │                         │                        │                        │                    │
  │ 200 OK + Results        │                        │                        │                    │
  │◀────────────────────────│                        │                        │                    │
```

## 3. Database / Storage Strategy

| Layer | Technology | Purpose | Justification |
|-------|------------|---------|---------------|
| **Primary Search** | Elasticsearch 8.x | Full-text search, relevance ranking, fuzzy search, faceting | Purpose-built for search; horizontal scaling via shards; mature ecosystem |
| **Metadata Store** | PostgreSQL 15+ | Tenant info, document metadata, ACID transactions | Relational integrity for tenants; JSONB for flexible schemas; battle-tested |
| **Cache** | Redis 7+ (Cluster) | Search results, rate limiting, sessions | Sub-ms latency; TTL support; pub/sub for cache invalidation |
| **Message Queue** | RabbitMQ / Kafka | Async indexing, deletions, analytics | Decouples write path; retry/dead-letter; horizontal consumers |

### Index Strategy (Elasticsearch)
- **One index per tenant** → `tenant_{tenant_id}_documents`
  - Complete isolation, no cross-tenant leakage
  - Independent scaling, mapping, retention
  - Simpler security (index-level permissions)
- **Sharding**: 5 primary shards per index, 1 replica (adjustable per tenant size)
- **Mapping**: Explicit mapping with `keyword` for exact match, `text` with `standard` analyzer for full-text, `dense_vector` for future semantic search

## 4. API Design

### Base URL: `/api/v1`

### Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/documents` | Index a new document |
| `GET` | `/search` | Search documents |
| `GET` | `/documents/{id}` | Retrieve document by ID |
| `DELETE` | `/documents/{id}` | Delete a document |
| `GET` | `/health` | Health check with dependencies |
| `GET` | `/health/ready` | Readiness probe |
| `GET` | `/health/live` | Liveness probe |

### Request/Response Contracts

#### POST /documents
**Headers:**
```
X-Tenant-ID: tenant_123
Content-Type: application/json
```

**Request:**
```json
{
  "title": "Quarterly Financial Report",
  "content": "Revenue increased by 15% YoY...",
  "metadata": {
    "author": "john.doe@company.com",
    "department": "finance",
    "tags": ["quarterly", "finance", "2024"]
  }
}
```

**Response (202 Accepted):**
```json
{
  "id": "doc_abc123",
  "status": "indexing",
  "message": "Document accepted for indexing"
}
```

#### GET /search
**Headers:**
```
X-Tenant-ID: tenant_123
```

**Query Parameters:**
- `q` (required): Search query string
- `page` (optional, default=1): Page number
- `size` (optional, default=10, max=100): Results per page
- `filters` (optional): JSON filter e.g. `{"department": "finance"}`

**Response (200 OK):**
```json
{
  "query": "financial report",
  "total_hits": 1247,
  "page": 1,
  "size": 10,
  "took_ms": 42,
  "results": [
    {
      "id": "doc_abc123",
      "title": "Quarterly Financial Report",
      "snippet": "Revenue increased by 15% YoY...",
      "score": 12.45,
      "metadata": {
        "author": "john.doe@company.com",
        "department": "finance"
      },
      "highlight": {
        "content": ["Revenue increased by <em>15%</em> YoY..."]
      }
    }
  ]
}
```

#### GET /documents/{id}
**Headers:**
```
X-Tenant-ID: tenant_123
```

**Response (200 OK):**
```json
{
  "id": "doc_abc123",
  "title": "Quarterly Financial Report",
  "content": "Revenue increased by 15% YoY...",
  "metadata": {
    "author": "john.doe@company.com",
    "department": "finance",
    "tags": ["quarterly", "finance", "2024"]
  },
  "created_at": "2024-01-15T10:30:00Z",
  "updated_at": "2024-01-15T10:30:00Z"
}
```

#### DELETE /documents/{id}
**Headers:**
```
X-Tenant-ID: tenant_123
```

**Response (202 Accepted):**
```json
{
  "id": "doc_abc123",
  "status": "deleting",
  "message": "Document queued for deletion"
}
```

#### GET /health
**Response (200 OK):**
```json
{
  "status": "healthy",
  "timestamp": "2024-01-15T10:30:00Z",
  "version": "1.0.0",
  "dependencies": {
    "elasticsearch": {"status": "healthy", "latency_ms": 5},
    "postgresql": {"status": "healthy", "latency_ms": 3},
    "redis": {"status": "healthy", "latency_ms": 1}
  }
}
```

## 5. Consistency Model & Trade-offs

| Operation | Consistency | Trade-off |
|-----------|-------------|-----------|
| **Document Create** | Eventual (async indexing) | 202 Accepted; searchable within ~1-2s |
| **Document Read** | Strong (PG) / Eventual (ES) | Cache-first read; stale cache possible (TTL) |
| **Document Update** | Eventual | Invalidate cache + re-index async |
| **Document Delete** | Eventual | Soft delete in PG; async ES removal |
| **Search** | Eventual | Reads from ES (near real-time, ~1s refresh) |

**Rationale:** Search systems inherently favor availability and partition tolerance (AP in CAP). Strong consistency would require synchronous ES writes, killing throughput. 1-2s indexing latency is acceptable for document search.

## 6. Caching Strategy

```
┌─────────────────────────────────────────────────────────────────┐
│                    MULTI-LAYER CACHING                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  L1: In-Memory (API Instance)                                   │
│  ├─ Hot tenant configs, rate limit counters                     │
│  ├─ TTL: 30s, Size: ~10MB per instance                          │
│  └─ Purpose: Sub-microsecond access for hot data               │
│                                                                 │
│  L2: Redis Cluster (Distributed)                                │
│  ├─ Search results (key: "search:{tenant}:{hash(query)}")      │
│  │   TTL: 60s, Max size: 10KB per entry                        │
│  ├─ Document details (key: "doc:{tenant}:{id}")                │
│  │   TTL: 300s                                                 │
│  ├─ Rate limit counters (key: "ratelimit:{tenant}:{window}")   │
│  │   TTL: 60s (sliding window)                                 │
│  └─ Session / auth tokens                                       │
│       TTL: 24h                                                 │
│                                                                 │
│  L3: Elasticsearch (Implicit)                                   │
│  ├─ OS page cache for hot segments                             │
│  └─ Query cache (if enabled) for frequent aggregations         │
│                                                                 │
│  Cache Invalidation:                                            │
│  ├─ On document update: DELETE cache keys for that doc         │
│  ├─ On document delete: DELETE cache keys + pub/sub invalidate │
│  └─ TTL fallback for eventual consistency                       │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## 7. Message Queue Usage

| Queue | Purpose | Payload | Consumer |
|-------|---------|---------|----------|
| `indexing.{tenant_id}` | Async document indexing | `{doc_id, title, content, metadata}` | Indexer workers (scale per tenant) |
| `deletion.{tenant_id}` | Async document deletion | `{doc_id}` | Deletion workers |
| `analytics.events` | Usage tracking | `{tenant_id, event_type, query, latency}` | Analytics pipeline |

**Patterns:**
- **Per-tenant queues** → Isolation, priority, independent scaling
- **Dead Letter Queues** → Failed messages after 3 retries
- **Publisher Confirms** → Guarantee message durability
- **Consumer Prefetch** → Fair dispatch (prefetch=10)

## 8. Multi-Tenancy Approach

### Strategy: **Header-Based Tenant Isolation** (`X-Tenant-ID`)

```
┌─────────────────────────────────────────────────────────────────┐
│                    TENANT ISOLATION LAYERS                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. API Gateway / Middleware                                    │
│     ├─ Extract X-Tenant-ID header                               │
│     ├─ Validate tenant exists & active (Redis cache)           │
│     ├─ Enforce rate limits per tenant                          │
│     └─ Reject if missing/invalid (401/403/429)                 │
│                                                                 │
│  2. Application Layer                                           │
│     ├─ Tenant context injected into all services               │
│     ├─ All DB queries auto-filter by tenant_id                 │
│     ├─ ES index name = `tenant_{tenant_id}_documents`          │
│     └─ Cache keys prefixed with tenant_id                      │
│                                                                 │
│  3. Data Layer                                                  │
│     ├─ PostgreSQL: Row-level security (RLS) policies           │
│     │   CREATE POLICY tenant_isolation ON documents            │
│     │   USING (tenant_id = current_setting('app.tenant_id'));  │
│     ├─ Elasticsearch: Index-per-tenant (physical isolation)    │
│     └─ Redis: Key prefix = `tenant:{tenant_id}:`               │
│                                                                 │
│  4. Infrastructure                                              │
│     ├─ Shared cluster, logical isolation                       │
│     ├─ Future: Dedicated ES nodes for large tenants            │
│     └─ Network policies (K8s) for strict isolation             │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Tenant Onboarding Flow
1. `POST /admin/tenants` → Create tenant in PG
2. Auto-create ES index with tenant-specific settings
3. Provision Redis namespace
4. Return API credentials (API key / JWT)

## 9. Scalability Considerations

| Dimension | Strategy |
|-----------|----------|
| **Documents** | ES shards per index; add shards via split API; tiered storage (hot/warm/cold) |
| **Tenants** | Logical isolation; move large tenants to dedicated ES nodes |
| **Query Volume** | Horizontal API scaling; Redis cache; ES read replicas |
| **Indexing Throughput** | Bulk API; async queue; scale indexer workers independently |
| **Geographic** | Multi-region ES (CCR); read replicas in each region |

---

*Document Version: 1.0*  
*Author: Distributed Document Search Service Team*