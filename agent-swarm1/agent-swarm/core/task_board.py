"""
TaskBoard - 任务看板
维护子任务状态，支持 Plan Model 打勾标记
"""

import asyncio
from collections import defaultdict
from datetime import datetime
from typing import Optional

from .models import SubTask, TaskCallbackRequest, TaskInfo, TaskStatus


class TaskBoard:
    """
    任务看板
    维护子任务状态，支持 pending/dispatched/completed 三态

    Claude Code 可以：
    1. 添加子任务
    2. 标记任务已下发（dispatched）
    3. 标记任务已完成（打勾）
    4. 查询待下发的任务
    5. 生成 Markdown 进度报告
    """

    def __init__(self):
        # task_id -> TaskInfo
        self._tasks: dict[str, TaskInfo] = {}

        # 任务列表（保持顺序）
        self._task_order: list[str] = []

        # 状态索引
        self._pending_tasks: set[str] = set()
        self._dispatched_tasks: set[str] = set()
        self._running_tasks: set[str] = set()
        self._completed_tasks: set[str] = set()
        self._failed_tasks: set[str] = set()

        # 锁
        self._lock = asyncio.Lock()

    # ==================== 任务管理 ====================

    async def add_task(self, task: SubTask) -> TaskInfo:
        """添加子任务"""
        async with self._lock:
            info = TaskInfo(
                task_id=task.task_id,
                description=task.description,
                task_type=task.task_type,
                status=TaskStatus.PENDING,
                depends_on=task.depends_on,
                reviewer_agent_id=task.reviewer_agent_id,
                acceptor=task.acceptor,
                input_schema=task.input_schema,
                output_schema=task.output_schema,
            )

            self._tasks[task.task_id] = info
            self._task_order.append(task.task_id)
            self._pending_tasks.add(task.task_id)

            return info

    async def add_tasks(self, tasks: list[SubTask]) -> list[TaskInfo]:
        """批量添加子任务"""
        results = []
        for task in tasks:
            info = await self.add_task(task)
            results.append(info)
        return results

    async def dispatch_task(self, task_id: str, agent_id: str) -> bool:
        """标记任务已下发"""
        async with self._lock:
            if task_id not in self._tasks:
                return False

            task = self._tasks[task_id]
            if task.status != TaskStatus.PENDING:
                return False

            task.status = TaskStatus.DISPATCHED
            task.dispatched_at = datetime.now().isoformat()

            self._pending_tasks.discard(task_id)
            self._dispatched_tasks.add(task_id)

            return True

    async def start_task(self, task_id: str, agent_id: str | None = None) -> bool:
        """标记任务已被真实 Agent 接收并开始执行。"""
        async with self._lock:
            if task_id not in self._tasks:
                return False

            task = self._tasks[task_id]
            if task.status == TaskStatus.RUNNING:
                return True
            if task.status not in {TaskStatus.PENDING, TaskStatus.DISPATCHED}:
                return False

            task.status = TaskStatus.RUNNING
            if not task.dispatched_at:
                task.dispatched_at = datetime.now().isoformat()

            self._pending_tasks.discard(task_id)
            self._dispatched_tasks.discard(task_id)
            self._running_tasks.add(task_id)

            return True

    async def complete_task(
        self,
        task_id: str,
        result: Optional[dict] = None
    ) -> bool:
        """标记任务已完成（打勾）"""
        async with self._lock:
            if task_id not in self._tasks:
                return False

            task = self._tasks[task_id]
            task.status = TaskStatus.COMPLETED
            task.completed_at = datetime.now().isoformat()
            task.result = result

            self._dispatched_tasks.discard(task_id)
            self._running_tasks.discard(task_id)
            self._completed_tasks.add(task_id)

            return True

    async def fail_task(self, task_id: str, error: str) -> bool:
        """标记任务失败"""
        async with self._lock:
            if task_id not in self._tasks:
                return False

            task = self._tasks[task_id]
            task.status = TaskStatus.FAILED
            task.completed_at = datetime.now().isoformat()
            task.error = error

            self._dispatched_tasks.discard(task_id)
            self._running_tasks.discard(task_id)
            self._failed_tasks.add(task_id)

            return True

    async def retry_task(self, task_id: str) -> bool:
        """重试任务"""
        async with self._lock:
            if task_id not in self._tasks:
                return False

            task = self._tasks[task_id]
            if task.status != TaskStatus.FAILED:
                return False

            task.status = TaskStatus.PENDING
            task.error = None
            task.completed_at = None
            task.retry_count += 1

            self._failed_tasks.discard(task_id)
            self._running_tasks.discard(task_id)
            self._dispatched_tasks.discard(task_id)
            self._pending_tasks.add(task_id)

            return True

    # ==================== 查询接口 ====================

    async def get_task(self, task_id: str) -> Optional[TaskInfo]:
        """获取任务信息"""
        return self._tasks.get(task_id)

    async def get_task_status(self, task_id: str) -> Optional[TaskStatus]:
        """获取任务状态"""
        task = self._tasks.get(task_id)
        return task.status if task else None

    async def get_pending_tasks(self) -> list[str]:
        """获取待下发的任务（依赖都已完成）"""
        result = []

        async with self._lock:
            for task_id in self._pending_tasks:
                task = self._tasks[task_id]

                # 检查依赖是否都已完成
                deps_completed = all(
                    self._tasks.get(dep_id, TaskInfo(task_id="", description="")).status == TaskStatus.COMPLETED
                    for dep_id in task.depends_on
                )

                if deps_completed:
                    result.append(task_id)

        return result

    async def get_all_pending(self) -> list[str]:
        """获取所有待下发的任务（包括依赖未满足的）"""
        async with self._lock:
            return list(self._pending_tasks)

    async def get_dispatched_tasks(self) -> list[str]:
        """获取已下发的任务"""
        async with self._lock:
            return list(self._dispatched_tasks)

    async def get_running_tasks(self) -> list[str]:
        """获取执行中的任务"""
        async with self._lock:
            return list(self._running_tasks)

    async def get_completed_tasks(self) -> list[str]:
        """获取已完成的任务"""
        async with self._lock:
            return list(self._completed_tasks)

    async def get_failed_tasks(self) -> list[str]:
        """获取失败的任务"""
        async with self._lock:
            return list(self._failed_tasks)

    async def get_all_tasks(self) -> list[TaskInfo]:
        """获取所有任务"""
        async with self._lock:
            return [self._tasks[tid] for tid in self._task_order]

    # ==================== 进度报告 ====================

    async def generate_markdown_report(self) -> str:
        """生成打勾形式的 Markdown 报告"""
        async with self._lock:
            total = len(self._tasks)
            completed = len(self._completed_tasks)
            dispatched = len(self._dispatched_tasks)
            running = len(self._running_tasks)
            pending = len(self._pending_tasks)
            failed = len(self._failed_tasks)

            lines = [
                f"## 任务进度 ({completed}/{total})",
                ""
            ]

            # 统计行
            lines.append(f"| 状态 | 数量 |")
            lines.append(f"|------|------|")
            lines.append(f"| ✅ 已完成 | {completed} |")
            lines.append(f"| 🔄 已下发 | {dispatched} |")
            lines.append(f"| 🚀 执行中 | {running} |")
            lines.append(f"| ⏳ 待下发 | {pending} |")
            lines.append(f"| ❌ 失败 | {failed} |")
            lines.append("")

            # 任务列表
            lines.append("## 任务详情")
            lines.append("")

            for task_id in self._task_order:
                task = self._tasks[task_id]
                checkbox = self._get_checkbox(task.status)
                status_text = self._get_status_text(task.status)
                dep_info = f" (依赖: {', '.join(task.depends_on)})" if task.depends_on else ""

                lines.append(
                    f"- [{checkbox}] **{task_id}**: {task.description}"
                    f"{dep_info} - {status_text}"
                )
                if task.result:
                    workspace_path = task.result.get("workspace_path")
                    changed_files = task.result.get("changed_files") or []
                    if workspace_path:
                        lines.append(f"  - 产物目录: `{workspace_path}`")
                    if changed_files:
                        files = ", ".join(f"`{file_path}`" for file_path in changed_files[:20])
                        suffix = " ..." if len(changed_files) > 20 else ""
                        lines.append(f"  - 变更文件: {files}{suffix}")

            return "\n".join(lines)

    def _get_checkbox(self, status: TaskStatus) -> str:
        """获取状态对应的勾选框"""
        mapping = {
            TaskStatus.COMPLETED: "x",
            TaskStatus.DISPATCHED: " ",
            TaskStatus.RUNNING: " ",
            TaskStatus.PENDING: " ",
            TaskStatus.FAILED: " ",
            TaskStatus.RETRYING: " "
        }
        return mapping.get(status, " ")

    def _get_status_text(self, status: TaskStatus) -> str:
        """获取状态文本"""
        mapping = {
            TaskStatus.COMPLETED: "✅ 已完成",
            TaskStatus.DISPATCHED: "🔄 已下发",
            TaskStatus.RUNNING: "🔄 执行中",
            TaskStatus.PENDING: "⏳ 待下发",
            TaskStatus.FAILED: "❌ 失败",
            TaskStatus.RETRYING: "🔄 重试中"
        }
        return mapping.get(status, "未知")

    # ==================== 批量操作 ====================

    async def handle_callback(self, callback: TaskCallbackRequest) -> bool:
        """处理任务回调"""
        if callback.status == TaskStatus.RUNNING:
            ok = await self.start_task(callback.task_id, callback.agent_id)
            if ok:
                return True
            task = self._tasks.get(callback.task_id)
            return bool(task and task.status == TaskStatus.RUNNING)
        if callback.status == TaskStatus.COMPLETED:
            return await self.complete_task(callback.task_id, callback.result)
        elif callback.status == TaskStatus.FAILED:
            return await self.fail_task(callback.task_id, callback.error or "未知错误")
        elif callback.status == TaskStatus.RETRYING:
            return await self.retry_task(callback.task_id)
        return False


# 全局单例
_board: Optional[TaskBoard] = None


def get_task_board() -> TaskBoard:
    """获取任务看板单例"""
    global _board
    if _board is None:
        _board = TaskBoard()
    return _board
