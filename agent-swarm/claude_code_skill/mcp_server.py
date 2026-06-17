"""
Claude Code Skill - MCP server.

Communicates over stdin/stdout using JSON-RPC and MCP tool methods.
"""

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("mcp_server")

if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from claude_code_skill.client import get_gateway_client, sanitize_data, sanitize_text
from claude_code_skill.task_orchestrator import SubTask, TaskOrchestrator, TaskPlan

JSONRPC_VERSION = "2.0"
MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "agent-swarm"
SERVER_VERSION = "1.0.0"

TOOLS = [
    {
        "name": "create_plan",
        "description": "将复杂业务需求拆解为可并发、带依赖的子任务计划",
        "inputSchema": {
            "type": "object",
            "properties": {
                "requirement": {
                    "type": "string",
                    "description": "完整业务需求描述，包含功能、技术栈、接口、验收标准",
                },
                "subtasks": {
                    "type": "array",
                    "description": "可选：显式指定子任务，包含reviewer_agent_id和acceptor等元数据",
                    "items": {
                        "type": "object",
                        "properties": {
                            "task_id": {"type": "string"},
                            "description": {"type": "string"},
                            "task_type": {"type": "string"},
                            "depends_on": {"type": "array", "items": {"type": "string"}},
                            "reviewer_agent_id": {"type": "string"},
                            "acceptor": {"type": "string"},
                        },
                        "required": ["task_id", "description"],
                    },
                },
                "llm_client": {
                    "type": "object",
                    "description": "可选：自定义LLM客户端配置，用于智能任务拆分",
                },
                "workspace_root": {
                    "type": "string",
                    "description": "当前 Claude Code 会话打开的项目根目录（绝对路径）。传入后由 Gateway 负责生成 plan.md。",
                },
            },
            "required": ["requirement"],
        },
    },
    {
        "name": "submit_plan",
        "description": "下发已创建的任务计划到Agent集群，支持自动调度执行",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "create_plan返回的唯一计划ID",
                },
                "auto_dispatch": {
                    "type": "boolean",
                    "description": "是否自动下发任务给空闲Agent",
                    "default": True,
                },
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "get_status",
        "description": "查询指定任务计划实时执行进度、完成数、失败数、整体状态",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "任务计划唯一ID",
                }
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "wait_completion",
        "description": "阻塞等待任务计划全部执行完成，支持自定义轮询间隔与超时",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "任务计划唯一ID",
                },
                "poll_interval": {
                    "type": "number",
                    "description": "状态轮询间隔(秒)",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 60,
                },
                "timeout": {
                    "type": "number",
                    "description": "最大等待超时(秒)",
                    "default": 3600,
                    "minimum": 30,
                    "maximum": 86400,
                },
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "get_cluster_status",
        "description": "查询MinMax蜂群集群整体状态、Agent数量、空闲/忙碌、队列负载",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_idle_agents",
        "description": "列出当前集群内所有空闲Agent节点，查看可用执行资源",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_markdown_report",
        "description": "获取指定计划的格式化Markdown详细任务进度报告，含每个子任务执行详情",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "任务计划唯一ID",
                },
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "get_agent_progress",
        "description": "查询指定计划下子Agent的实时心跳、当前任务和进度（通过Gateway API获取）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "任务计划唯一ID",
                },
                "agent_id": {
                    "type": "string",
                    "description": "可选：只查看指定Agent",
                },
                "limit": {
                    "type": "integer",
                    "description": "最多返回多少条Agent记录",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "retry_failed",
        "description": "重试指定计划中所有执行失败的子任务，自动重新入队调度",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "任务计划唯一ID",
                }
            },
            "required": ["plan_id"],
        },
    },
]


def _jsonrpc_result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}


def _jsonrpc_error(
    request_id: Any,
    code: int,
    message: str,
    data: Any | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data

    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "error": error}


