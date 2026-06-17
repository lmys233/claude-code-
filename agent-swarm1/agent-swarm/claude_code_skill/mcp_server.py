"""
Claude Code Skill - MCP server.

Communicates over stdin/stdout using JSON-RPC and MCP tool methods.
"""

import asyncio
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("mcp_server")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from claude_code_skill.client import get_gateway_client, sanitize_data, sanitize_text
from claude_code_skill.task_orchestrator import SubTask, TaskOrchestrator, TaskPlan
from core.plan_artifacts import write_plan_tree

# 计划执行器（可选，保留兼容）
try:
    from plan_executor import PlanExecutor
    PLAN_EXECUTOR_AVAILABLE = True
except ImportError:
    PLAN_EXECUTOR_AVAILABLE = False
    PlanExecutor = None

JSONRPC_VERSION = "2.0"
MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "agent-swarm"
SERVER_VERSION = "1.0.0"

# 计划执行器工具定义
PLAN_EXECUTOR_TOOLS = [
    {
        "name": "pe_create_plan",
        "description": "【计划执行器】创建任务计划（带LLM依赖分析）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "requirement": {
                    "type": "string",
                    "description": "完整业务需求描述",
                },
                "subtasks": {
                    "type": "array",
                    "description": "子任务列表",
                    "items": {
                        "type": "object",
                        "properties": {
                            "task_id": {"type": "string"},
                            "description": {"type": "string"},
                        },
                        "required": ["task_id", "description"],
                    },
                },
            },
            "required": ["requirement", "subtasks"],
        },
    },
    {
        "name": "pe_submit_plan",
        "description": "【计划执行器】提交任务计划到集群调度",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "pe_create_plan返回的plan_id",
                },
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "pe_get_status",
        "description": "【计划执行器】获取计划执行状态",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {
                    "type": "string",
                    "description": "任务计划ID",
                },
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "pe_get_cluster_status",
        "description": "【计划执行器】获取集群状态",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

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
                    "description": "当前 Claude Code 会话打开的项目根目录（绝对路径）。调用 create_plan 前须在对话中声明；与 requirement 一并传入，用于在工作区下生成 agent-swarm/<plan_id>/plan.md。",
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
        "description": "获取格式化Markdown详细任务进度报告，含每个子任务执行详情",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_agent_progress",
        "description": "读取agent-swarm内部agent_context，查看子Agent实时心跳、当前任务、产物目录和已变更文件",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {
                    "type": "string",
                    "description": "可选：只查看指定Agent",
                },
                "limit": {
                    "type": "integer",
                    "description": "最多返回多少条最近上下文记录",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "required": [],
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

        # 计划执行器（可选）
        self._plan_executor = None
        self._plan_executor_plans: dict[str, Any] = {}
        if PLAN_EXECUTOR_AVAILABLE:
            self._plan_executor = PlanExecutor(
                gateway_client=self.gateway,
                llm_client=None,  # 可以传入 LLM 客户端
            )
            logger.info("[MCP] 计划执行器已初始化")
        else:
            logger.info("[MCP] 计划执行器未启用（plan_executor模块不可用）")

    async def handle_tool_call(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        # 计划执行器工具
        if tool_name == "pe_create_plan":
            return await self._pe_create_plan(args)
        if tool_name == "pe_submit_plan":
            return await self._pe_submit_plan(args)
        if tool_name == "pe_get_status":
            return await self._pe_get_status(args)
        if tool_name == "pe_get_cluster_status":
            return await self._pe_get_cluster_status(args)

        # 原有工具（兼容）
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
                all_tools = TOOLS[:]
                if PLAN_EXECUTOR_AVAILABLE:
                    all_tools = PLAN_EXECUTOR_TOOLS + TOOLS
                return _jsonrpc_result(request_id, {"tools": all_tools})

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
        paths: dict[str, str] = {}
        ws = (params.get("workspace_root") or "").strip()
        if ws:
            plan.workspace_root = ws
            paths = write_plan_tree(plan, ws)
        payload = {
            "plan_id": plan.plan_id,
            **paths,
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
        # 先检查是否是 PlanExecutor 的计划
        if self._plan_executor and plan_id in self._plan_executor_plans:
            status = self._plan_executor.get_plan_status(plan_id)
            return _tool_result(status)
        # 否则使用旧的 TaskOrchestrator
        result = await self.orchestrator.get_plan_status(plan_id)
        return _tool_result(result)

    async def _wait_completion(self, params: dict[str, Any]) -> dict[str, Any]:
        plan_id = params.get("plan_id")
        # PlanExecutor 不支持 wait_completion，返回错误
        if self._plan_executor and plan_id in self._plan_executor_plans:
            return _tool_result({"error": "请使用 pe_get_status 查询状态"}, "PlanExecutor 计划请使用 pe_get_status 查询状态")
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
        report = await self.gateway.get_markdown_report()
        return _tool_result({"report": report}, text=report)

    async def _get_agent_progress(self, params: dict[str, Any]) -> dict[str, Any]:
        agent_id = params.get("agent_id")
        limit = int(params.get("limit", 10))
        limit = max(1, min(limit, 50))
        context_root = Path(os.getenv("AGENT_CONTEXT_ROOT", "./agent_context"))

        if not context_root.exists():
            return _tool_result(
                {"context_root": str(context_root), "agents": [], "count": 0},
                text=f"agent_context 不存在: {context_root}",
            )

        context_files = sorted(
            (path for path in context_root.rglob("*.md") if path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )

        agents: list[dict[str, Any]] = []
        for context_file in context_files:
            progress = self._parse_agent_context(context_file)
            if agent_id and progress.get("agent_id") != agent_id:
                continue
            agents.append(progress)
            if len(agents) >= limit:
                break

        return _tool_result(
            {
                "context_root": str(context_root),
                "agents": agents,
                "count": len(agents),
            },
            text=self._format_agent_progress(agents, context_root),
        )

    def _parse_agent_context(self, context_file: Path) -> dict[str, Any]:
        text = context_file.read_text(encoding="utf-8", errors="replace")
        status_matches = re.findall(r"^- Status: (.+)$", text, flags=re.MULTILINE)
        heartbeat_sections = re.findall(r"## Heartbeat\n(.*?)(?=\n## |\Z)", text, flags=re.DOTALL)
        last_heartbeat = heartbeat_sections[-1] if heartbeat_sections else ""
        changed_files = self._parse_changed_files(last_heartbeat or text)
        stat = context_file.stat()

        return {
            "agent_id": self._first_match(text, r"^# Agent Context - (.+)$"),
            "task_id": self._first_match(text, r"^- Task ID: (.+)$"),
            "workspace": self._first_match(text, r"^- Workspace: (.+)$"),
            "status": status_matches[-1] if status_matches else "unknown",
            "last_heartbeat_at": self._first_match(last_heartbeat, r"^- At: (.+)$"),
            "pid": self._first_match(last_heartbeat, r"^- PID: (.+)$"),
            "changed_files": changed_files,
            "context_path": str(context_file),
            "updated_at_epoch": stat.st_mtime,
        }

    @staticmethod
    def _first_match(text: str, pattern: str) -> str:
        match = re.search(pattern, text, flags=re.MULTILINE)
        return match.group(1).strip() if match else ""

    @staticmethod
    def _parse_changed_files(text: str) -> list[str]:
        match = re.search(
            r"(?:### Current Changed Files|## Changed Files)\n+(.*?)(?=\n(?:##|###) |\Z)",
            text,
            flags=re.DOTALL,
        )
        if not match:
            return []
        files = []
        for line in match.group(1).splitlines():
            line = line.strip()
            if not line.startswith("- "):
                continue
            value = line[2:].strip()
            if value and value != "(none)":
                files.append(value)
        return files

    @staticmethod
    def _format_agent_progress(agents: list[dict[str, Any]], context_root: Path) -> str:
        if not agents:
            return f"未找到 agent 进度记录。context_root: {context_root}"

        lines = ["## Agent 实时进度", ""]
        for item in agents:
            lines.append(f"### {item.get('agent_id') or 'unknown-agent'} / {item.get('task_id') or 'unknown-task'}")
            lines.append(f"- 状态: {item.get('status')}")
            if item.get("last_heartbeat_at"):
                lines.append(f"- 最近心跳: {item.get('last_heartbeat_at')}")
            if item.get("pid"):
                lines.append(f"- PID: {item.get('pid')}")
            if item.get("workspace"):
                lines.append(f"- 工作目录: `{item.get('workspace')}`")
            changed_files = item.get("changed_files") or []
            if changed_files:
                files = ", ".join(f"`{path}`" for path in changed_files[:20])
                suffix = " ..." if len(changed_files) > 20 else ""
                lines.append(f"- 当前变更: {files}{suffix}")
            lines.append(f"- 上下文: `{item.get('context_path')}`")
            lines.append("")
        return "\n".join(lines)

    async def _retry_failed(self, params: dict[str, Any]) -> dict[str, Any]:
        result = await self.orchestrator.retry_failed_tasks(params.get("plan_id"))
        return _tool_result(result)

    # ==================== 计划执行器工具实现 ====================

    async def _pe_create_plan(self, params: dict[str, Any]) -> dict[str, Any]:
        """【计划执行器】创建任务计划"""
        if not self._plan_executor:
            return _tool_result({"error": "计划执行器未启用"}, "计划执行器未启用，请检查 plan_executor 模块")

        requirement = params.get("requirement", "")
        subtasks = params.get("subtasks", [])

        plan_id = await self._plan_executor.create_plan(requirement, subtasks)
        self._plan_executor_plans[plan_id] = True

        return _tool_result({
            "plan_id": plan_id,
            "message": f"计划创建成功，共 {len(subtasks)} 个子任务",
            "note": "依赖分析已完成，任务已注册",
        })

    async def _pe_submit_plan(self, params: dict[str, Any]) -> dict[str, Any]:
        """【计划执行器】提交任务计划"""
        if not self._plan_executor:
            return _tool_result({"error": "计划执行器未启用"}, "计划执行器未启用")

        plan_id = params.get("plan_id")
        if not plan_id or plan_id not in self._plan_executor_plans:
            return _tool_result({"error": f"计划 {plan_id} 不存在"}, f"计划 {plan_id} 不存在")

        result = await self._plan_executor.submit_plan(plan_id)
        return _tool_result(result)

    async def _pe_get_status(self, params: dict[str, Any]) -> dict[str, Any]:
        """【计划执行器】获取计划状态"""
        if not self._plan_executor:
            return _tool_result({"error": "计划执行器未启用"}, "计划执行器未启用")

        plan_id = params.get("plan_id")
        status = self._plan_executor.get_plan_status(plan_id)
        return _tool_result(status)

    async def _pe_get_cluster_status(self, params: dict[str, Any]) -> dict[str, Any]:
        """【计划执行器】获取集群状态"""
        if not self._plan_executor:
            return await self._get_cluster_status(params)

        try:
            status = await self._plan_executor._cluster_status_fn()
            return _tool_result(status)
        except Exception as e:
            logger.error(f"[MCP] A层获取集群状态失败: {e}")
            return await self._get_cluster_status(params)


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
