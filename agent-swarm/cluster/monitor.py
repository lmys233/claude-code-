"""
Agent 进程监控 — poll + 自动重启。
"""

import asyncio
import logging
import subprocess
from typing import Optional

from cluster.agent_launcher import AgentLauncher
from shared.config import AGENT_RUNNING

logger = logging.getLogger("cluster.monitor")

AgentStatus = dict[str, str | int | None]


class Monitor:
    """轮询 agent 进程状态，崩溃自动重启。"""

    def __init__(self, launcher: AgentLauncher, poll_interval: float = 10.0):
        self._launcher = launcher
        self._poll_interval = poll_interval
        self._statuses: dict[str, str] = {}  # agent_id → status

    def get_agent_status(self, agent_id: str) -> AgentStatus:
        """获取指定 agent 状态。

        Returns:
            {"agent_id": str, "status": str, "pid": int|None}
        """
        proc = self._launcher.get_process(agent_id)
        if proc is None:
            return {"agent_id": agent_id, "status": "unknown", "pid": None}

        poll_result = proc.poll()
        if poll_result is None:
            status = AGENT_RUNNING
        else:
            status = f"exited({poll_result})"

        self._statuses[agent_id] = status
        return {
            "agent_id": agent_id,
            "status": status,
            "pid": proc.pid,
        }

    def get_all_statuses(self) -> list[AgentStatus]:
        """获取所有 agent 状态。"""
        return [self.get_agent_status(aid) for aid in self._launcher.agent_ids]

    def _is_dead(self, agent_id: str) -> bool:
        proc = self._launcher.get_process(agent_id)
        if proc is None:
            return True
        return proc.poll() is not None

    def _restart_if_dead(self, agent_id: str):
        if self._is_dead(agent_id):
            logger.warning("[Monitor] agent %s 已退出，正在重启...", agent_id)
            self._launcher.restart_agent(agent_id)

    async def run_loop(self):
        """异步轮询循环：每隔 poll_interval 秒检查所有 agent，死掉的自动重启。"""
        while True:
            for agent_id in self._launcher.agent_ids:
                self._restart_if_dead(agent_id)
            await asyncio.sleep(self._poll_interval)
