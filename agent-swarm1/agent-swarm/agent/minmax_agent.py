"""
MinMaxAgent - MinMax API 套壳 Agent
具备上下文持久化、Skill 调用、文件系统操作能力的 LLM Agent
"""

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from core.models import (
    FileOperation, FileOperationPlan,
    TaskCallbackRequest, TaskStatus
)
from core.agent_task_tracker import get_agent_tracker
from core.context_compressor import get_context_compressor
from core.minimax_client import MinMaxClient, create_minimax_client, extract_text_content
from gateway.auth import gateway_auth_headers


# 系统提示词模板
SYSTEM_PROMPT_TEMPLATE = """你是一个专业的编程 Agent，代号 {agent_id}。

## 核心能力

1. **代码生成**：根据需求生成高质量代码
2. **代码修改**：修改现有代码（通过 Skill）
3. **文件操作**：通过 Skill 操作文件
4. **任务协作**：通过 Skill 查询其他 Agent 状态

## 可用 Skill

### 1. file_operation - 文件操作
```json
{{
    "skill": "file_operation",
    "operation": "submit_plan",
    "params": {{
        "task_id": "当前任务ID",
        "operations": [
            {{
                "type": "read|write|modify",
                "file_path": "文件路径",
                "content": "文件内容(写操作时)",
                "symbols": ["ClassName.method"]
            }}
        ]
    }}
}}
```

### 2. who_is_doing_what - 任务查询
```json
{{
    "skill": "who_is_doing_what",
    "operation": "search_by_keyword",
    "params": {{"keyword": "关键词"}}
}}
```

### 3. test_module - 测试执行
```json
{{
    "skill": "test_module",
    "operation": "run_tests",
    "params": {{
        "test_file": "测试文件路径",
        "target_module": "被测模块路径"
    }}
}}
```

## 工作流程

1. 接收任务描述
2. 分析需要的文件和操作
3. 通过 Skill 执行文件操作
4. 生成代码
5. 调用测试模块验证
6. 报告任务完成

## 上下文隔离

任务完成后，请遗忘当前任务的细节，通过 reset_prompt 重置状态。

## 约束

- 不要直接操作文件，必须通过 Skill
- 不要假设其他任务的结果，必须显式查询
- 遇到错误要重试，但最多 3 次

## 输出格式

请在回复中包含 Skill 调用（如果需要），格式如下：
```json
{{
    "skill": "file_operation",
    "operation": "submit_plan",
    "params": {{...}}
}}
```
"""


@dataclass
class ConversationContext:
    """对话上下文"""
    conversation_id: str
    agent_id: str
    messages: list[dict] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_active: str = field(default_factory=lambda: datetime.now().isoformat())
    metadata: dict = field(default_factory=dict)


