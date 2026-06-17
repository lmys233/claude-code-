from fastapi.testclient import TestClient

from gateway.main import app


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class RecordingHttpClient:
    def __init__(self, payload):
        self.payload = payload
        self.urls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return None

    async def get(self, url):
        self.urls.append(url)
        return FakeResponse(self.payload)


def test_cluster_status_proxies_real_cluster(monkeypatch):
    payload = {
        "running": True,
        "total_agents": 2,
        "idle_agents": 1,
        "running_agents": 1,
        "agents": [],
    }
    client = RecordingHttpClient(payload)

    monkeypatch.setenv("CLUSTER_URL", "http://cluster.test")
    monkeypatch.setattr(
        "gateway.routes.cluster.httpx.AsyncClient",
        lambda timeout=5: client,
    )

    with TestClient(app) as test_client:
        response = test_client.get("/api/v1/cluster/status")

    assert response.status_code == 200
    assert response.json()["cluster"] == payload
    assert client.urls == ["http://cluster.test/status"]
