"""
PlanExecutor - 计划执行器
串联所有模块：注册表、依赖分析、队列管理、调度、任务完成反馈
"""

import asyncio
import logging
import uuid
from typing import Callable, Awaitable, Optional

from .registry import TaskRegistry, TaskEntry, TaskStatus
from .dep_queue import DependencyQueue
from .retry_queue import RetryQueue
from .dependency_analyzer import DependencyAnalyzer
from .scheduler import Scheduler

logger = logging.getLogger("plan_executor.engine")


class PlanExecutor:
    """
    计划执行器

    核心流程：
    1. create_plan() - 创建计划，LLM 分析依赖，注册任务
    2. submit_plan() - 提交计划，尝试调度可执行的任务
    3. on_task_completed() - 任务完成反馈，唤醒等待者
    4. on_task_failed() - 任务失败反馈，重试或上报
    """

    def __init__(
        self,
        gateway_client,
        llm_client=None,
        cluster_status_fn: Callable[[], Awaitable[dict]] = None,
    ):
        """
        Args:
            gateway_client: Gateway 客户端，用于与集群通信
            llm_client: LLM 客户端，用于依赖分析
            cluster_status_fn: 获取集群状态的函数
        """
        self._gateway = gateway_client
        self._registry = TaskRegistry()
        self._dep_queue = DependencyQueue(self._registry)
        self._retry_queue = RetryQueue()
        self._analyzer = DependencyAnalyzer(llm_client)

        # 调度器
        self._scheduler = Scheduler(
            get_idle_count=self._get_idle_agent_count,
            dispatch=self._dispatch_to_gateway,
        )

        # 回调设置
        self._dep_queue.set_on_ready_callback(self._on_task_ready_to_dispatch)
        self._retry_queue.set_on_retry_callback(self._on_task_ready_to_dispatch)

        # 失败上报回调
        self._failure_callback: Callable[[list[str], dict], Awaitable[None]] | None = None

        self._cluster_status_fn = cluster_status_fn or self._default_cluster_status

    def set_failure_callback(self, callback: Callable[[list[str], dict], Awaitable[None]]):
        """设置失败上报回调"""
        self._failure_callback = callback

    # ==================== 公开 API ====================

    async def create_plan(
        self,
        requirement: str,
        subtasks: list[dict],
    ) -> str:
        """
        创建任务计划

        Args:
            requirement: 原始需求描述
            subtasks: 子任务列表 [{"task_id": "...", "description": "..."}, ...]

        Returns:
            str: plan_id
        """
        plan_id = f"plan_{uuid.uuid4().hex[:8]}"
        logger.info(f"[Engine] 创建计划: {plan_id}，子任务数: {len(subtasks)}")

        # 获取已完成任务的概要
        all_briefs = self._registry.get_all_briefs()
        completed = all_briefs["completed"]

        if completed:
            logger.info(f"[Engine] 已完成任务数: {len(completed)}，进行依赖分析")
            # LLM 分析依赖
            dependencies = await self._analyzer.analyze(subtasks, completed)
        else:
            logger.info("[Engine] 无已完成任务，跳过依赖分析")
            dependencies = []

        # 构建依赖映射
        dep_map = {d["task_id"]: d.get("depends_on", []) for d in dependencies}

        # 批量注册任务
        for task in subtasks:
            task_id = task["task_id"]
            depends_on = dep_map.get(task_id, [])
            self._registry.register(
                task_id=task_id,
                description=task["description"],
                depends_on=depends_on,
                reviewer_agent_id=task.get("reviewer_agent_id"),
                acceptor=task.get("acceptor", "requester"),
            )

        logger.info(f"[Engine] 计划 {plan_id} 创建完成")
        return plan_id

    async def submit_plan(self, plan_id: str) -> dict:
        """
        提交任务计划

        尝试调度所有可执行的任务

        Returns:
            dict: 提交结果
        """
        logger.info(f"[Engine] 提交计划: {plan_id}")

        # 获取所有注册的任务
        pending_tasks = self._registry.get_pending_tasks()
        waiting_dep_tasks = self._registry.get_waiting_dep_tasks()

        dispatched = []
        enqueued_dep = []
        enqueued_retry = []

        # 处理等待调度的任务
        for task in pending_tasks:
            if self._registry.are_all_dependencies_met(task.task_id):
                # 依赖都满足，尝试调度
                success = await self._dispatch_to_gateway(task.task_id)
                if success:
                    dispatched.append(task.task_id)
                else:
                    # 调度失败（可能无空闲 Agent），进入 retry_queue
                    self._retry_queue.enqueue(task.task_id, task.description, task.retry_count)
                    enqueued_retry.append(task.task_id)
            else:
                # 有未满足的依赖，进入 dep_queue
                self._dep_queue.enqueue(task.task_id, task.description, task.depends_on)
                self._registry.update_status(task.task_id, TaskStatus.WAITING_DEP)
                enqueued_dep.append(task.task_id)

        # 处理之前就在等待依赖的任务（dep_queue 会在任务完成时自动检查）

        return {
            "plan_id": plan_id,
            "dispatched": dispatched,
            "enqueued_dep": enqueued_dep,
            "enqueued_retry": enqueued_retry,
        }

    async def on_task_completed(self, task_id: str, result: dict, result_summary: str = None):
        """
        任务完成回调

        Args:
            task_id: 任务 ID
            result: 原始结果
            result_summary: 结果摘要
        """
        logger.info(f"[Engine] 任务完成回调: {task_id}")

        # 更新注册表
        self._registry.complete(task_id, result, result_summary)

        # 从 retry_queue 移除（如果在的话）
        self._retry_queue.dequeue(task_id)

        # 触发 dep_queue 检查
        awakened = self._dep_queue.on_task_completed(task_id)

        logger.info(f"[Engine] 任务 {task_id} 完成，唤醒 {len(awakened)} 个等待任务")

    async def on_task_failed(
        self,
        task_id: str,
        error_info: str,
        can_retry: bool = True,
    ):
        """
        任务失败回调

        Args:
            task_id: 任务 ID
            error_info: 错误信息
            can_retry: 是否可以重试
        """
        logger.warning(f"[Engine] 任务失败: {task_id}, 可重试: {can_retry}")

        entry = self._registry.get(task_id)
        if not entry:
            logger.error(f"[Engine] 任务不存在: {task_id}")
            return

        # 如果可以重试
        if can_retry and entry.can_retry():
            self._registry.increment_retry(task_id)
            self._retry_queue.enqueue(task_id, entry.description, entry.retry_count)
            logger.info(f"[Engine] 任务进入重试队列: {task_id}")
        else:
            # 不可重试，标记失败
            self._registry.fail(task_id, error_info)

            # 找出所有依赖此任务的任务
            affected = self._registry.get_dependents(task_id)

            # 上报给 Claude Code
            if self._failure_callback:
                await self._failure_callback([task_id], {
                    "error": error_info,
                    "affected_tasks": affected,
                })

    # ==================== 内部方法 ====================

    async def _on_task_ready_to_dispatch(self, task_id: str):
        """任务就绪可以调度时的回调"""
        logger.info(f"[Engine] 任务就绪，待调度: {task_id}")
        entry = self._registry.get(task_id)
        if entry:
            await self._dispatch_to_gateway(task_id)

    async def _dispatch_to_gateway(self, task_id: str) -> bool:
        """通过 Gateway 下发任务"""
        entry = self._registry.get(task_id)
        if not entry:
            logger.error(f"[Engine] 任务不存在，无法调度: {task_id}")
            return False

        try:
            # 1. 先在 Gateway 创建任务（如果已存在会静默忽略）
            try:
                await self._gateway.create_tasks([{
                    "task_id": task_id,
                    "description": entry.description,
                    "depends_on": entry.depends_on,
                    "reviewer_agent_id": entry.reviewer_agent_id,
                    "acceptor": entry.acceptor,
                }])
                logger.info(f"[Engine] 任务已在Gateway创建: {task_id}")
            except Exception as create_err:
                # 任务可能已存在，忽略创建错误
                logger.debug(f"[Engine] 任务创建返回（非致命）: {task_id}, {create_err}")

            # 2. 下发任务
            await self._gateway.dispatch_task(task_id)
            self._registry.update_status(task_id, TaskStatus.DISPATCHED)
            # 从 retry_queue 移除
            self._retry_queue.on_task_dispatched(task_id)
            logger.info(f"[Engine] 任务下发成功: {task_id}")
            return True
        except Exception as e:
            logger.error(f"[Engine] 任务下发失败: {task_id}, {e}")
            return False

    async def _get_idle_agent_count(self) -> int:
        """获取空闲 Agent 数量"""
        try:
            status = await self._cluster_status_fn()
            if "idle_agents" in status:
                return status.get("idle_agents", 0)
            if "cluster" in status:
                return status["cluster"].get("idle_agents", 0)
            if "agent_pool" in status:
                return status["agent_pool"].get("idle_agents", 0)
            return 0
        except Exception as e:
            logger.error(f"[Engine] 获取集群状态失败: {e}")
            return 0

    async def _default_cluster_status(self) -> dict:
        """默认集群状态获取（通过 gateway）"""
        try:
            return await self._gateway.get_cluster_status()
        except:
            return {"idle_agents": 0}

    # ==================== 状态查询 ====================

    def get_plan_status(self, plan_id: str = None) -> dict:
        """获取计划状态"""
        briefs = self._registry.get_all_briefs()
        return {
            "plan_id": plan_id,
            "registry": briefs,
            "dep_queue_size": self._dep_queue.size(),
            "retry_queue_size": self._retry_queue.size(),
            "total_tasks": sum(len(items) for items in briefs.values()),
            "completed_tasks": len(briefs["completed"]),
            "failed_tasks": len(briefs["failed"]),
            "dispatched_tasks": len(briefs["dispatched"]),
            "waiting_dep_tasks": len(briefs["waiting_dep"]),
            "pending_tasks": len(briefs["pending"]),
        }

    async def start_scheduler(self):
        """启动调度器"""
        await self._scheduler.start()

    async def stop_scheduler(self):
        """停止调度器"""
        await self._scheduler.stop()