def _tool_result(payload: dict[str, Any], text: str | None = None) -> dict[str, Any]:
    """Return a Claude Code compatible MCP tool result."""
    clean_payload = sanitize_data(payload)
    return {
        "content": [
            {
                "type": "text",
                "text": sanitize_text(text) if text is not None else json.dumps(clean_payload, ensure_ascii=False),
            }
        ],
        "structuredContent": clean_payload,
    }


class SkillServer:
    """Expose agent-swarm tools over MCP."""

    def __init__(self, gateway_url: str = "http://localhost:8000"):
        self.gateway_url = gateway_url
        self.gateway = get_gateway_client(gateway_url)
        self.orchestrator = TaskOrchestrator(self.gateway)
        self._plans: dict[str, Any] = {}

    async def handle_tool_call(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "create_plan":
            return await self._create_plan(args)
        if tool_name == "submit_plan":
            return await self._submit_plan(args)
        if tool_name == "get_status":
            return await self._get_status(args)
        if tool_name == "wait_completion":
            return await self._wait_completion(args)
        if tool_name == "get_cluster_status":
            return await self._get_cluster_status(args)
        if tool_name == "list_idle_agents":
            return await self._list_idle_agents(args)
        if tool_name == "get_markdown_report":
            return await self._get_markdown_report(args)
        if tool_name == "get_agent_progress":
            return await self._get_agent_progress(args)
        if tool_name == "retry_failed":
            return await self._retry_failed(args)
        raise ValueError(f"Unknown tool: {tool_name}")

    async def handle_message(self, request: dict[str, Any]) -> dict[str, Any] | None:
        method = request.get("method")
        params = request.get("params", {})
        request_id = request.get("id")

        if method == "notifications/initialized":
            return None

        try:
            if method == "initialize":
                return _jsonrpc_result(
                    request_id,
                    {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": {
                            "name": SERVER_NAME,
                            "version": SERVER_VERSION,
                        },
                    },
                )

            if method == "tools/list":
                return _jsonrpc_result(request_id, {"tools": TOOLS})

            if method == "tools/call":
                tool_name = params.get("name")
                args = params.get("arguments")
                if args is None:
                    args = params.get("parameters", {})
                if tool_name is None:
                    raise ValueError("Missing tool name")

                result = await self.handle_tool_call(tool_name, args)
                return _jsonrpc_result(request_id, result)

            if method and method.startswith("notifications/"):
                return None

            return _jsonrpc_error(request_id, -32601, f"Method not found: {method}")
        except ValueError as exc:
            return _jsonrpc_error(request_id, -32602, str(exc))
        except Exception as exc:
            return _jsonrpc_error(request_id, -32000, str(exc))

    async def _create_plan(self, params: dict[str, Any]) -> dict[str, Any]:
        requirement = params.get("requirement", "")
        llm_client = params.get("llm_client")
        explicit_subtasks = params.get("subtasks") or []
        workspace_root = (params.get("workspace_root") or "").strip()

        if explicit_subtasks:
            plan = TaskPlan(
                plan_id=f"plan_{__import__('uuid').uuid4().hex[:8]}",
                original_requirement=requirement,
                subtasks=[
                    SubTask(
                        task_id=task["task_id"],
                        description=task["description"],
                        task_type=task.get("task_type", "generic"),
                        depends_on=task.get("depends_on", []),
                        reviewer_agent_id=task.get("reviewer_agent_id"),
                        acceptor=task.get("acceptor", "requester"),
                        input_schema=task.get("input_schema", {}),
                        output_schema=task.get("output_schema", {}),
                        max_retries=task.get("max_retries", 3),
                        timeout=task.get("timeout", 600),
                    )
                    for task in explicit_subtasks
                ],
            )
            self.orchestrator._plans[plan.plan_id] = plan
        else:
            plan = await self.orchestrator.create_plan(requirement, llm_client)
        self._plans[plan.plan_id] = plan

        # 将计划注册到 Gateway（由 Gateway 负责创建 plan.md 等产物）
        subtasks_payload = [
            {
                "task_id": st.task_id,
                "description": st.description,
                "task_type": st.task_type,
                "depends_on": st.depends_on,
                "reviewer_agent_id": st.reviewer_agent_id,
                "acceptor": st.acceptor,
                "input_schema": st.input_schema,
                "output_schema": st.output_schema,
                "max_retries": st.max_retries,
                "timeout": st.timeout,
            }
            for st in plan.subtasks
        ]

        gateway_result = await self.gateway.create_tasks(
            requirement=requirement,
            subtasks=subtasks_payload,
            workspace_root=workspace_root,
            plan_id=plan.plan_id,
        )

        payload = {
            "plan_id": plan.plan_id,
            "subtasks": [
                {
                    "task_id": subtask.task_id,
                    "description": subtask.description,
                    "depends_on": subtask.depends_on,
                    "reviewer_agent_id": subtask.reviewer_agent_id,
                    "acceptor": subtask.acceptor,
                }
                for subtask in plan.subtasks
            ],
        }
        return _tool_result(payload)

    async def _submit_plan(self, params: dict[str, Any]) -> dict[str, Any]:
        plan_id = params.get("plan_id")
        auto_dispatch = params.get("auto_dispatch", True)
        if plan_id not in self._plans:
            raise ValueError(f"Plan {plan_id} not found")

        result = await self.orchestrator.submit_plan(self._plans[plan_id], auto_dispatch)
        return _tool_result(result)

    async def _get_status(self, params: dict[str, Any]) -> dict[str, Any]:
        plan_id = params.get("plan_id")
        result = await self.orchestrator.get_plan_status(plan_id)
        return _tool_result(result)

    async def _wait_completion(self, params: dict[str, Any]) -> dict[str, Any]:
        plan_id = params.get("plan_id")
        result = await self.orchestrator.wait_for_completion(
            plan_id,
            params.get("poll_interval", 5),
            params.get("timeout", 3600),
        )
        return _tool_result(result)

    async def _get_cluster_status(self, params: dict[str, Any]) -> dict[str, Any]:
        result = await self.gateway.get_cluster_status()
        return _tool_result(result)

    async def _list_idle_agents(self, params: dict[str, Any]) -> dict[str, Any]:
        agents = await self.gateway.get_idle_agents()
        return _tool_result({"agents": agents, "count": len(agents)})

    async def _get_markdown_report(self, params: dict[str, Any]) -> dict[str, Any]:
        plan_id = params.get("plan_id")
        if not plan_id:
            raise ValueError("plan_id is required")
        report = await self.gateway.get_plan_report(plan_id)
        return _tool_result({"report": report}, text=json.dumps(report, ensure_ascii=False))

    async def _get_agent_progress(self, params: dict[str, Any]) -> dict[str, Any]:
        plan_id = params.get("plan_id")
        agent_id = params.get("agent_id")
        limit = int(params.get("limit", 10))
        limit = max(1, min(limit, 50))

        if not plan_id:
            raise ValueError("plan_id is required")

        # 通过 Gateway API 获取计划状态，从中提取 Agent 进度
        status = await self.gateway.get_plan_report(plan_id)
        agents = status.get("agents") or status.get("agent_statuses") or []

        if agent_id:
            agents = [a for a in agents if a.get("agent_id") == agent_id]
        agents = agents[:limit]

        return _tool_result(
            {
                "plan_id": plan_id,
                "agents": agents,
                "count": len(agents),
            },
            text=json.dumps(agents, ensure_ascii=False, indent=2),
        )

    async def _retry_failed(self, params: dict[str, Any]) -> dict[str, Any]:
        result = await self.orchestrator.retry_failed_tasks(params.get("plan_id"))
        return _tool_result(result)


async def run_mcp_server():
    gateway_url = os.getenv("GATEWAY_URL", "http://localhost:8000")
    server = SkillServer(gateway_url)

    while True:
        line = sys.stdin.readline()
        if not line:
            break

        line = line.strip()
        if not line:
            continue

        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            print(json.dumps(_jsonrpc_error(None, -32700, f"Parse error: {exc}")), flush=True)
            continue

        response = await server.handle_message(request)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


def main():
    asyncio.run(run_mcp_server())


if __name__ == "__main__":
    main()
