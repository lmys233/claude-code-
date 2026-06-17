"""
Scheduler - 调度器
监听任务队列和集群状态，有任务且有空闲 Agent 时执行调度
"""

import asyncio
import logging
from typing import Callable, Awaitable, Optional

logger = logging.getLogger("plan_executor.scheduler")


class Scheduler:
    """
    调度器

    行为：
    - 监听 retry_queue 和 dep_queue
    - 监听集群空闲 Agent 数量
    - 有任务在队列 AND 有空闲 Agent → 调度任务
    """

    def __init__(
        self,
        get_idle_count: Callable[[], Awaitable[int]],
        dispatch: Callable[[str], Awaitable[bool]],
    ):
        """
        Args:
            get_idle_count: 获取当前空闲 Agent 数量的函数
            dispatch: 调度任务的函数，接受 task_id，返回是否成功
        """
        self._get_idle_count = get_idle_count
        self._dispatch = dispatch
        self._running = False
        self._task: asyncio.Task | None = None
        self._retry_queue_check_interval = 5  # 秒
        self._cluster_check_interval = 1  # 秒

    async def start(self):
        """启动调度器"""
        if self._running:
            logger.warning("[Scheduler] 调度器已在运行")
            return

        self._running = True
        self._task = asyncio.create_task(self._run())
        logger.info("[Scheduler] 调度器已启动")

    async def stop(self):
        """停止调度器"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("[Scheduler] 调度器已停止")

    async def _run(self):
        """主循环"""
        while self._running:
            try:
                await self._try_schedule()
            except Exception as e:
                logger.error(f"[Scheduler] 调度出错: {e}")

            await asyncio.sleep(self._cluster_check_interval)

    async def _try_schedule(self):
        """尝试调度"""
        # 获取空闲 Agent 数量
        idle_count = await self._get_idle_count()

        if idle_count <= 0:
            # 无空闲 Agent，稍后重试
            return

        # 通知外部有空闲 Agent，可以触发 dep_queue 检查
        # 这个由外部通过回调处理

    async def try_dispatch(self, task_id: str) -> bool:
        """
        尝试调度单个任务

        Args:
            task_id: 任务 ID

        Returns:
            bool: 是否调度成功
        """
        idle_count = await self._get_idle_count()
        if idle_count <= 0:
            logger.info(f"[Scheduler] 无空闲 Agent，无法调度: {task_id}")
            return False

        try:
            success = await self._dispatch(task_id)
            if success:
                logger.info(f"[Scheduler] 任务调度成功: {task_id}")
            else:
                logger.warning(f"[Scheduler] 任务调度失败: {task_id}")
            return success
        except Exception as e:
            logger.error(f"[Scheduler] 调度异常: {task_id}, {e}")
            return False
