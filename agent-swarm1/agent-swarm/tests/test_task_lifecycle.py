import pytest
from fastapi.testclient import TestClient
from httpx import Response

from core.models import SubTask, TaskStatus
from core.task_board import get_task_board
from gateway.main import app


@pytest.mark.asyncio
async def test_callback_rejects_mismatched_path_task_id():
    board = get_task_board()
    await board.add_task(SubTask(task_id="task_a", description="demo"))
    await board.dispatch_task("task_a", "agent-1")

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tasks/task_a/callback",
            json={
                "task_id": "task_b",
                "status": "completed",
                "result": {"ok": True},
                "agent_id": "agent-1",
            },
        )

    assert response.status_code == 400
    task = await board.get_task("task_a")
    assert task.status == TaskStatus.DISPATCHED


@pytest.mark.asyncio
async def test_callback_updates_board_tracker_and_report():
    board = get_task_board()
    await board.add_task(SubTask(task_id="task_a", description="demo"))
    await board.dispatch_task("task_a", "agent-1")

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tasks/task_a/callback",
            json={
                "task_id": "task_a",
                "status": "completed",
                "result": {"response": "done"},
                "agent_id": "agent-1",
            },
        )

    assert response.status_code == 200
    task = await board.get_task("task_a")
    assert task.status == TaskStatus.COMPLETED
    assert task.result == {"response": "done"}

    report = await board.generate_markdown_report()
    assert "任务进度 (1/1)" in report
    assert "**task_a**" in report
    assert "generated/task_a" not in report


@pytest.mark.asyncio
async def test_report_includes_workspace_and_changed_files_from_callback():
    board = get_task_board()
    await board.add_task(SubTask(task_id="task_a", description="demo"))
    await board.dispatch_task("task_a", "agent-1")

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tasks/task_a/callback",
            json={
                "task_id": "task_a",
                "status": "completed",
                "result": {
                    "response": "done",
                    "workspace_path": "generated/task_a",
                    "changed_files": ["README.md", "src/App.java"],
                },
                "agent_id": "agent-1",
            },
        )

    assert response.status_code == 200
    report = await board.generate_markdown_report()
    assert "generated/task_a" in report
    assert "README.md" in report
    assert "src/App.java" in report


class UnhealthyClusterResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class UnhealthyClusterClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return None

    async def get(self, url):
        return UnhealthyClusterResponse({
            "healthy": False,
            "unhealthy_agents": ["agent-0"],
        })


@pytest.mark.asyncio
async def test_dispatch_rejects_when_cluster_is_unhealthy(monkeypatch):
    import httpx

    board = get_task_board()
    await board.add_task(SubTask(task_id="task_a", description="demo"))
    monkeypatch.setattr(httpx, "AsyncClient", lambda timeout=30: UnhealthyClusterClient())

    with TestClient(app) as client:
        response = client.post("/api/v1/tasks/task_a/dispatch")

    assert response.status_code == 503
    task = await board.get_task("task_a")
    assert task.status == TaskStatus.PENDING
