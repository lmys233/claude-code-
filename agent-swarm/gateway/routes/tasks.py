"""
Gateway REST API 路由。
"""

import httpx
from fastapi import APIRouter, HTTPException

from shared import config
from shared.config import TASK_COMPLETED
from shared.plan_reader import parse_plan
from gateway.models import (
    ClusterStatusResponse,
    CreatePlanRequest,
    CreatePlanResponse,
    ErrorResponse,
    PlanStatusResponse,
    SubmitPlanResponse,
)
from gateway.plan_writer import create_plan_tree

router = APIRouter()

# plan_id → plan_md_path 映射（内存存储）
_plan_registry: dict[str, str] = {}


@router.post(
    "/api/v1/plans",
    response_model=CreatePlanResponse,
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
async def create_plan(body: CreatePlanRequest):
    """接收任务需求，生成 plan_id，创建目录树和 plan.md。"""
    try:
        plan_md_path = create_plan_tree(
            workspace_root=body.workspace_root,
            plan_id=body.plan_id,
            requirement=body.requirement,
            subtasks=body.subtasks,
        )
        # 从路径提取 plan_id
        plan_id = plan_md_path.replace("\\", "/").split("/")[-2]
        _plan_registry[plan_id] = plan_md_path
        return CreatePlanResponse(
            success=True,
            plan_id=plan_id,
            plan_md_path=plan_md_path,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post(
    "/api/v1/plans/{plan_id}/submit",
    response_model=SubmitPlanResponse,
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
async def submit_plan(plan_id: str):
    """通知 Cluster 有新任务。"""
    plan_md_path = _plan_registry.get(plan_id)
    if not plan_md_path:
        plan_md_path = str(
            config.PROJECT_ROOT / "agent-swarm" / plan_id / "plan.md"
        )

    cluster_url = f"http://{config.CLUSTER_HOST}:{config.CLUSTER_PORT}"

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{cluster_url}/dispatch",
                json={"plan_id": plan_id, "plan_md_path": plan_md_path},
                headers={"x-api-key": config.GATEWAY_API_KEY},
            )
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=502,
                    detail=f"Cluster 返回错误: {resp.status_code} {resp.text}",
                )
            return SubmitPlanResponse(
                success=True,
                plan_id=plan_id,
                message="已通知 Cluster",
            )
    except httpx.ConnectError:
        raise HTTPException(status_code=502, detail=f"无法连接 Cluster ({cluster_url})")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get(
    "/api/v1/plans/{plan_id}/status",
    response_model=PlanStatusResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_plan_status(plan_id: str):
    """读 plan.md 返回任务进度，同时尝试获取 Agent 状态。"""
    plan_md_path = _plan_registry.get(plan_id)
    if not plan_md_path:
        plan_md_path = str(
            config.PROJECT_ROOT / "agent-swarm" / plan_id / "plan.md"
        )

    try:
        plan = parse_plan(plan_md_path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"plan 不存在: {plan_id}")

    total = len(plan["tasks"])
    completed = sum(1 for t in plan["tasks"] if t.get("status") == TASK_COMPLETED)

    # 尝试获取 Cluster 中的 Agent 状态
    agents: list[dict] = []
    cluster_url = f"http://{config.CLUSTER_HOST}:{config.CLUSTER_PORT}"
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{cluster_url}/status")
            if resp.status_code < 400:
                agents = resp.json().get("agents", [])
    except Exception:
        pass  # Cluster 不可用时忽略

    return PlanStatusResponse(
        success=True,
        plan_id=plan_id,
        total_tasks=total,
        completed_tasks=completed,
        tasks=plan["tasks"],
        agents=agents,
    )


@router.get(
    "/api/v1/cluster/status",
    response_model=ClusterStatusResponse,
    responses={502: {"model": ErrorResponse}},
)
async def get_cluster_status():
    """转发 Cluster GET /status。"""
    cluster_url = f"http://{config.CLUSTER_HOST}:{config.CLUSTER_PORT}"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{cluster_url}/status")
            resp.raise_for_status()
            data = resp.json()
            return ClusterStatusResponse(
                success=True,
                pool_size=data.get("pool_size", 0),
                agents=data.get("agents", []),
            )
    except httpx.ConnectError:
        raise HTTPException(status_code=502, detail=f"无法连接 Cluster ({cluster_url})")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
