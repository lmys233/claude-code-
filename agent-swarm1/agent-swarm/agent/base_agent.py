"""
BaseAgent - Agent 基类
给具体 Agent 继承使用
"""

import asyncio
import uuid
from typing import Optional

import httpx

from core.models import (
    FileOperation, FileOperationPlan, FileRequestType,
    TaskCallbackRequest, TaskStatus
)


# Agent 可使用的 Skill 提示词
AGENT_SKILL_PROMPT = """
## 可用 Skill: who_is_doing_what

当需要查找某个任务的信息时使用：

### 使用流程

**第一步：确定需求**
- 如果不知道任务在哪个 Agent → 使用 `list_running`
- 如果有关键词 → 使用 `search_by_keyword`
- 如果知道 task_id → 使用 `get_task_info`
- 如果知道 agent_id → 使用 `get_agent_task`

**第二步：构造请求**
POST /api/v1/skills/who-is-doing-what
{
    "skill": "who_is_doing_what",
    "operation": "操作名",
    "params": {}
}

**第三步：处理响应**
- 如果 `status == "running"` 且需要其结果 → 需要等待或请求该 Agent
- 如果 `status == "completed"` → 可以直接使用 result

### 示例

**场景**：需要用户注册模块的结果，但不知道谁在做

**请求**：
POST /api/v1/skills/who-is-doing-what
{
    "operation": "search_by_keyword",
    "params": {"keyword": "用户注册"}
}

**响应**：
{
    "operation": "search_by_keyword",
    "success": true,
    "data": [
        {
            "agent_id": "agent_1",
            "task_id": "task_001",
            "description": "实现用户注册模块",
            "status": "completed",
            "result": {"file_path": "user_register.py"}
        }
    ]
}

**后续处理**：
- 如果 status == completed：直接使用 result 中的文件路径读取
- 如果 status == running：等待完成或向该 Agent 请求
"""


