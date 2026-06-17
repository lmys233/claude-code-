import pytest

from plan_executor.engine import PlanExecutor


class FakeGateway:
    async def get_cluster_status(self):
        return {
            "status": "ok",
            "cluster": {
                "idle_agents": 2,
            },
        }


@pytest.mark.asyncio
async def test_idle_agent_count_understands_gateway_cluster_payload():
    executor = PlanExecutor(gateway_client=FakeGateway())

    assert await executor._get_idle_agent_count() == 2
