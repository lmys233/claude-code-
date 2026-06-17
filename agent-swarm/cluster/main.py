"""
Cluster 服务 — 管理 Agent 池并提供 HTTP 接口。
"""

import asyncio
import logging

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from shared import config
from shared.config import AGENT_RUNNING
from cluster.agent_launcher import AgentLauncher
from cluster.dispatcher import Dispatcher
from cluster.monitor import Monitor

logger = logging.getLogger("cluster.main")

app = FastAPI(title="Agent Swarm Cluster", version="2.0.0")

launcher = AgentLauncher()
dispatcher = Dispatcher()
monitor: Monitor | None = None


@app.middleware("http")
async def api_key_middleware(request: Request, call_next):
    """验证内部 API 请求。"""
    if request.method == "OPTIONS":
        return await call_next(request)

    if request.url.path == "/status" and request.method == "GET":
        pass  # /status 可公开访问（供 Gateway 查询）
    else:
        api_key = request.headers.get("X-API-Key", "")
        if api_key != config.GATEWAY_API_KEY:
            return JSONResponse(
                status_code=401,
                content={"success": False, "error": "无效或缺失 API Key"},
            )

    return await call_next(request)


@app.post("/dispatch")
async def handle_dispatch(request: Request):
    """Gateway 通知有新计划，分配任务给空闲 agent。

    Body: {"plan_id": str, "plan_md_path": str}
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="无效的 JSON body")

    plan_id = body.get("plan_id", "")
    plan_md_path = body.get("plan_md_path", "")

    if not plan_md_path:
        raise HTTPException(status_code=400, detail="缺少 plan_md_path")

    # 获取空闲 agent
    if monitor is None:
        idle_agent_ids = launcher.agent_ids
    else:
        statuses = monitor.get_all_statuses()
        idle_agent_ids = [
            s["agent_id"] for s in statuses
            if s["status"] == AGENT_RUNNING
        ]

    results = dispatcher.assign_to_idle_agents(plan_md_path, idle_agent_ids)

    logger.info(
        "[Cluster] 计划 %s 已分配: %d 个任务 → %d 个 agent",
        plan_id, len(results), len(idle_agent_ids),
    )

    return {
        "success": True,
        "plan_id": plan_id,
        "assignments": results,
    }


@app.get("/status")
async def handle_status():
    """返回 agent 池状态。"""
    if monitor is None:
        agents = [
            {"agent_id": aid, "status": "unknown", "pid": None}
            for aid in launcher.agent_ids
        ]
    else:
        agents = monitor.get_all_statuses()

    return {
        "success": True,
        "pool_size": config.AGENT_POOL_SIZE,
        "agents": agents,
    }


async def main():
    global monitor

    print(f"[Cluster] 启动 {config.AGENT_POOL_SIZE} 个 Agent...")
    launcher.launch_all()

    monitor = Monitor(launcher, poll_interval=10.0)
    monitor_task = asyncio.create_task(monitor.run_loop())

    print(f"[Cluster] HTTP 服务: http://{config.CLUSTER_HOST}:{config.CLUSTER_PORT}")
    config_obj = uvicorn.Config(
        app,
        host=config.CLUSTER_HOST,
        port=config.CLUSTER_PORT,
        log_level="info",
    )
    server = uvicorn.Server(config_obj)

    try:
        await server.serve()
    finally:
        monitor_task.cancel()
        for agent_id in launcher.agent_ids:
            launcher.kill_agent(agent_id)


if __name__ == "__main__":
    asyncio.run(main())
