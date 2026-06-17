"""
AgentClusterManager - Agent 集群管理程序
管理多个 MinMaxAgent 实例，负责任务分配、Agent 生命周期管理
"""

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

import httpx

from config import config as app_config
from agent.base_executor import AgentExecutor
from core.agent_pool import AgentPool, get_agent_pool
from core.task_board import TaskBoard, get_task_board
from core.agent_task_tracker import AgentTaskTracker, get_agent_tracker
from core.models import TaskStatus
from gateway.auth import gateway_auth_headers
from agent.claude_code_agent import ClaudeCodeAgent
from agent.foreground_claude_code_agent import ForegroundClaudeCodeAgent
from agent.minmax_agent import MinMaxAgent


# region agent log
def _agent_debug_log(run_id: str, hypothesis_id: str, location: str, message: str, data: dict):
    if os.getenv("DEBUG", "false").lower() != "true":
        return
    payload = {
        "sessionId": os.getenv("DEBUG_SESSION_ID", "agent-swarm"),
        "runId": run_id,
        "hypothesisId": hypothesis_id,
        "location": location,
        "message": message,
        "data": data,
        "timestamp": int(time.time() * 1000),
    }
    log_path = Path(__file__).resolve().parents[1] / "debug-agent-swarm.log"
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(payload, ensure_ascii=False) + "\n")
# endregion


class AgentState(str, Enum):
    """Agent 状态"""
    IDLE = "idle"           # 空闲
    RUNNING = "running"     # 执行任务中
    PAUSED = "paused"       # 暂停
    STOPPING = "stopping"   # 停止中
    STOPPED = "stopped"     # 已停止


@dataclass
class ManagedAgent:
    """被管理的 Agent 实例"""
    agent_id: str
    instance: AgentExecutor
    state: AgentState = AgentState.IDLE
    current_task_id: Optional[str] = None
    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_heartbeat: str = field(default_factory=lambda: datetime.now().isoformat())
    idle_since: str = field(default_factory=lambda: datetime.now().isoformat())
    tasks_completed: int = 0
    health_status: str = "unknown"
    health_error: Optional[str] = None
    last_health_check: Optional[str] = None