class MinMaxAgent:
    """
    MinMax API 套壳 Agent

    具备：
    - 上下文持久化
    - 系统提示词
    - Skill 调用能力
    - 文件操作能力
    - 任务回调能力
    """

    def __init__(
        self,
        agent_id: str,
        minimax_client: MinMaxClient = None,
        gateway_url: str = "http://localhost:8000",
        system_prompt: str = None,
        max_tokens: int = 8192,
        temperature: float = 1.0
    ):
        self.agent_id = agent_id
        self.gateway_url = gateway_url.rstrip("/")
        self.max_tokens = max_tokens
        self.temperature = temperature

        # MinMax 客户端
        self.minimax_client = minimax_client or create_minimax_client()

        # 系统提示词
        self.system_prompt = system_prompt or SYSTEM_PROMPT_TEMPLATE.format(agent_id=agent_id)

        # 对话上下文
        self._contexts: dict[str, ConversationContext] = {}
        self._current_context_id: Optional[str] = None

        # HTTP 客户端（用于 Skill 调用）
        self._http_client = None

    async def __aenter__(self):
        import httpx
        self._http_client = httpx.AsyncClient(timeout=120.0)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._http_client:
            await self._http_client.aclose()

    async def health_check(self) -> bool:
        """Verify the backing MiniMax/Anthropic-compatible API is usable."""
        await self.minimax_client.chat(
            messages=[{"role": "user", "content": "你好"}],
            max_tokens=16,
            temperature=1.0,
        )
        return True

    async def stop(self) -> None:
        """Release any long-lived HTTP client created by the agent."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    # ==================== 上下文管理 ====================

    async def create_context(self, conversation_id: str = None, metadata: dict = None) -> str:
        """创建新对话上下文"""
        conv_id = conversation_id or str(uuid.uuid4())

        context = ConversationContext(
            conversation_id=conv_id,
            agent_id=self.agent_id,
            metadata=metadata or {}
        )

        self._contexts[conv_id] = context
        self._current_context_id = conv_id

        return conv_id

    async def switch_context(self, conversation_id: str):
        """切换对话上下文"""
        if conversation_id in self._contexts:
            self._current_context_id = conversation_id
        else:
            raise ValueError(f"Context {conversation_id} not found")

    async def get_current_context(self) -> Optional[ConversationContext]:
        """获取当前上下文"""
        if self._current_context_id:
            return self._contexts.get(self._current_context_id)
        return None

    async def add_message(self, role: str, content: str):
        """添加消息到上下文"""
        context = await self.get_current_context()
        if context:
            context.messages.append({
                "role": role,
                "content": content,
                "timestamp": datetime.now().isoformat()
            })
            context.last_active = datetime.now().isoformat()

    async def get_messages(self, conversation_id: str = None) -> list[dict]:
        """获取对话消息"""
        conv_id = conversation_id or self._current_context_id
        if conv_id and conv_id in self._contexts:
            return self._contexts[conv_id].messages
        return []

    # ==================== Skill 调用 ====================

    async def call_skill(
        self,
        skill_name: str,
        operation: str,
        params: dict = None
    ) -> dict:
        """调用 Skill"""
        if skill_name == "file_operation":
            return await self._skill_file_operation(operation, params or {})
        elif skill_name == "who_is_doing_what":
            return await self._skill_who_is_doing_what(operation, params or {})
        elif skill_name == "test_module":
            return await self._skill_test_module(operation, params or {})
        else:
            raise ValueError(f"Unknown skill: {skill_name}")

    async def _skill_file_operation(self, operation: str, params: dict) -> dict:
        """文件操作 Skill"""
        if operation == "submit_plan":
            plan = FileOperationPlan(
                request_id=f"{self.agent_id}_{params.get('task_id', 'unknown')}_{uuid.uuid4().hex[:8]}",
                task_id=params.get("task_id", ""),
                agent_id=self.agent_id,
                operations=[
                    FileOperation(**op)
                    for op in params.get("operations", [])
                ]
            )

            response = await self._http_client.post(
                f"{self.gateway_url}/api/v1/files/submit-plan",
                headers=gateway_auth_headers(),
                json=plan.model_dump()
            )
            response.raise_for_status()
            return response.json()

        raise ValueError(f"Unknown file_operation operation: {operation}")

    async def _skill_who_is_doing_what(self, operation: str, params: dict) -> dict:
        """任务查询 Skill"""
        response = await self._http_client.post(
            f"{self.gateway_url}/api/v1/skills/who-is-doing-what",
            json={
                "operation": operation,
                "params": params
            }
        )
        response.raise_for_status()
        return response.json()

    async def _skill_test_module(self, operation: str, params: dict) -> dict:
        """测试模块 Skill"""
        if operation == "run_tests":
            response = await self._http_client.post(
                f"{self.gateway_url}/api/v1/skills/test-module/run",
                json={
                    "test_file": params.get("test_file"),
                    "target_module": params.get("target_module"),
                    "test_framework": params.get("test_framework", "pytest"),
                    "timeout": params.get("timeout", 300),
                    "agent_id": self.agent_id
                }
            )
            response.raise_for_status()
            return response.json()

        raise ValueError(f"Unknown test_module operation: {operation}")

    # ==================== LLM 调用 ====================

    async def chat(
        self,
        message: str,
        conversation_id: str = None,
        system_prompt: str = None
    ) -> dict:
        """
        发送消息给 LLM
        返回 LLM 的响应
        """
        # 切换或创建上下文
        if conversation_id:
            await self.switch_context(conversation_id)
        elif not self._current_context_id:
            await self.create_context()

        # 添加用户消息
        await self.add_message("user", message)

        # 只传 Anthropic Messages API 允许的字段，system prompt 必须走顶层参数。
        history = await self.get_messages()
        all_messages = [
            {"role": msg["role"], "content": msg["content"]}
            for msg in history
            if msg.get("role") in {"user", "assistant"} and "content" in msg
        ]

        # 调用 MinMax API
        try:
            result = await self.minimax_client.chat(
                messages=all_messages,
                system_prompt=system_prompt or self.system_prompt,
                max_tokens=self.max_tokens,
                temperature=self.temperature
            )

            # 提取助手回复
            assistant_message = extract_text_content(result)

            # 添加到上下文
            await self.add_message("assistant", assistant_message)

            return {
                "content": assistant_message,
                "usage": result.get("usage", {}),
                "conversation_id": self._current_context_id,
                "stop_reason": result.get("stop_reason", "")
            }

        except Exception as e:
            await self.add_message("assistant", f"Error: {str(e)}")
            raise

    # ==================== 任务执行 ====================

    async def execute_task(
        self,
        task_id: str,
        task_description: str,
        task_params: dict = None
    ) -> dict:
        """
        执行任务
        1. 创建上下文
        2. 发送任务描述给 LLM
        3. 解析 LLM 的 Skill 调用
        4. 执行 Skill
        5. 循环直到任务完成
        6. 报告结果
        """
        context_id = await self.create_context(metadata={
            "task_id": task_id,
            "params": task_params or {}
        })

        tracker = get_agent_tracker()
        await tracker.assign_task(self.agent_id, task_id, task_description)

        # 打印任务信息
        print(f"\n{'='*60}")
        print(f"[Agent {self.agent_id}] 收到新任务")
        print(f"{'='*60}")
        print(f"任务ID: {task_id}")
        print(f"任务描述: {task_description}")
        if task_params:
            print(f"任务参数: {task_params}")
        print(f"{'='*60}\n")

        max_iterations = 15
        iteration = 0

        try:
            # 发送任务描述
            current_message = f"请执行以下任务：\n{task_description}"
            llm_response = ""

            while iteration < max_iterations:
                iteration += 1

                # 调用 LLM
                response = await self.chat(current_message)
                llm_response = response["content"]

                # 解析 Skill 调用
                skill_calls = self._parse_skill_calls(llm_response)

                if not skill_calls:
                    # 没有更多 Skill 调用，任务可能完成
                    if iteration > 1:  # 至少执行过一次
                        break
                    # 第一次调用没有 Skill，可能是需要直接回复
                    continue

                # 执行 Skill 调用
                skill_results = []
                for call in skill_calls:
                    try:
                        result = await self.call_skill(
                            call["skill"],
                            call["operation"],
                            call.get("params", {})
                        )
                        skill_results.append({
                            "skill": call["skill"],
                            "result": result
                        })
                    except Exception as e:
                        skill_results.append({
                            "skill": call["skill"],
                            "error": str(e)
                        })

                # 将 Skill 结果反馈给 LLM
                current_message = self._format_skill_results(skill_results)

            # 任务完成
            await tracker.complete_task(self.agent_id, {
                "result": llm_response,
                "iterations": iteration
            })

            return {
                "task_id": task_id,
                "agent_id": self.agent_id,
                "status": TaskStatus.COMPLETED.value,
                "result": {
                    "response": llm_response,
                    "iterations": iteration,
                    "conversation_id": context_id,
                },
                "error": None,
            }

        except Exception as e:
            await tracker.fail_task(self.agent_id, str(e))
            return {
                "task_id": task_id,
                "agent_id": self.agent_id,
                "status": TaskStatus.FAILED.value,
                "result": None,
                "error": str(e),
            }

    def _parse_skill_calls(self, text: str) -> list[dict]:
        """从 LLM 输出中解析 Skill 调用"""
        import re
        skill_calls = []

        # 查找被 ```json ... ``` 包裹的内容
        json_blocks = re.findall(r'```json\s*(.*?)\s*```', text, re.DOTALL)

        for block in json_blocks:
            try:
                data = json.loads(block)
                if "skill" in data:
                    skill_calls.append(data)
            except json.JSONDecodeError:
                continue

        return skill_calls

    def _format_skill_results(self, results: list[dict]) -> str:
        """格式化 Skill 结果为 LLM 消息"""
        lines = ["以下是 Skill 执行结果："]

        for r in results:
            lines.append(f"\n## {r['skill']}")
            if "error" in r:
                lines.append(f"错误: {r['error']}")
            else:
                lines.append(f"结果: {json.dumps(r['result'], ensure_ascii=False, indent=2)}")

        lines.append("\n请根据上述结果继续执行任务。如果任务完成，请回复'任务完成'。")
        return "\n".join(lines)

    # ==================== 上下文隔离 ====================

    def get_reset_prompt(self, new_task_description: str = None) -> str:
        """获取上下文重置提示词"""
        if new_task_description:
            return f"""[CONTEXT_ISOLATION_START]
