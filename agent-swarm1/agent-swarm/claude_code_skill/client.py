"""
Gateway HTTP 客户端
Claude Code Skill 通过这个客户端与 Gateway 通信
"""

from typing import Any, Optional

import httpx
from gateway.auth import gateway_auth_headers


def sanitize_text(value: str) -> str:
    """Replace invalid surrogate characters before JSON/HTTP encoding."""
    return value.encode("utf-8", "replace").decode("utf-8")


def sanitize_data(value: Any) -> Any:
    """Recursively sanitize strings in nested payloads."""
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, list):
        return [sanitize_data(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_data(item) for item in value]
    if isinstance(value, dict):
        return {sanitize_data(key): sanitize_data(item) for key, item in value.items()}
    return value


class GatewayClient:
    """
    Gateway API 客户端
    """

    def __init__(self, base_url: str = "http://localhost:8000", timeout: int = 300):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def create_tasks(self, tasks: list[dict]) -> dict:
        """创建任务"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/tasks",
                headers=gateway_auth_headers(),
                json=sanitize_data({
                    "description": "agent-swarm batch task submission",
                    "subtasks": tasks,
                })
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def dispatch_task(self, task_id: str) -> dict:
        """下发任务"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/tasks/{task_id}/dispatch",
                headers=gateway_auth_headers(),
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_task_status(self, task_id: str) -> dict:
        """获取任务状态"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/tasks/{task_id}"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_task(self, task_id: str) -> dict:
        """获取任务详情"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/tasks/{task_id}"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_task_result(self, task_id: str) -> dict:
        """获取任务结果"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/tasks/{task_id}/result"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_all_tasks(self) -> list[dict]:
        """获取所有任务"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self.base_url}/api/v1/tasks")
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_cluster_status(self) -> dict:
        """获取集群状态"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/cluster/status"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_idle_agents(self) -> list[dict]:
        """获取空闲 Agent"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/cluster/agents/idle"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_markdown_report(self) -> str:
        """获取 Markdown 进度报告"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/tasks/report/markdown"
            )
            response.raise_for_status()
            content_type = response.headers.get("content-type", "")
            if "application/json" in content_type:
                data = response.json()
                return sanitize_text(data.get("report", ""))
            return sanitize_text(response.text)

    async def submit_file_operation(self, plan_data: dict) -> dict:
        """提交文件操作计划"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/files/submit-plan",
                headers=gateway_auth_headers(),
                json=sanitize_data(plan_data)
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def run_test_module(self, test_config: dict) -> dict:
        """运行测试模块"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/skills/test-module/run",
                json=sanitize_data(test_config)
            )
            response.raise_for_status()
            return sanitize_data(response.json())


# 全局客户端实例
_client: Optional[GatewayClient] = None


def get_gateway_client(base_url: str = "http://localhost:8000") -> GatewayClient:
    """获取 Gateway 客户端单例"""
    global _client
    if _client is None:
        _client = GatewayClient(base_url)
    return _client