class AgentClusterManager:
    """
    Agent 集群管理器

    职责：
    1. 启动/停止 Agent 实例
    2. 分配任务给 Agent
    3. 监控 Agent 状态
    4. 处理 Agent 异常/超时
    5. 动态调整 Agent 数量
    """

    def __init__(
        self,
        minmax_api_key: str = None,
        gateway_url: str = "http://localhost:8000",
        min_pool_size: int = 2,
        max_pool_size: int = 6,
        agent_idle_timeout: int = 300,  # 5分钟空闲后停止
        task_timeout: int = 600,  # 10分钟任务超时
        heartbeat_interval: int = 30  # 30秒心跳
    ):
        self.minmax_api_key = minmax_api_key or os.getenv("ANTHROPIC_AUTH_TOKEN")
        self.gateway_url = gateway_url

        # Agent 池大小配置
        self.min_pool_size = min_pool_size
        self.max_pool_size = max_pool_size

        # 超时配置
        self.agent_idle_timeout = agent_idle_timeout
        self.task_timeout = task_timeout
        self.heartbeat_interval = heartbeat_interval

        # 被管理的 Agent 实例
        self._agents: dict[str, ManagedAgent] = {}

        # Agent 池（用于任务分配）
        self._pool = get_agent_pool()

        # 任务看板
        self._board = get_task_board()

        # 追踪器
        self._tracker = get_agent_tracker()

        # 锁
        self._lock = asyncio.Lock()

        # 运行状态
        self._running = False

        # 心跳任务
        self._heartbeat_task: Optional[asyncio.Task] = None

        # 任务监控任务
        self._monitor_task: Optional[asyncio.Task] = None
        self._execution_tasks: dict[str, asyncio.Task] = {}

    # ==================== 生命周期管理 ====================

    async def start(self):
        """启动集群管理器"""
        if self._running:
            return

        self._running = True
        _agent_debug_log(
            "pre-fix",
            "H1,H2,H4",
            "agent/cluster_manager.py:start",
            "cluster_start_config",
            {
                "min_pool_size": self.min_pool_size,
                "max_pool_size": self.max_pool_size,
                "gateway_url": self.gateway_url,
                "api_key_present": bool(self.minmax_api_key),
            },
        )

        # 启动最小数量的 Agent
        for i in range(self.min_pool_size):
            await self._start_agent(f"agent-{i}")

        # 启动后立即验证每个预启动 Agent 的 LLM 可用性。
        await self.check_agents_health()

        # 启动心跳任务
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

        # 启动监控任务
        self._monitor_task = asyncio.create_task(self._monitor_loop())

        print(f"AgentClusterManager started with {len(self._agents)} agents")

    async def stop(self):
        """停止集群管理器"""
        if not self._running:
            return

        self._running = False

        # 停止心跳和监控
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
        if self._monitor_task:
            self._monitor_task.cancel()

        # 停止所有 Agent
        for agent_id in list(self._agents.keys()):
            await self._stop_agent(agent_id)

        print("AgentClusterManager stopped")

    async def _start_agent(self, agent_id: str = None) -> str:
        """启动一个新的 Agent 实例"""
        async with self._lock:
            if agent_id is None:
                agent_id = f"agent-{uuid.uuid4().hex[:8]}"

            if agent_id in self._agents:
                return agent_id

            agent = self._create_agent_instance(agent_id)

            managed = ManagedAgent(
                agent_id=agent_id,
                instance=agent,
                state=AgentState.IDLE
            )

            self._agents[agent_id] = managed
            _agent_debug_log(
                "pre-fix",
                "H2,H4",
                "agent/cluster_manager.py:_start_agent",
                "agent_object_created",
                {
                    "agent_id": agent_id,
                    "state": managed.state.value,
                    "total_agents": len(self._agents),
                },
            )

            return agent_id

    def _create_agent_instance(self, agent_id: str):
        """Create an executor for the configured runtime."""
        runtime = app_config.agent_runtime.lower()
        if runtime == "claude_code":
            return ClaudeCodeAgent(
                agent_id=agent_id,
                command=app_config.claude_code_command,
                extra_args=app_config.claude_code_args,
                workspace_root=app_config.agent_workspace_root,
                context_root=app_config.agent_context_root,
                context_heartbeat_interval=app_config.agent_context_heartbeat_interval,
                timeout=app_config.agent_task_timeout,
                gateway_url=self.gateway_url,
            )
        if runtime in ("foreground_claude_code", "foreground", "foreground_claude"):
            return ForegroundClaudeCodeAgent(
                agent_id=agent_id,
                command=app_config.claude_code_command,
                extra_args=app_config.claude_code_args,
                workspace_root=app_config.agent_workspace_root,
                context_root=app_config.agent_context_root,
                context_heartbeat_interval=app_config.agent_context_heartbeat_interval,
                timeout=app_config.agent_task_timeout,
                gateway_url=self.gateway_url,
            )

        return MinMaxAgent(
            agent_id=agent_id,
            gateway_url=self.gateway_url,
            system_prompt=f"你是一个专业的编程 Agent，代号 {agent_id}。"
        )

    async def check_agents_health(self) -> bool:
        """Ping every managed Agent with a tiny LLM request."""
        async with self._lock:
            agents = list(self._agents.items())

        results: list[bool] = []
        for agent_id, managed in agents:
            ok = await self._check_single_agent_health(agent_id, managed)
            results.append(ok)

        healthy = all(results) if results else False
        if not healthy:
            status = await self.get_status()
            print("[Cluster] 集群健康检查失败，以下 Agent 不可用：")
            for agent in status["agents"]:
                if agent["health_status"] != "healthy":
                    print(f"[Cluster] - {agent['agent_id']}: {agent['health_error']}")
        else:
            print(f"[Cluster] 集群健康检查通过，{len(results)} 个 Agent 可用")

        return healthy

    async def _check_single_agent_health(self, agent_id: str, managed: ManagedAgent) -> bool:
        """Run a lightweight ping through the Agent's LLM client."""
        try:
            await managed.instance.health_check()
            health_status = "healthy"
            health_error = None
            ok = True
        except Exception as exc:
            health_status = "unhealthy"
            if isinstance(exc, httpx.HTTPStatusError):
                health_error = (
                    f"HTTP {exc.response.status_code} {exc.response.reason_phrase} "
                    f"for {exc.request.url}"
                )
            else:
                health_error = str(exc)
            ok = False

        async with self._lock:
            if agent_id in self._agents:
                current = self._agents[agent_id]
                current.health_status = health_status
                current.health_error = health_error
                current.last_health_check = datetime.now().isoformat()

        _agent_debug_log(
            "pre-fix",
            "H1,H2,H3",
            "agent/cluster_manager.py:_check_single_agent_health",
            "agent_health_check_result",
            {
                "agent_id": agent_id,
                "health_status": health_status,
                "error_sample": (health_error or "")[:180],
            },
        )
        return ok

    async def _stop_agent(self, agent_id: str):
        """停止一个 Agent 实例"""
        async with self._lock:
            if agent_id not in self._agents:
                return

            managed = self._agents[agent_id]
            managed.state = AgentState.STOPPING

            # 如果有当前任务，等待完成
            if managed.current_task_id:
                # 标记任务失败
                await self._tracker.fail_task(agent_id, "Agent stopped")

            if hasattr(managed.instance, "stop"):
                await managed.instance.stop()

            managed.state = AgentState.STOPPED
            del self._agents[agent_id]

    # ==================== 任务分配 ====================

    async def assign_task(
        self,
        task_id: str,
        task_description: str,
        task_params: dict = None
    ) -> str:
        """
        分配任务给一个空闲的 Agent

        Returns:
            被分配的 agent_id
        """
        # 查找空闲 Agent
        agent_id = await self._get_idle_agent()

        if not agent_id:
            # 尝试扩展 Agent 池
            if len(self._agents) < self.max_pool_size:
                agent_id = await self._start_agent()
                managed = self._agents.get(agent_id)
                if managed:
                    ok = await self._check_single_agent_health(agent_id, managed)
                    if not ok:
                        await self._stop_agent(agent_id)
                        agent_id = None
            if not agent_id:
                # 等待空闲 Agent
                agent_id = await self._wait_for_idle_agent()

        if not agent_id:
            raise RuntimeError("No available healthy agent")

        # 分配任务
        await self._do_assign_task(agent_id, task_id, task_description, task_params)

        return agent_id

    async def _get_idle_agent(self) -> Optional[str]:
        """获取一个空闲的 Agent"""
        async with self._lock:
            for agent_id, managed in self._agents.items():
                if managed.state == AgentState.IDLE:
                    return agent_id
            return None

    async def _wait_for_idle_agent(self, timeout: float = 60) -> Optional[str]:
        """等待空闲 Agent"""
        start = asyncio.get_event_loop().time()

        while asyncio.get_event_loop().time() - start < timeout:
            agent_id = await self._get_idle_agent()
            if agent_id:
                return agent_id
            await asyncio.sleep(1)

        return None

    async def _do_assign_task(
        self,
        agent_id: str,
        task_id: str,
        task_description: str,
        task_params: dict = None
    ):
        """实际执行任务分配"""
        async with self._lock:
            if agent_id not in self._agents:
                raise ValueError(f"Agent {agent_id} not found")

            managed = self._agents[agent_id]
            if managed.state != AgentState.IDLE:
                raise RuntimeError(f"Agent {agent_id} is not idle")
            managed.state = AgentState.RUNNING
            managed.current_task_id = task_id

        # 在后台执行任务
        task = asyncio.create_task(
            self._execute_task(agent_id, task_id, task_description, task_params)
        )
        self._execution_tasks[agent_id] = task
        task.add_done_callback(lambda done, aid=agent_id: self._handle_execution_done(aid, done))
        print(f"[Cluster] 已创建执行任务: {task_id} -> agent {agent_id}, task={task}")

    def _handle_execution_done(self, agent_id: str, task: asyncio.Task):
        self._execution_tasks.pop(agent_id, None)
        try:
            task.result()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            print(f"[Cluster] 执行任务出现未处理异常: agent={agent_id}, error={exc}")

    async def _execute_task(
        self,
        agent_id: str,
        task_id: str,
        task_description: str,
        task_params: dict = None
    ):
        """执行任务"""
        print(f"[Cluster] _execute_task 开始: agent={agent_id}, task={task_id}")
        _agent_debug_log(
            "pre-fix",
            "H1,H3,H5",
            "agent/cluster_manager.py:_execute_task",
            "task_execution_started",
            {
                "agent_id": agent_id,
                "task_id": task_id,
                "description_length": len(task_description or ""),
                "description_sample": (task_description or "")[:80],
            },
        )
        managed = self._agents.get(agent_id)
        if not managed:
            print(f"[Cluster] _execute_task 失败: agent {agent_id} 不存在")
            return

        try:
            print(f"[Cluster] _execute_task 调用 agent.execute_task: agent={agent_id}, task={task_id}")
            async with managed.instance:
                result = await managed.instance.execute_task(
                    task_id=task_id,
                    task_description=task_description,
                    task_params=task_params
                )
            print(f"[Cluster] _execute_task 完成: agent={agent_id}, task={task_id}, result={result}")

            await self._callback_gateway(task_id, agent_id, result)

        except Exception as e:
            print(f"[Cluster] _execute_task 异常: agent={agent_id}, task={task_id}, error={e}")
            await self._callback_gateway(task_id, agent_id, {
                "status": "failed",
                "error": str(e),
            })

        finally:
            # 重置 Agent 状态
            async with self._lock:
                if agent_id in self._agents:
                    managed = self._agents[agent_id]
                    managed.state = AgentState.IDLE
                    managed.current_task_id = None
                    managed.idle_since = datetime.now().isoformat()
                    managed.tasks_completed += 1
            print(f"[Cluster] _execute_task 结束: agent={agent_id}, task={task_id}")

    async def _callback_gateway(self, task_id: str, agent_id: str, result: dict):
        """Report the final task result to Gateway, which owns durable task state."""
        status_raw = result.get("status", "failed")
        status_l = str(status_raw).lower()

        if status_l in ("running", TaskStatus.RUNNING.value):
            payload = {
                "task_id": task_id,
                "agent_id": agent_id,
                "status": TaskStatus.RUNNING.value,
                "result": result.get("result"),
                "error": None,
            }
        elif status_l in (TaskStatus.COMPLETED.value, "completed"):
            payload = {
                "task_id": task_id,
                "agent_id": agent_id,
                "status": TaskStatus.COMPLETED.value,
                "result": result.get("result")
                or {
                    key: value
                    for key, value in result.items()
                    if key not in {"status", "error", "task_id", "agent_id"}
                },
                "error": None,
            }
        else:
            payload = {
                "task_id": task_id,
                "agent_id": agent_id,
                "status": TaskStatus.FAILED.value,
                "result": None,
                "error": result.get("error", "Unknown error"),
            }
        _agent_debug_log(
            "pre-fix",
            "H1,H3,H4",
            "agent/cluster_manager.py:_callback_gateway",
            "callback_gateway_payload",
            {
                "agent_id": agent_id,
                "task_id": task_id,
                "status": payload["status"],
                "error_type": type(payload["error"]).__name__ if payload["error"] else None,
                "error_sample": (payload["error"] or "")[:160],
            },
        )

        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{self.gateway_url}/api/v1/tasks/{task_id}/callback",
                headers=gateway_auth_headers(),
                json=payload,
            )
            response.raise_for_status()

    # ==================== 心跳与监控 ====================

    async def _heartbeat_loop(self):
        """心跳循环"""
        while self._running:
            try:
                await asyncio.sleep(self.heartbeat_interval)
                await self._do_heartbeat()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Heartbeat error: {e}")

    async def _do_heartbeat(self):
        """执行心跳"""
        agents_to_stop: list[str] = []
        async with self._lock:
            now = datetime.now().isoformat()

            for agent_id, managed in list(self._agents.items()):
                managed.last_heartbeat = now

                # 检查空闲超时
                if managed.state == AgentState.IDLE:
                    # 检查空闲时间
                    last_active = datetime.fromisoformat(managed.idle_since)
                    idle_seconds = (datetime.now() - last_active).total_seconds()

                    if idle_seconds > self.agent_idle_timeout:
                        # 空闲超时，停止 Agent（如果 Agent 数量超过最小值）
                        if len(self._agents) > self.min_pool_size:
                            agents_to_stop.append(agent_id)

        for agent_id in agents_to_stop:
            await self._stop_agent(agent_id)

    async def _monitor_loop(self):
        """监控循环"""
        while self._running:
            try:
                await asyncio.sleep(self.heartbeat_interval)
                await self._do_monitor()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Monitor error: {e}")

    async def _do_monitor(self):
        """执行监控"""
        # 检查任务超时
        async with self._lock:
            for agent_id, managed in self._agents.items():
                if managed.state == AgentState.RUNNING and managed.current_task_id:
                    # TODO: 检查任务是否超时
                    pass

    # ==================== 状态查询 ====================

    async def get_status(self) -> dict:
        """获取集群状态"""
        async with self._lock:
            agents = []
            for agent_id, managed in self._agents.items():
                agents.append({
                    "agent_id": agent_id,
                    "state": managed.state.value,
                    "current_task_id": managed.current_task_id,
                    "tasks_completed": managed.tasks_completed,
                    "health_status": managed.health_status,
                    "health_error": managed.health_error,
                    "last_health_check": managed.last_health_check,
                    "last_heartbeat": managed.last_heartbeat,
                    "started_at": managed.started_at
                })

            unhealthy_agents = [
                agent["agent_id"]
                for agent in agents
                if agent["health_status"] != "healthy"
            ]
            available_agents = [
                agent["agent_id"]
                for agent in agents
                if agent["health_status"] == "healthy"
                and agent["state"] in {AgentState.IDLE.value, AgentState.RUNNING.value}
            ]
            can_expand = len(self._agents) < self.max_pool_size
            can_accept_tasks = bool(available_agents) or can_expand

            return {
                "running": self._running,
                "healthy": can_accept_tasks,
                "unhealthy_agents": unhealthy_agents,
                "available_agents": available_agents,
                "can_accept_tasks": can_accept_tasks,
                "total_agents": len(self._agents),
                "idle_agents": sum(1 for m in self._agents.values() if m.state == AgentState.IDLE),
                "running_agents": sum(1 for m in self._agents.values() if m.state == AgentState.RUNNING),
                "agents": agents,
                "config": {
                    "min_pool_size": self.min_pool_size,
                    "max_pool_size": self.max_pool_size,
                    "agent_idle_timeout": self.agent_idle_timeout,
                    "task_timeout": self.task_timeout
                }
            }

    async def get_idle_agents(self) -> list[str]:
        """获取空闲的 Agent"""
        async with self._lock:
            return [
                agent_id for agent_id, m in self._agents.items()
                if m.state == AgentState.IDLE and m.health_status == "healthy"
            ]

    async def get_running_agents(self) -> list[str]:
        """获取运行中的 Agent"""
        async with self._lock:
            return [
                agent_id for agent_id, m in self._agents.items()
                if m.state == AgentState.RUNNING
            ]

    # ==================== 手动控制 ====================

    async def pause_agent(self, agent_id: str):
        """暂停 Agent"""
        async with self._lock:
            if agent_id in self._agents:
                self._agents[agent_id].state = AgentState.PAUSED

    async def resume_agent(self, agent_id: str):
        """恢复 Agent"""
        async with self._lock:
            if agent_id in self._agents:
                self._agents[agent_id].state = AgentState.IDLE

    async def scale_up(self, count: int = 1):
        """扩展 Agent 数量"""
        for _ in range(count):
            async with self._lock:
                can_start = len(self._agents) < self.max_pool_size
            if not can_start:
                break
            await self._start_agent()

    async def scale_down(self, count: int = 1):
        """收缩 Agent 数量"""
        for _ in range(count):
            agent_to_stop = None
            async with self._lock:
                if len(self._agents) > self.min_pool_size:
                    for agent_id, managed in self._agents.items():
                        if managed.state == AgentState.IDLE:
                            agent_to_stop = agent_id
                            break
            if not agent_to_stop:
                break
            await self._stop_agent(agent_to_stop)