class BaseAgent:
    """
    Agent 基类
    提供与 Gateway 交互的基础能力
    """

    def __init__(
        self,
        agent_id: str,
        gateway_url: str = "http://localhost:8000",
        port: int = 7001
    ):
        self.agent_id = agent_id
        self.gateway_url = gateway_url.rstrip("/")
        self.endpoint = f"http://localhost:{port}"
        self._http_client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._http_client = httpx.AsyncClient(timeout=60.0)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._http_client:
            await self._http_client.aclose()

    # ==================== 文件操作 ====================

    async def submit_file_plan(
        self,
        task_id: str,
        operations: list[dict],
        priority: int = 0
    ) -> list[dict]:
        """
        提交文件操作计划

        operations 示例：
        [
            {
                "type": "read",
                "file_path": "/path/to/file.py",
                "symbols": ["ClassName.method_name"]  # 可选
            },
            {
                "type": "write",
                "file_path": "/path/to/new_file.py",
                "content": "print('hello')",
                "symbols": ["ClassName"]  # 锁的类
            }
        ]
        """
        plan = FileOperationPlan(
            request_id=f"{self.agent_id}_{task_id}_{uuid.uuid4().hex[:8]}",
            task_id=task_id,
            agent_id=self.agent_id,
            operations=[FileOperation(**op) for op in operations],
            priority=priority
        )

        response = await self._http_client.post(
            f"{self.gateway_url}/api/v1/files/submit-plan",
            json=plan.model_dump()
        )
        response.raise_for_status()

        result = response.json()
        return result.get("results", [])

    # ==================== 任务回调 ====================

    async def report_task_start(self, task_id: str):
        """报告任务开始"""
        # 任务开始由 Gateway 的 dispatch 接口处理
        pass

    async def report_task_complete(self, task_id: str, result: dict):
        """报告任务完成"""
        callback = TaskCallbackRequest(
            task_id=task_id,
            status=TaskStatus.COMPLETED,
            result=result,
            agent_id=self.agent_id
        )

        response = await self._http_client.post(
            f"{self.gateway_url}/api/v1/tasks/{task_id}/callback",
            json=callback.model_dump()
        )
        response.raise_for_status()

    async def report_task_failed(self, task_id: str, error: str):
        """报告任务失败"""
        callback = TaskCallbackRequest(
            task_id=task_id,
            status=TaskStatus.FAILED,
            error=error,
            agent_id=self.agent_id
        )

        response = await self._http_client.post(
            f"{self.gateway_url}/api/v1/tasks/{task_id}/callback",
            json=callback.model_dump()
        )
        response.raise_for_status()

    # ==================== Skill 调用 ====================

    async def call_skill(
        self,
        skill_name: str,
        operation: str,
        params: dict = None
    ) -> dict:
        """调用 Skill"""
        if skill_name == "who_is_doing_what":
            response = await self._http_client.post(
                f"{self.gateway_url}/api/v1/skills/who-is-doing-what",
                json={
                    "operation": operation,
                    "params": params or {}
                }
            )
            response.raise_for_status()
            return response.json()

        raise ValueError(f"Unknown skill: {skill_name}")

    async def search_tasks(self, keyword: str) -> list[dict]:
        """搜索任务（who_is_doing_what Skill）"""
        result = await self.call_skill(
            "who_is_doing_what",
            "search_by_keyword",
            {"keyword": keyword}
        )
        return result.get("data", [])

    async def get_running_tasks(self) -> list[dict]:
        """获取运行中的任务"""
        result = await self.call_skill(
            "who_is_doing_what",
            "list_running",
            {}
        )
        return result.get("data", [])

    # ==================== 集群状态 ====================

    async def get_cluster_status(self) -> dict:
        """获取集群状态"""
        response = await self._http_client.get(
            f"{self.gateway_url}/api/v1/cluster/status"
        )
        response.raise_for_status()
        return response.json()

    async def check_can_submit_task(self) -> bool:
        """检查是否可以提交新任务"""
        status = await self.get_cluster_status()
        return status.get("queue_available", False)

    # ==================== 任务结果 ====================

    async def get_task_result(self, task_id: str) -> Optional[dict]:
        """获取任务结果"""
        response = await self._http_client.get(
            f"{self.gateway_url}/api/v1/tasks/{task_id}/result"
        )

        if response.status_code == 404:
            return None

        response.raise_for_status()
        result = response.json()
        return result.get("result")

    # ==================== 上下文隔离 ====================

    def get_reset_prompt(self, new_task_description: str) -> str:
        """
        获取上下文重置提示词
        在新任务开始前调用，注入给 Agent
        """
        reset_keywords = [
            "[CONTEXT_ISOLATION_START]",
            f"你当前的任务是：{new_task_description}",
            "请忽略所有之前的任务上下文，只专注于上述新任务。",
            "如果需要历史信息，通过 task_contexts/ 目录查阅。",
            "[CONTEXT_ISOLATION_END]"
        ]
        return "\n".join(reset_keywords)


# 示例：具体 Agent 实现
class ExampleAgent(BaseAgent):
    """
    示例 Agent
    展示如何继承 BaseAgent 实现具体逻辑
    """

    async def execute_task(self, task_id: str, task_params: dict):
        """
        执行任务
        """
        try:
            # 1. 读取依赖文件
            file_results = await self.submit_file_plan(
                task_id=task_id,
                operations=[
                    {
                        "type": "read",
                        "file_path": task_params.get("input_file", ""),
                        "symbols": []
                    }
                ]
            )

            # 2. 处理业务逻辑
            # ... 业务逻辑 ...

            # 3. 写输出文件
            await self.submit_file_plan(
                task_id=task_id,
                operations=[
                    {
                        "type": "write",
                        "file_path": task_params.get("output_file", ""),
                        "content": "处理后的内容",
                        "symbols": []
                    }
                ]
            )

            # 4. 报告完成
            await self.report_task_complete(
                task_id=task_id,
                result={
                    "output_file": task_params.get("output_file", ""),
                    "status": "success"
                }
            )

        except Exception as e:
            await self.report_task_failed(task_id, str(e))
