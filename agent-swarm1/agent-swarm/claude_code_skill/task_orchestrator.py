"""
TaskOrchestrator - 任务编排器
Claude Code 使用这个模块进行任务拆分和下发
"""

import asyncio
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from claude_code_skill.client import GatewayClient

from core.plan_artifacts import normalize_workspace_root, plan_artifact_root


@dataclass
class SubTask:
    """子任务"""
    task_id: str
    description: str
    task_type: str = "generic"
    depends_on: list[str] = field(default_factory=list)
    reviewer_agent_id: Optional[str] = None
    acceptor: Optional[str] = None
    input_schema: dict = field(default_factory=dict)
    output_schema: dict = field(default_factory=dict)
    max_retries: int = 3
    timeout: int = 600


@dataclass
class TaskPlan:
    """任务计划"""
    plan_id: str
    original_requirement: str
    subtasks: list[SubTask]
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    status: str = "pending"  # pending | dispatched | completed | failed
    workspace_root: Optional[str] = None


class TaskOrchestrator:
    """
    任务编排器

    Claude Code 使用这个模块：
    1. 分析需求并拆分任务
    2. 下发任务到 Gateway
    3. 监控任务状态
    4. 收集结果
    """

    # 任务拆分提示词
    TASK_DECOMPOSITION_PROMPT = """你是一个任务拆分专家。请将以下需求拆分为独立的子任务。

## 要求

1. **低耦合**：每个子任务尽量独立，不依赖其他任务的内部实现
2. **可测试**：每个子任务完成后应该有明确的产出物
3. **粒度适中**：子任务不要太大或太小
4. **明确的依赖**：如果必须有依赖关系，需要明确声明

## 输出格式

请以 JSON 格式输出，结构如下：
```json
{{
    "subtasks": [
        {{
            "task_id": "task_001",
            "description": "任务描述",
            "task_type": "implementation|test|document|refactor",
            "depends_on": [],  // 依赖的任务ID列表
                    "reviewer_agent_id": "负责复核的Agent ID，可为空",
                    "acceptor": "验收人或角色，默认需求提出方",
            "input_schema": {{}},
            "output_schema": {{}}
        }}
    ]
}}
```

## 需求

{requirement}

## 注意

- task_id 使用 task_001, task_002, ... 格式
- depends_on 使用任务ID表示依赖关系
- task_type 表示任务类型：implementation(实现), test(测试), document(文档), refactor(重构)
"""

    def __init__(self, gateway_client: GatewayClient):
        self.gateway = gateway_client
        self._plans: dict[str, TaskPlan] = {}
        self._task_counter = 0

    async def create_plan(
        self,
        requirement: str,
        llm_client = None,
        system_prompt: str = None
    ) -> TaskPlan:
        """
        创建任务计划

        Args:
            requirement: 原始需求
            llm_client: LLM 客户端（用于任务拆分）
            system_prompt: 系统提示词

        Returns:
            TaskPlan: 任务计划
        """
        plan_id = f"plan_{uuid.uuid4().hex[:8]}"

        # 使用 LLM 拆分任务（只有当 llm_client 是有效的客户端对象时才使用）
        if llm_client and hasattr(llm_client, 'chat'):
            subtasks = await self._decompose_with_llm(
                requirement, llm_client, system_prompt
            )
        else:
            # 简单的基于规则的拆分
            subtasks = self._decompose_simple(requirement)

        plan = TaskPlan(
            plan_id=plan_id,
            original_requirement=requirement,
            subtasks=subtasks
        )

        self._plans[plan_id] = plan
        return plan

    async def _decompose_with_llm(
        self,
        requirement: str,
        llm_client,
        system_prompt: str = None
    ) -> list[SubTask]:
        """使用 LLM 进行任务拆分"""
        prompt = self.TASK_DECOMPOSITION_PROMPT.format(requirement=requirement)

        if system_prompt:
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ]
        else:
            messages = [{"role": "user", "content": prompt}]

        result = await llm_client.chat(messages=messages)

        # 解析 JSON
        try:
            # 尝试从结果中提取 JSON
            content = result.get("content", "")

            # 查找 JSON 块
            json_match = re.search(r'```json\s*(.*?)\s*```', content, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
            else:
                json_str = content

            data = json.loads(json_str)
            subtasks_data = data.get("subtasks", [])

            return [
                SubTask(
                    task_id=st["task_id"],
                    description=st["description"],
                    task_type=st.get("task_type", "generic"),
                    depends_on=st.get("depends_on", []),
                    reviewer_agent_id=st.get("reviewer_agent_id"),
                    acceptor=st.get("acceptor"),
                    input_schema=st.get("input_schema", {}),
                    output_schema=st.get("output_schema", {})
                )
                for st in subtasks_data
            ]

        except (json.JSONDecodeError, KeyError) as e:
            # 拆分失败，使用简单拆分
            return self._decompose_simple(requirement)

    def _decompose_simple(self, requirement: str) -> list[SubTask]:
        """简单的基于规则的任务拆分"""
        # 生成唯一任务 ID
        self._task_counter += 1
        task_id = f"task_{self._task_counter:03d}"

        return [
            SubTask(
                task_id=task_id,
                description=requirement,
                task_type="implementation",
                acceptor="requester",
            )
        ]

    async def submit_plan(
        self,
        plan: TaskPlan,
        auto_dispatch: bool = True
    ) -> dict:
        """
        提交任务计划到 Gateway

        Args:
            plan: 任务计划
            auto_dispatch: 是否自动下发任务

        Returns:
            提交结果
        """
        # 若 MCP 已写入 plan 产物树，则把路径透传给 Cluster（input_schema）
        artifact_paths: dict = {}
        if getattr(plan, "workspace_root", None):
            ws = normalize_workspace_root(plan.workspace_root)
            par = plan_artifact_root(ws, plan.plan_id)
            artifact_paths = {
                "workspace_root": str(ws),
                "plan_artifact_root": str(par),
                "plan_md_path": str(par / "plan.md"),
            }

        # 转换为 Gateway 格式
        tasks = [
            {
                "task_id": st.task_id,
                "description": st.description,
                "task_type": st.task_type,
                "depends_on": st.depends_on,
                "reviewer_agent_id": st.reviewer_agent_id,
                "acceptor": st.acceptor,
                "input_schema": {
                    **st.input_schema,
                    "plan_id": plan.plan_id,
                    **artifact_paths,
                },
                "output_schema": st.output_schema,
                "max_retries": st.max_retries,
                "timeout": st.timeout
            }
            for st in plan.subtasks
        ]

        # 创建任务
        result = await self.gateway.create_tasks(tasks)

        # 更新状态
        plan.status = "dispatched" if auto_dispatch else "pending"

        if auto_dispatch:
            # 自动下发无依赖的任务
            await self._dispatch_ready_tasks(plan)

        return {
            "plan_id": plan.plan_id,
            "task_ids": result.get("task_ids", []),
            "status": plan.status
        }

    async def _dispatch_ready_tasks(self, plan: TaskPlan):
        """下发满足条件的任务（依赖已满足）"""
        completed_tasks = set()
        task_statuses: dict[str, str] = {}

        for st in plan.subtasks:
            try:
                task_info = await self.gateway.get_task(st.task_id)
                status = task_info.get("task", {}).get("status", "pending")
                task_statuses[st.task_id] = status
                if status == "completed":
                    completed_tasks.add(st.task_id)
            except Exception:
                task_statuses[st.task_id] = "pending"

        for st in plan.subtasks:
            if task_statuses.get(st.task_id) != "pending":
                continue

            if all(dep in completed_tasks for dep in st.depends_on):
                await self.gateway.dispatch_task(st.task_id)
                task_statuses[st.task_id] = "running"

    async def get_plan_status(self, plan_id: str) -> dict:
        """获取任务计划状态"""
        if plan_id not in self._plans:
            return {"error": f"Plan {plan_id} not found"}

        plan = self._plans[plan_id]

        # 获取每个子任务的状态
        task_statuses = []
        completed_count = 0

        for st in plan.subtasks:
            task_info = await self.gateway.get_task(st.task_id)

            status = task_info.get("task", {}).get("status", "unknown")
            result = {}
            if status == "completed":
                completed_count += 1
                try:
                    result = await self.gateway.get_task_result(st.task_id)
                except Exception:
                    result = {}

            task_statuses.append({
                "task_id": st.task_id,
                "description": st.description,
                "status": status,
                "result": result.get("result")
            })

        return {
            "plan_id": plan_id,
            "original_requirement": plan.original_requirement,
            "total_tasks": len(plan.subtasks),
            "completed_tasks": completed_count,
            "progress": f"{completed_count}/{len(plan.subtasks)}",
            "tasks": task_statuses,
            "report": await self.gateway.get_markdown_report()
        }

    async def wait_for_completion(
        self,
        plan_id: str,
        poll_interval: float = 5.0,
        timeout: float = 3600.0
    ) -> dict:
        """
        等待任务计划完成

        Args:
            plan_id: 计划 ID
            poll_interval: 轮询间隔（秒）
            timeout: 超时时间（秒）

        Returns:
            最终状态
        """
        start_time = asyncio.get_running_loop().time()
        if plan_id not in self._plans:
            return {"error": f"Plan {plan_id} not found"}
        plan = self._plans[plan_id]

        while asyncio.get_running_loop().time() - start_time < timeout:
            status = await self.get_plan_status(plan_id)

            # 检查是否全部完成
            if status.get("completed_tasks", 0) >= status.get("total_tasks", 0):
                return status

            # 检查是否有失败的任务
            for task in status.get("tasks", []):
                if task.get("status") == "failed":
                    return {
                        **status,
                        "has_failures": True,
                        "message": "部分任务失败"
                    }

            await self._dispatch_ready_tasks(plan)
            await asyncio.sleep(poll_interval)

        return {
            **status,
            "timeout": True,
            "message": "等待超时"
        }

    async def retry_failed_tasks(self, plan_id: str) -> dict:
        """重试失败的任务"""
        if plan_id not in self._plans:
            return {"error": f"Plan {plan_id} not found"}

        plan = self._plans[plan_id]

        # 获取任务状态
        failed_tasks = []
        for st in plan.subtasks:
            task_info = await self.gateway.get_task(st.task_id)
            status = task_info.get("task", {}).get("status")
            if status == "failed":
                failed_tasks.append(st)

        # 重新下发失败的任务
        for st in failed_tasks:
            await self.gateway.dispatch_task(st.task_id)

        return {
            "retried_tasks": [st.task_id for st in failed_tasks]
        }


# ==================== 便捷函数 ====================

async def create_and_submit_plan(
    requirement: str,
    gateway_url: str = "http://localhost:8000",
    llm_client = None,
    system_prompt: str = None,
    auto_dispatch: bool = True
) -> tuple[TaskPlan, dict]:
    """
    创建并提交任务计划的便捷函数

    Returns:
        (TaskPlan, submit_result)
    """
    client = GatewayClient(base_url=gateway_url)
    orchestrator = TaskOrchestrator(client)

    # 创建计划
    plan = await orchestrator.create_plan(
        requirement, llm_client, system_prompt
    )

    # 提交计划
    result = await orchestrator.submit_plan(plan, auto_dispatch)

    return plan, result
