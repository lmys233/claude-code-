import pytest
import httpx

from agent.cluster_manager import AgentClusterManager, ManagedAgent, AgentState


class FakeMinimaxClient:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail

    async def chat(self, messages, max_tokens=16, temperature=0.0):
        if self.should_fail:
            request = httpx.Request("POST", "https://api.test/v1/messages")
            response = httpx.Response(401, request=request, text="unauthorized")
            raise httpx.HTTPStatusError("unauthorized", request=request, response=response)
        return {"content": [{"text": "你好"}]}


class FakeAgent:
    def __init__(self, should_fail_health=False):
        self.minimax_client = FakeMinimaxClient(should_fail_health)
        self.health_checks = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return None

    async def execute_task(self, task_id, task_description, task_params=None):
        return {
            "task_id": task_id,
            "agent_id": "agent-1",
            "status": "completed",
            "result": {"response": "done"},
        }

    async def health_check(self):
        self.health_checks += 1
        await self.minimax_client.chat([{"role": "user", "content": "你好"}])
        return True

    async def stop(self):
        return None


class FakeResponse:
    def raise_for_status(self):
        return None


class RecordingHttpClient:
    def __init__(self):
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return None

    async def post(self, url, json, headers=None):
        self.posts.append((url, json))
        return FakeResponse()


@pytest.mark.asyncio
async def test_cluster_execution_callbacks_gateway(monkeypatch):
    http_client = RecordingHttpClient()

    monkeypatch.setattr(
        "agent.cluster_manager.httpx.AsyncClient",
        lambda timeout=30: http_client,
    )

    manager = AgentClusterManager(gateway_url="http://gateway.test")
    manager._agents["agent-1"] = ManagedAgent(
        agent_id="agent-1",
        instance=FakeAgent(),
        state=AgentState.RUNNING,
        current_task_id="task_a",
    )

    await manager._execute_task("agent-1", "task_a", "demo")

    assert http_client.posts == [
        (
            "http://gateway.test/api/v1/tasks/task_a/callback",
            {
                "task_id": "task_a",
                "agent_id": "agent-1",
                "status": "completed",
                "result": {"response": "done"},
                "error": None,
            },
        )
    ]
    assert manager._agents["agent-1"].state == AgentState.IDLE


@pytest.mark.asyncio
async def test_health_check_marks_cluster_unhealthy_when_agent_ping_fails():
    manager = AgentClusterManager(gateway_url="http://gateway.test", max_pool_size=1)
    manager._agents["agent-1"] = ManagedAgent(
        agent_id="agent-1",
        instance=FakeAgent(should_fail_health=True),
    )

    healthy = await manager.check_agents_health()
    status = await manager.get_status()

    assert healthy is False
    assert status["healthy"] is False
    assert status["unhealthy_agents"] == ["agent-1"]
    assert status["agents"][0]["health_status"] == "unhealthy"
    assert "401" in status["agents"][0]["health_error"]


@pytest.mark.asyncio
async def test_assign_task_health_checks_dynamically_started_agent(monkeypatch):
    started_agents = []

    manager = AgentClusterManager(
        gateway_url="http://gateway.test",
        min_pool_size=0,
        max_pool_size=1,
    )

    def fake_create_agent(agent_id):
        agent = FakeAgent()
        started_agents.append(agent)
        return agent

    monkeypatch.setattr(manager, "_create_agent_instance", fake_create_agent)
    async def fake_execute_task(*args, **kwargs):
        return None

    monkeypatch.setattr(manager, "_execute_task", fake_execute_task)

    agent_id = await manager.assign_task("task-a", "demo")

    assert agent_id.startswith("agent-")
    assert started_agents[0].health_checks == 1
    assert manager._agents[agent_id].health_status == "healthy"


@pytest.mark.asyncio
async def test_do_assign_task_rejects_busy_agent():
    manager = AgentClusterManager(gateway_url="http://gateway.test")
    manager._agents["agent-1"] = ManagedAgent(
        agent_id="agent-1",
        instance=FakeAgent(),
        state=AgentState.RUNNING,
        current_task_id="task-old",
    )

    with pytest.raises(RuntimeError):
        await manager._do_assign_task("agent-1", "task-new", "demo")
