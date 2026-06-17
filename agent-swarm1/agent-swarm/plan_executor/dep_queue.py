"""
DependencyQueue - 依赖等待队列
当任务的依赖未满足时，进入此队列等待
每次集群任务完成时，检查队列中的任务是否可以被唤醒
"""

import logging
from dataclasses import dataclass
from typing import Callable, Awaitable

from .registry import TaskRegistry, TaskStatus

logger = logging.getLogger("plan_executor.dep_queue")


@dataclass
class QueuedTask:
    """队列中的任务"""
    task_id: str
    description: str
    depends_on: list[str]
    blocked_by: set[str]  # 还未完成的依赖

    def is_unblocked(self) -> bool:
        """是否所有依赖都已满足"""
        return len(self.blocked_by) == 0


class DependencyQueue:
    """
    依赖等待队列

    行为：
    - 任务依赖未满足时入队
    - 每次有任务完成时，检查是否有任务可以被唤醒
    - 唤醒时从队列移除，调用回调函数提交调度
    """

    def __init__(self, registry: TaskRegistry):
        self._queue: dict[str, QueuedTask] = {}  # task_id -> QueuedTask
        self._waiting_for: dict[str, set[str]] = {}  # dep_id -> {task_ids}
        self._registry = registry
        self._on_ready: Callable[[str], Awaitable[None]] | None = None

    def set_on_ready_callback(self, callback: Callable[[str], Awaitable[None]]):
        """设置任务就绪时的回调"""
        self._on_ready = callback

    def enqueue(self, task_id: str, description: str, depends_on: list[str]) -> bool:
        """
        入队

        Args:
            task_id: 任务 ID
            description: 任务简介
            depends_on: 依赖的任务 ID 列表

        Returns:
            bool: 是否入队成功
        """
        # 计算还未完成的依赖
        blocked_by = set()
        for dep_id in depends_on:
            dep = self._registry.get(dep_id)
            if not dep or dep.status != TaskStatus.COMPLETED:
                blocked_by.add(dep_id)

        if task_id in self._queue:
            logger.warning(f"[DepQueue] 任务已在队列中: {task_id}")
            return False

        qt = QueuedTask(
            task_id=task_id,
            description=description,
            depends_on=depends_on,
            blocked_by=blocked_by,
        )
        self._queue[task_id] = qt

        # 更新反向索引
        for dep_id in blocked_by:
            if dep_id not in self._waiting_for:
                self._waiting_for[dep_id] = set()
            self._waiting_for[dep_id].add(task_id)

        logger.info(
            f"[DepQueue] 入队: {task_id}, 简介: {description[:50]}..., "
            f"等待依赖: {list(blocked_by)}"
        )
        return True

    def dequeue(self, task_id: str) -> QueuedTask | None:
        """出队（手动移除）"""
        qt = self._queue.pop(task_id, None)
        if qt:
            for dep_id in qt.depends_on:
                self._waiting_for.get(dep_id, set()).discard(task_id)
            logger.info(f"[DepQueue] 出队: {task_id}")
        return qt

    def on_task_completed(self, completed_task_id: str) -> list[str]:
        """
        当有任务完成时调用

        检查队列中是否有任务可以唤醒

        Returns:
            list[str]: 被唤醒的任务 ID 列表
        """
        awakened = []

        waiting_tasks = self._waiting_for.get(completed_task_id, set()).copy()

        for task_id in waiting_tasks:
            qt = self._queue.get(task_id)
            if not qt:
                continue

            # 移除已完成的依赖
            qt.blocked_by.discard(completed_task_id)

            logger.info(
                f"[DepQueue] 任务完成，触发检查: {task_id}, "
                f"剩余阻塞依赖: {list(qt.blocked_by)}"
            )

            # 检查是否所有依赖都已满足
            if qt.is_unblocked():
                self.dequeue(task_id)
                awakened.append(task_id)
                logger.info(f"[DepQueue] 任务就绪，唤醒: {task_id}, 简介: {qt.description[:50]}...")

                # 调用回调
                if self._on_ready:
                    import asyncio
                    asyncio.create_task(self._on_ready(task_id))

        return awakened

    def size(self) -> int:
        """队列大小"""
        return len(self._queue)

    def get_all(self) -> list[QueuedTask]:
        """获取队列所有任务"""
        return list(self._queue.values())

    def get_waiting_for(self, task_id: str) -> list[str]:
        """获取任务等待的依赖"""
        qt = self._queue.get(task_id)
        return list(qt.blocked_by) if qt else []
