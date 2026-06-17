"""
AgentTaskTracker - 谁在干什么
维护 agent_id -> 任务 -> 结果 的映射
黄页机制，支持渐进式披露
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .models import TaskStatus


@dataclass
class TaskInfo:
    """任务信息"""
    task_id: str
    description: str
    status: TaskStatus
    started_at: str
    completed_at: Optional[str] = None
    result: Optional[dict] = None
    error: Optional[str] = None


class AgentTaskTracker:
    """
    Agent 任务追踪器
    维护 agent_id -> 任务信息 的映射

    类似于"黄页"，让 Agent 能够查询：
    1. 谁在干什么
    2. 某个任务的结果是什么
    3. 某个 Agent 当前的任务
    """

    def __init__(self):
        # agent_id -> TaskInfo
        self._agent_tasks: dict[str, TaskInfo] = {}

        # task_id -> agent_id
        self._task_agents: dict[str, str] = {}

        # agent_id -> 任务历史
        self._agent_history: dict[str, list[str]] = {}

        # 锁
        self._lock = asyncio.Lock()

    # ==================== 核心接口 ====================

    async def assign_task(
        self,
        agent_id: str,
        task_id: str,
        description: str
    ):
        """
        任务分配
        """
        async with self._lock:
            info = TaskInfo(
                task_id=task_id,
                description=description,
                status=TaskStatus.RUNNING,
                started_at=datetime.now().isoformat()
            )

            self._agent_tasks[agent_id] = info
            self._task_agents[task_id] = agent_id

            # 添加到历史
            if agent_id not in self._agent_history:
                self._agent_history[agent_id] = []
            self._agent_history[agent_id].append(task_id)

            # 限制历史长度
            if len(self._agent_history[agent_id]) > 10:
                self._agent_history[agent_id] = self._agent_history[agent_id][-10:]

    async def complete_task(
        self,
        agent_id: str,
        result: Optional[dict] = None
    ):
        """
        任务完成
        """
        async with self._lock:
            if agent_id not in self._agent_tasks:
                return

            info = self._agent_tasks[agent_id]
            info.status = TaskStatus.COMPLETED
            info.completed_at = datetime.now().isoformat()
            info.result = result

    async def fail_task(self, agent_id: str, error: str):
        """
        任务失败
        """
        async with self._lock:
            if agent_id not in self._agent_tasks:
                return

            info = self._agent_tasks[agent_id]
            info.status = TaskStatus.FAILED
            info.completed_at = datetime.now().isoformat()
            info.error = error

    async def clear_agent(self, agent_id: str):
        """
        清理 Agent 当前任务（用于 Agent 重置）
        """
        async with self._lock:
            if agent_id in self._agent_tasks:
                del self._agent_tasks[agent_id]

    # ==================== 查询接口 ====================

    async def get_task_by_agent(self, agent_id: str) -> Optional[TaskInfo]:
        """获取某个 Agent 当前的任务"""
        return self._agent_tasks.get(agent_id)

    async def get_agent_by_task(self, task_id: str) -> Optional[str]:
        """获取某个任务的执行 Agent"""
        return self._task_agents.get(task_id)

    async def search_tasks(self, keyword: str) -> list[dict]:
        """
        按关键词搜索任务
        支持模糊匹配
        """
        results = []

        async with self._lock:
            for agent_id, info in self._agent_tasks.items():
                if keyword.lower() in info.description.lower():
                    results.append({
                        "agent_id": agent_id,
                        "task_id": info.task_id,
                        "description": info.description,
                        "status": info.status.value,
                        "result": info.result if info.status == TaskStatus.COMPLETED else None,
                        "error": info.error if info.status == TaskStatus.FAILED else None
                    })

        return results

    async def get_all_running(self) -> list[dict]:
        """
        获取所有运行中的任务
        """
        results = []

        async with self._lock:
            for agent_id, info in self._agent_tasks.items():
                if info.status == TaskStatus.RUNNING:
                    results.append({
                        "agent_id": agent_id,
                        "task_id": info.task_id,
                        "description": info.description
                    })

        return results

    async def get_task_result(self, task_id: str) -> Optional[dict]:
        """
        获取任务结果
        如果任务还在运行，返回 None
        """
        agent_id = self._task_agents.get(task_id)
        if not agent_id:
            return None

        info = self._agent_tasks.get(agent_id)
        if not info or info.task_id != task_id:
            return None

        if info.status == TaskStatus.COMPLETED:
            return info.result
        return None

    async def get_task_status(self, task_id: str) -> Optional[TaskStatus]:
        """获取任务状态"""
        agent_id = self._task_agents.get(task_id)
        if not agent_id:
            return None

        info = self._agent_tasks.get(agent_id)
        if not info or info.task_id != task_id:
            return None

        return info.status

    async def get_agent_history(self, agent_id: str) -> list[str]:
        """获取 Agent 的任务历史"""
        async with self._lock:
            return self._agent_history.get(agent_id, []).copy()

    # ==================== Skill 接口 ====================

    async def skill_list_running(self) -> dict:
        """Skill: 列出所有运行中的任务"""
        data = await self.get_all_running()
        return {
            "operation": "list_running",
            "success": True,
            "data": data,
            "message": f"当前有 {len(data)} 个任务正在运行"
        }

    async def skill_search(self, keyword: str) -> dict:
        """Skill: 按关键词搜索"""
        data = await self.search_tasks(keyword)
        return {
            "operation": "search_by_keyword",
            "success": True,
            "data": data,
            "message": f"找到 {len(data)} 个匹配的任务"
        }

    async def skill_get_task_info(self, task_id: str) -> dict:
        """Skill: 获取任务详情"""
        agent_id = await self.get_agent_by_task(task_id)
        if not agent_id:
            return {
                "operation": "get_task_info",
                "success": False,
                "message": f"未找到任务 {task_id}"
            }

        info = await self.get_task_by_agent(agent_id)
        if not info:
            return {
                "operation": "get_task_info",
                "success": False,
                "message": f"未找到任务 {task_id}"
            }

        return {
            "operation": "get_task_info",
            "success": True,
            "data": {
                "task_id": info.task_id,
                "agent_id": agent_id,
                "description": info.description,
                "status": info.status.value,
                "result": info.result if info.status == TaskStatus.COMPLETED else None,
                "error": info.error if info.status == TaskStatus.FAILED else None
            },
            "message": "任务信息获取成功"
        }

    async def skill_get_agent_task(self, agent_id: str) -> dict:
        """Skill: 获取 Agent 的任务"""
        info = await self.get_task_by_agent(agent_id)
        if not info:
            return {
                "operation": "get_agent_task",
                "success": False,
                "message": f"Agent {agent_id} 当前没有任务"
            }

        return {
            "operation": "get_agent_task",
            "success": True,
            "data": {
                "agent_id": agent_id,
                "task_id": info.task_id,
                "description": info.description,
                "status": info.status.value,
                "result": info.result if info.status == TaskStatus.COMPLETED else None
            },
            "message": "Agent 任务信息获取成功"
        }

    async def skill_handle(self, operation: str, params: dict) -> dict:
        """Skill 统一处理入口"""
        if operation == "list_running":
            return await self.skill_list_running()
        elif operation == "search_by_keyword":
            return await self.skill_search(params.get("keyword", ""))
        elif operation == "get_task_info":
            return await self.skill_get_task_info(params.get("task_id", ""))
        elif operation == "get_agent_task":
            return await self.skill_get_agent_task(params.get("agent_id", ""))
        else:
            return {
                "success": False,
                "message": f"未知操作: {operation}"
            }


# 全局单例
_tracker: Optional[AgentTaskTracker] = None


def get_agent_tracker() -> AgentTaskTracker:
    """获取追踪器单例"""
    global _tracker
    if _tracker is None:
        _tracker = AgentTaskTracker()
    return _tracker
