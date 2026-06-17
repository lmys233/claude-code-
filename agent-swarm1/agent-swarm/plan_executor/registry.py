"""
TaskRegistry - 任务注册表
维护任务的状态、简介、结果摘要
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional

logger = logging.getLogger("plan_executor.registry")


class TaskStatus(str, Enum):
    """任务状态"""
    PENDING = "pending"           # 等待调度
    WAITING_DEP = "waiting_dep"   # 等待依赖
    DISPATCHED = "dispatched"     # 已下发
    COMPLETED = "completed"       # 已完成
    FAILED = "failed"             # 失败


@dataclass
class TaskEntry:
    """
    任务注册表条目

    Attributes:
        task_id: 任务唯一标识
        description: 任务简介
        status: 当前状态
        result_summary: 结果摘要（给 LLM 和用户展示用）
        result_raw: 原始结果（完整数据）
        depends_on: 依赖的任务 ID 列表
        created_at: 创建时间
        completed_at: 完成时间
        dispatched_at: 下发时间
        retry_count: 已重试次数
        max_retries: 最大重试次数
        error_info: 错误信息（失败时）
    """
    task_id: str
    description: str
    status: TaskStatus = TaskStatus.PENDING
    result_summary: Optional[str] = None
    result_raw: Optional[dict] = None
    depends_on: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    completed_at: Optional[str] = None
    dispatched_at: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 3
    error_info: Optional[str] = None
    reviewer_agent_id: Optional[str] = None
    acceptor: Optional[str] = None

    def can_retry(self) -> bool:
        """是否可以重试"""
        return self.retry_count < self.max_retries

    def to_brief(self) -> dict:
        """转给小任务概要（给 LLM 用）"""
        return {
            "task_id": self.task_id,
            "description": self.description[:100] if self.description else "",  # 限制长度
            "result_summary": self.result_summary[:50] if self.result_summary else None,  # 限制长度
            "reviewer_agent_id": self.reviewer_agent_id,
            "acceptor": self.acceptor,
        }


class TaskRegistry:
    """
    任务注册表

    提供任务注册、状态更新、查询等功能
    """

    def __init__(self):
        self._entries: dict[str, TaskEntry] = {}

    def register(
        self,
        task_id: str,
        description: str,
        depends_on: list[str] = None,
        reviewer_agent_id: str | None = None,
        acceptor: str | None = None,
    ) -> TaskEntry:
        """
        注册一个新任务

        Args:
            task_id: 任务 ID
            description: 任务简介
            depends_on: 依赖的任务 ID 列表

        Returns:
            TaskEntry: 创建的任务条目
        """
        entry = TaskEntry(
            task_id=task_id,
            description=description,
            depends_on=depends_on or [],
            reviewer_agent_id=reviewer_agent_id,
            acceptor=acceptor,
        )
        self._entries[task_id] = entry
        logger.info(f"[Registry] 注册新任务: {task_id}, 简介: {description[:50]}...")
        return entry

    def register_batch(self, tasks: list[dict]) -> list[TaskEntry]:
        """
        批量注册任务

        Args:
            tasks: [{"task_id": "...", "description": "...", "depends_on": [...]}, ...]

        Returns:
            list[TaskEntry]: 创建的任务条目列表
        """
        entries = []
        for t in tasks:
            entry = self.register(
                task_id=t["task_id"],
                description=t["description"],
                depends_on=t.get("depends_on", []),
                reviewer_agent_id=t.get("reviewer_agent_id"),
                acceptor=t.get("acceptor"),
            )
            entries.append(entry)
        logger.info(f"[Registry] 批量注册 {len(tasks)} 个任务")
        return entries

    def get(self, task_id: str) -> Optional[TaskEntry]:
        """获取任务条目"""
        return self._entries.get(task_id)

    def update_status(self, task_id: str, status: TaskStatus) -> bool:
        """更新任务状态"""
        entry = self._entries.get(task_id)
        if not entry:
            logger.warning(f"[Registry] 任务不存在，无法更新状态: {task_id}")
            return False

        old_status = entry.status
        entry.status = status

        if status == TaskStatus.DISPATCHED and not entry.dispatched_at:
            entry.dispatched_at = datetime.now().isoformat()

        logger.info(f"[Registry] 任务状态更新: {task_id} {old_status} -> {status}")
        return True

    def complete(self, task_id: str, result: dict, result_summary: str = None) -> bool:
        """
        标记任务完成

        Args:
            task_id: 任务 ID
            result: 原始结果
            result_summary: 结果摘要（压缩后的，给 LLM 用）
        """
        entry = self._entries.get(task_id)
        if not entry:
            logger.warning(f"[Registry] 任务不存在，无法完成: {task_id}")
            return False

        entry.status = TaskStatus.COMPLETED
        entry.completed_at = datetime.now().isoformat()
        entry.result_raw = result
        entry.result_summary = result_summary or self._default_summary(result)

        logger.info(f"[Registry] 任务完成: {task_id}, 摘要: {entry.result_summary[:50]}...")
        return True

    def fail(self, task_id: str, error_info: str) -> bool:
        """标记任务失败"""
        entry = self._entries.get(task_id)
        if not entry:
            logger.warning(f"[Registry] 任务不存在，无法标记失败: {task_id}")
            return False

        entry.status = TaskStatus.FAILED
        entry.completed_at = datetime.now().isoformat()
        entry.error_info = error_info

        logger.warning(f"[Registry] 任务失败: {task_id}, 错误: {error_info[:100]}...")
        return True

    def increment_retry(self, task_id: str) -> bool:
        """增加重试计数"""
        entry = self._entries.get(task_id)
        if not entry:
            return False
        entry.retry_count += 1
        logger.info(f"[Registry] 任务重试计数: {task_id} -> {entry.retry_count}/{entry.max_retries}")
        return True

    def get_completed_tasks(self) -> list[TaskEntry]:
        """获取所有已完成的任务"""
        return [e for e in self._entries.values() if e.status == TaskStatus.COMPLETED]

    def get_pending_tasks(self) -> list[TaskEntry]:
        """获取所有等待调度的任务"""
        return [e for e in self._entries.values() if e.status == TaskStatus.PENDING]

    def get_waiting_dep_tasks(self) -> list[TaskEntry]:
        """获取所有等待依赖的任务"""
        return [e for e in self._entries.values() if e.status == TaskStatus.WAITING_DEP]

    def get_failed_tasks(self) -> list[TaskEntry]:
        """获取所有失败的任务"""
        return [e for e in self._entries.values() if e.status == TaskStatus.FAILED]

    def get_dispatched_tasks(self) -> list[TaskEntry]:
        """获取所有已下发的任务"""
        return [e for e in self._entries.values() if e.status == TaskStatus.DISPATCHED]

    def get_all_briefs(self) -> dict:
        """
        获取所有任务的概要信息

        用于 LLM 分析依赖
        """
        return {
            "completed": [e.to_brief() for e in self.get_completed_tasks()],
            "pending": [e.to_brief() for e in self.get_pending_tasks()],
            "waiting_dep": [e.to_brief() for e in self.get_waiting_dep_tasks()],
            "failed": [e.to_brief() for e in self.get_failed_tasks()],
            "dispatched": [e.to_brief() for e in self.get_dispatched_tasks()],
        }

    def get_dependents(self, task_id: str) -> list[str]:
        """获取所有依赖指定任务的任务 ID"""
        return [
            e.task_id
            for e in self._entries.values()
            if task_id in e.depends_on
        ]

    def are_all_dependencies_met(self, task_id: str) -> bool:
        """检查任务的所有依赖是否都已完成"""
        entry = self._entries.get(task_id)
        if not entry:
            return False

        for dep_id in entry.depends_on:
            dep = self._entries.get(dep_id)
            if not dep or dep.status != TaskStatus.COMPLETED:
                return False
        return True

    @staticmethod
    def _default_summary(result: dict) -> str:
        """生成默认结果摘要"""
        if not result:
            return "无结果"
        # 简单截断
        import json
        s = json.dumps(result, ensure_ascii=False)
        if len(s) > 100:
            return s[:100] + "..."
        return s
