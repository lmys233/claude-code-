"""
任务调度器 — 读写 plan.md 完成 task 分配。
"""

from typing import Optional

from shared.config import TASK_PENDING
from shared.plan_reader import parse_plan, update_task_status


class Dispatcher:
    """负责从 plan.md 读取待执行任务并分配给空闲 agent。"""

    def dispatch(self, plan_md_path: str, agent_id: str, task_id: str) -> None:
        """将指定任务分配给指定 agent，写入 plan.md。

        Args:
            plan_md_path: plan.md 绝对路径。
            agent_id: 目标 agent。
            task_id: 要分配的任务 ID。
        """
        update_task_status(
            plan_md_path,
            task_id,
            TASK_PENDING,
            assigned_to=agent_id,
        )

    def get_pending_tasks(self, plan_md_path: str) -> list[dict]:
        """获取所有「待执行」状态的任务。

        Args:
            plan_md_path: plan.md 绝对路径。

        Returns:
            待执行任务列表。
        """
        plan = parse_plan(plan_md_path)
        return [
            t for t in plan["tasks"]
            if t.get("status") == TASK_PENDING and not t.get("assigned_to")
        ]

    def assign_to_idle_agents(
        self,
        plan_md_path: str,
        idle_agent_ids: list[str],
    ) -> list[dict]:
        """将 plan.md 中的待执行任务分配给空闲 agent。

        Args:
            plan_md_path: plan.md 绝对路径。
            idle_agent_ids: 空闲 agent ID 列表。

        Returns:
            分配结果列表 [{agent_id, task_id, status}]。
        """
        pending = self.get_pending_tasks(plan_md_path)
        results = []

        for i, task in enumerate(pending):
            if i >= len(idle_agent_ids):
                break
            agent_id = idle_agent_ids[i]
            task_id = task.get("task_id", "")
            if not task_id:
                continue
            self.dispatch(plan_md_path, agent_id, task_id)
            results.append({
                "agent_id": agent_id,
                "task_id": task_id,
                "status": "assigned",
            })

        return results

    def find_agent_tasks(
        self,
        plan_md_path: str,
        agent_id: str,
    ) -> list[dict]:
        """获取分配给指定 agent 的所有任务。

        Args:
            plan_md_path: plan.md 绝对路径。
            agent_id: agent 标识。

        Returns:
            分配给该 agent 的任务列表。
        """
        plan = parse_plan(plan_md_path)
        return [
            t for t in plan["tasks"]
            if t.get("assigned_to") == agent_id
        ]

    def find_idle_task(
        self,
        plan_md_path: str,
        agent_id: str,
    ) -> Optional[dict]:
        """找到分配给该 agent 的第一个「待执行」任务。

        Args:
            plan_md_path: plan.md 绝对路径。
            agent_id: agent 标识。

        Returns:
            任务字典或 None。
        """
        agent_tasks = self.find_agent_tasks(plan_md_path, agent_id)
        for t in agent_tasks:
            if t.get("status") == TASK_PENDING:
                return t
        return None