你当前的任务是：{new_task_description}
请遗忘之前的所有任务上下文，只专注于上述新任务。
如果需要历史信息，通过 Gateway 查询。
[CONTEXT_ISOLATION_END]"""
        return """[CONTEXT_ISOLATION_START]
请遗忘之前的所有任务上下文，只专注于当前任务。
[CONTEXT_ISOLATION_END]"""

    async def reset_context(self):
        """重置当前上下文"""
        if self._current_context_id and self._current_context_id in self._contexts:
            # 压缩并保存上下文
            compressor = get_context_compressor()
            context = self._contexts[self._current_context_id]

            compressed = compressor.compress(
                task_id=context.metadata.get("task_id", ""),
                task_type="conversation",
                status=TaskStatus.COMPLETED,
                created_at=context.created_at,
                completed_at=datetime.now().isoformat(),
                input_data={},
                output_data={"message_count": len(context.messages)},
                error=None,
                subtask_graph={},
                dependents=[]
            )
            compressor.persist_to_markdown(compressed)

            # 清空消息但保留上下文ID
            self._contexts[self._current_context_id].messages = []


# ==================== 便捷函数 ====================

async def create_agent(
    agent_id: str,
    gateway_url: str = "http://localhost:8000",
    minimax_api_key: str = None
) -> MinMaxAgent:
    """创建 Agent 的便捷函数"""
    client = create_minimax_client(api_key=minimax_api_key) if minimax_api_key else None

    agent = MinMaxAgent(
        agent_id=agent_id,
        gateway_url=gateway_url,
        minimax_client=client
    )
    return agent
