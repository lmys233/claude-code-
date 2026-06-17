"""
Gateway HTTP 客户端
Claude Code Skill 通过这个客户端与 Gateway 通信
"""

import os
from typing import Any, Optional

import httpx

from shared.config import GATEWAY_API_KEY


def _api_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    if GATEWAY_API_KEY:
        headers["X-API-Key"] = GATEWAY_API_KEY
    return headers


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

    async def create_tasks(
        self,
        requirement: str,
        subtasks: list[dict],
        workspace_root: str = "",
        plan_id: str = "",
    ) -> dict:
        """创建任务计划（POST /api/v1/plans）"""
        body: dict[str, Any] = {
            "requirement": requirement,
            "subtasks": subtasks,
            "workspace_root": workspace_root,
        }
        if plan_id:
            body["plan_id"] = plan_id
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/plans",
                headers=_api_headers(),
                json=sanitize_data(body),
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def dispatch_task(self, plan_id: str) -> dict:
        """下发任务计划（POST /api/v1/plans/{plan_id}/submit）"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/v1/plans/{plan_id}/submit",
                headers=_api_headers(),
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_task_status(self, plan_id: str) -> dict:
        """获取计划状态（GET /api/v1/plans/{plan_id}/status）"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/plans/{plan_id}/status"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_cluster_status(self) -> dict:
        """获取集群状态（GET /api/v1/cluster/status）"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/v1/cluster/status"
            )
            response.raise_for_status()
            return sanitize_data(response.json())

    async def get_idle_agents(self) -> list[dict]:
        """获取空闲 Agent（进程存活即为可用）"""
        status = await self.get_cluster_status()
        agents = status.get("agents", [])
        return [a for a in agents if a.get("status") == "running"]

    async def get_plan_report(self, plan_id: str) -> dict:
        """获取计划报告（GET /api/v1/plans/{plan_id}/status）"""
        return await self.get_task_status(plan_id)


# 全局客户端实例
_client: Optional[GatewayClient] = None


def get_gateway_client(base_url: str = "http://localhost:8000") -> GatewayClient:
    """获取 Gateway 客户端单例"""
    global _client
    if _client is None:
        _client = GatewayClient(base_url)
    return _client
