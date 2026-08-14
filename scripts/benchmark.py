#!/usr/bin/env python3
"""
Benchmark script for the document search service.
Run with: python scripts/benchmark.py
"""
import asyncio
import aiohttp
import time
import random
import string
import json
import statistics
from typing import List, Dict
import sys

BASE_URL = "http://localhost:8000"
TENANT_ID = "tenant_dev"
API_KEY = "dev_api_key"  # Not used in header-based auth

HEADERS = {
    "X-Tenant-ID": TENANT_ID,
    "Content-Type": "application/json"
}


def random_string(length: int = 10) -> str:
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))


def random_document() -> Dict:
    """Generate a random document for testing."""
    topics = ["finance", "engineering", "marketing", "hr", "legal", "sales", "product"]
    authors = ["alice@company.com", "bob@company.com", "carol@company.com", "dave@company.com"]

    return {
        "title": f"{random_string(5).capitalize()} {random.choice(topics).capitalize()} Report",
        "content": " ".join([
            f"This is a {random.choice(topics)} document about {random_string(8)}.",
            f"It contains information about {random_string(10)} and {random_string(8)}.",
            f"Written by {random.choice(authors)} on 2024-01-15.",
            f"Key metrics: revenue {random.randint(100, 1000000)}, growth {random.randint(1, 50)}%.",
            f"Tags: {', '.join(random.sample(topics, 3))}."
        ]),
        "metadata": {
            "author": random.choice(authors),
            "department": random.choice(topics),
            "tags": random.sample(topics, random.randint(1, 3)),
            "confidential": random.choice([True, False])
        }
    }


async def index_documents(session: aiohttp.ClientSession, count: int) -> List[str]:
    """Index multiple documents and return their IDs."""
    doc_ids = []
    print(f"Indexing {count} documents...")

    for i in range(count):
        doc = random_document()
        async with session.post(f"{BASE_URL}/documents", json=doc, headers=HEADERS) as resp:
            if resp.status == 202:
                data = await resp.json()
                doc_ids.append(data["id"])
            else:
                print(f"Failed to index document {i}: {resp.status}")

        if (i + 1) % 50 == 0:
            print(f"  Indexed {i + 1}/{count}")

    print(f"Successfully indexed {len(doc_ids)} documents")
    return doc_ids


async def search_documents(session: aiohttp.ClientSession, queries: List[str], iterations: int) -> List[float]:
    """Run search queries and return latencies."""
    latencies = []

    print(f"Running {iterations} search queries...")
    for i in range(iterations):
        query = random.choice(queries)
        params = {"q": query}

        start = time.time()
        async with session.get(f"{BASE_URL}/search", params=params, headers=HEADERS) as resp:
            if resp.status == 200:
                await resp.json()
            else:
                print(f"Search failed: {resp.status}")
        latencies.append((time.time() - start) * 1000)  # ms

        if (i + 1) % 100 == 0:
            print(f"  Completed {i + 1}/{iterations} searches")

    return latencies


async def get_documents(session: aiohttp.ClientSession, doc_ids: List[str], iterations: int) -> List[float]:
    """Get documents by ID and return latencies."""
    latencies = []

    print(f"Running {iterations} document retrievals...")
    for i in range(iterations):
        doc_id = random.choice(doc_ids)

        start = time.time()
        async with session.get(f"{BASE_URL}/documents/{doc_id}", headers=HEADERS) as resp:
            if resp.status == 200:
                await resp.json()
            else:
                print(f"Get failed: {resp.status}")
        latencies.append((time.time() - start) * 1000)

        if (i + 1) % 100 == 0:
            print(f"  Completed {i + 1}/{iterations} retrievals")

    return latencies


def print_stats(name: str, latencies: List[float]):
    """Print latency statistics."""
    if not latencies:
        print(f"{name}: No data")
        return

    latencies.sort()
    n = len(latencies)

    print(f"\n{name} Statistics ({n} requests):")
    print(f"  Min:     {latencies[0]:.2f} ms")
    print(f"  Max:     {latencies[-1]:.2f} ms")
    print(f"  Mean:    {statistics.mean(latencies):.2f} ms")
    print(f"  Median:  {statistics.median(latencies):.2f} ms")
    print(f"  P50:     {latencies[n // 2]:.2f} ms")
    print(f"  P90:     {latencies[int(n * 0.9)]:.2f} ms")
    print(f"  P95:     {latencies[int(n * 0.95)]:.2f} ms")
    print(f"  P99:     {latencies[int(n * 0.99)]:.2f} ms")


async def main():
    # Test queries
    search_queries = [
        "financial report", "quarterly revenue", "engineering update",
        "marketing campaign", "hr policy", "legal compliance",
        "sales pipeline", "product launch", "growth metrics",
        "confidential document", "team update", "budget planning"
    ]

    async with aiohttp.ClientSession() as session:
        # Health check
        print("Checking service health...")
        async with session.get(f"{BASE_URL}/health", headers=HEADERS) as resp:
            if resp.status == 200:
                health = await resp.json()
                print(f"Health: {health['status']}")
                for dep, status in health['dependencies'].items():
                    print(f"  {dep}: {status['status']}")
            else:
                print("Health check failed!")
                return

        # Index documents
        print("\n" + "="*50)
        doc_ids = await index_documents(session, 100)

        # Wait for indexing to complete
        print("\nWaiting for indexing to complete...")
        await asyncio.sleep(3)

        # Search benchmark
        print("\n" + "="*50)
        search_latencies = await search_documents(session, search_queries, 200)
        print_stats("Search", search_latencies)

        # Document retrieval benchmark
        print("\n" + "="*50)
        get_latencies = await get_documents(session, doc_ids, 200)
        print_stats("Document Get", get_latencies)

        # Summary
        print("\n" + "="*50)
        print("BENCHMARK SUMMARY")
        print("="*50)
        p95_search = sorted(search_latencies)[int(len(search_latencies) * 0.95)]
        p95_get = sorted(get_latencies)[int(len(get_latencies) * 0.95)]

        print(f"Search P95: {p95_search:.2f} ms {'✓ PASS' if p95_search < 500 else '✗ FAIL'}")
        print(f"Get P95:    {p95_get:.2f} ms {'✓ PASS' if p95_get < 100 else '✗ FAIL'}")

        # Test rate limiting
        print("\nTesting rate limiting...")
        rate_limit_hits = 0
        for _ in range(150):
            async with session.get(f"{BASE_URL}/search", params={"q": "test"}, headers=HEADERS) as resp:
                if resp.status == 429:
                    rate_limit_hits += 1
        print(f"Rate limit triggered: {rate_limit_hits} times")


if __name__ == "__main__":
    asyncio.run(main())