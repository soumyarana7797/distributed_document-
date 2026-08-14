import pytest
from httpx import AsyncClient
from app.main import app


@pytest.mark.asyncio
async def test_health_check():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] in ["healthy", "degraded"]
        assert "dependencies" in data


@pytest.mark.asyncio
async def test_readiness_check():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get("/health/ready")
        assert response.status_code == 200


@pytest.mark.asyncio
async def test_liveness_check():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get("/health/live")
        assert response.status_code == 200
        assert response.json()["status"] == "alive"


@pytest.mark.asyncio
async def test_missing_tenant_header():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get("/search?q=test")
        assert response.status_code == 401


# Note: Full integration tests require running services (ES, PG, Redis)
# Run with: docker-compose up -d && pytest tests/ -v