"""
RetryQueue - 重试调度队列
当任务失败后，进入此队列等待重新调度
"""

import logging
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Awaitable

logger = logging.getLogger("plan_executor.retry_queue")


@dataclass
class RetryTask:
    """重试队列中的任务"""
    task_id: str
    description: str
    retry_count: int
    next_retry_at: datetime
    backoff_seconds: int

    def can_retry(self) -> bool:
        """是否到了可以重试的时间"""
        return datetime.now() >= self.next_retry_at

    def calc_next_backoff(self) -> int:
        """计算下一次退避时间（指数退避）"""
        return min(self.backoff_seconds * 2, 300)  # 最多5分钟


class RetryQueue:
    """
    重试调度队列

    行为：
    - 任务失败后入队
    - 维护退避时间
    - 调度器检查是否有任务可以重试
    """

    def __init__(self):
        self._queue: dict[str, RetryTask] = {}  # task_id -> RetryTask
        self._on_retry: Callable[[str], Awaitable[None]] | None = None

    def set_on_retry_callback(self, callback: Callable[[str], Awaitable[None]]):
        """设置重试时的回调"""
        self._on_retry = callback

    def enqueue(self, task_id: str, description: str, retry_count: int = 0) -> bool:
        """
        入队

        Args:
            task_id: 任务 ID
            description: 任务简介
            retry_count: 当前重试次数

        Returns:
            bool: 是否入队成功
        """
        if task_id in self._queue:
            logger.warning(f"[RetryQueue] 任务已在队列中: {task_id}")
            return False

        # 初始退避时间 10 秒，指数增长
        backoff = 10 * (2 ** retry_count)

        rt = RetryTask(
            task_id=task_id,
            description=description,
            retry_count=retry_count,
            next_retry_at=datetime.now() + timedelta(seconds=backoff),
            backoff_seconds=backoff,
        )
        self._queue[task_id] = rt

        logger.info(
            f"[RetryQueue] 入队: {task_id}, 简介: {description[:50]}..., "
            f"重试次数: {retry_count}, 退避: {backoff}秒"
        )
        return True

    def dequeue(self, task_id: str) -> RetryTask | None:
        """出队"""
        rt = self._queue.pop(task_id, None)
        if rt:
            logger.info(f"[RetryQueue] 出队: {task_id}")
        return rt

    def get_ready_tasks(self) -> list[RetryTask]:
        """
        获取所有可以重试的任务

        调度器应该定期调用此方法
        """
        ready = []
        for rt in self._queue.values():
            if rt.can_retry():
                ready.append(rt)
        return ready

    def on_task_dispatched(self, task_id: str) -> bool:
        """
        任务被重新调度时，从队列移除

        Returns:
            bool: 是否移除成功
        """
        rt = self.dequeue(task_id)
        return rt is not None

    def increment_retry(self, task_id: str) -> bool:
        """
        增加重试计数并更新退避时间

        Returns:
            bool: 是否更新成功（可能任务已不在队列中）
        """
        rt = self._queue.get(task_id)
        if not rt:
            return False

        rt.retry_count += 1
        rt.backoff_seconds = rt.calc_next_backoff()
        rt.next_retry_at = datetime.now() + timedelta(seconds=rt.backoff_seconds)

        logger.info(
            f"[RetryQueue] 重试计数更新: {task_id} -> {rt.retry_count}, "
            f"下次退避: {rt.backoff_seconds}秒"
        )
        return True

    def size(self) -> int:
        """队列大小"""
        return len(self._queue)

    def get_all(self) -> list[RetryTask]:
        """获取队列所有任务"""
        return list(self._queue.values())

    def get_wait_time(self, task_id: str) -> float:
        """获取任务距离下次重试的秒数"""
        rt = self._queue.get(task_id)
        if not rt:
            return 0.0
        delta = rt.next_retry_at - datetime.now()
        return max(0.0, delta.total_seconds())