# ==================== 便捷函数 ====================

_manager: Optional[AgentClusterManager] = None


async def get_cluster_manager() -> AgentClusterManager:
    """获取集群管理器单例"""
    global _manager
    if _manager is None:
        _manager = AgentClusterManager()
    return _manager


# ==================== HTTP Server（用于接收 Gateway 的任务） ====================

async def run_http_server(manager: AgentClusterManager, host: str = "127.0.0.1", port: int = 9000):
    """运行 HTTP 服务器，接收 gateway 的任务下发"""
    from fastapi import FastAPI, HTTPException
    import uvicorn

    app = FastAPI(title="Cluster Manager API")

    @app.post("/tasks/dispatch")
    async def http_dispatch_task(request: dict):
        """HTTP 接口：接收 gateway 下发的任务"""
        task_id = request.get("task_id", "")
        task_description = request.get("task_description", "")
        task_info = request.get("task_info")
        print(f"\n[Cluster HTTP] 收到任务下发请求: {task_id}")
        print(f"[Cluster HTTP] 任务描述: {task_description[:100]}..." if len(task_description) > 100 else f"[Cluster HTTP] 任务描述: {task_description}")
        try:
            agent_id = await manager.assign_task(
                task_id=task_id,
                task_description=task_description or "",
                task_params=task_info
            )
            return {"status": "ok", "agent_id": agent_id, "task_id": task_id}
        except Exception as e:
            print(f"[Cluster HTTP] 任务下发失败: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/status")
    async def http_get_status():
        """HTTP 接口：返回真实 Cluster Manager 状态。"""
        return await manager.get_status()

    @app.get("/agents/idle")
    async def http_get_idle_agents():
        """HTTP 接口：返回空闲 Agent。"""
        agents = await manager.get_idle_agents()
        return {"status": "ok", "count": len(agents), "agents": agents}

    print(f"[Cluster HTTP] 启动任务接收服务: http://{host}:{port}")
    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()
