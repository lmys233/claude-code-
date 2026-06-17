"""
Shared executor interface for cluster-managed agents.
"""

from typing import Protocol


class AgentExecutor(Protocol):
    """Minimal contract required by AgentClusterManager."""

    async def __aenter__(self):
        ...

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        ...

    async def health_check(self) -> bool:
        ...

    async def execute_task(
        self,
        task_id: str,
        task_description: str,
        task_params: dict | None = None,
    ) -> dict:
        ...

    async def stop(self) -> None:
        ...
