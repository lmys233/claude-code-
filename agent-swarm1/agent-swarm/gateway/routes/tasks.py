"""
Task Routes - 任务相关路由
"""

import logging
import os
from fastapi import APIRouter, Depends, HTTPException

from config import config
from gateway.auth import require_gateway_api_key
from core.models import (
    SubTask, TaskCallbackRequest, TaskCreateRequest,
    TaskInfo, TaskStatus
)
from core.task_board import get_task_board
from core.agent_pool import get_agent_pool
from core.agent_task_tracker import get_agent_tracker
from core.context_compressor import get_context_compressor

logger = logging.getLogger("gateway.tasks")
router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


def get_cluster_url() -> str:
    """Return the current Cluster Manager URL, allowing tests/env overrides."""
    return os.getenv("CLUSTER_URL", config.cluster_url).rstrip("/")


@router.post("", response_model=dict, dependencies=[Depends(require_gateway_api_key)])
async def create_tasks(request: TaskCreateRequest):
    """
    创建任务
    Claude Code 下发任务时调用
    """
    logger.info(f"[Gateway] 收到创建任务请求，子任务数量: {len(request.subtasks) if request.subtasks else 0}")

    board = get_task_board()

    if request.subtasks:
        # 批量添加子任务
        logger.info(f"[Gateway] 批量创建 {len(request.subtasks)} 个子任务")
        task_infos = await board.add_tasks(request.subtasks)
        logger.info(f"[Gateway] 任务创建成功，task_ids: {[t.task_id for t in task_infos]}")
        return {
            "status": "ok",
            "message": f"成功创建 {len(task_infos)} 个子任务",
            "task_ids": [t.task_id for t in task_infos]
        }
    else:
        # 创建单个任务
        task = SubTask(
            task_id=f"task_{len(board._tasks) + 1}",
            description=request.description
        )
        logger.info(f"[Gateway] 创建单个任务: {task.task_id}")
        info = await board.add_task(task)
        return {
            "status": "ok",
            "task_id": info.task_id
        }


@router.get("/report/markdown")
async def get_markdown_report():
    """获取 Markdown 格式的进度报告"""
    logger.info("[Gateway] 收到获取 Markdown 进度报告请求")
    board = get_task_board()
    report = await board.generate_markdown_report()
    logger.info(f"[Gateway] 生成进度报告，长度: {len(report)} 字符")
    return {
        "status": "ok",
        "report": report
    }


@router.get("/pending/ready")
async def get_ready_tasks():
    """获取可下发的任务（依赖都已满足）"""
    logger.info("[Gateway] 收到获取可下发任务请求")
    board = get_task_board()
    task_ids = await board.get_pending_tasks()
    logger.info(f"[Gateway] 可下发任务数量: {len(task_ids)}")

    tasks = []
    for tid in task_ids:
        task = await board.get_task(tid)
        if task:
            tasks.append(task.model_dump())

    return {
        "status": "ok",
        "count": len(tasks),
        "tasks": tasks
    }


@router.get("/{task_id}", response_model=dict)
async def get_task(task_id: str):
    """获取任务信息"""
    logger.info(f"[Gateway] 收到获取任务请求: {task_id}")
    board = get_task_board()
    task = await board.get_task(task_id)

    if not task:
        logger.warning(f"[Gateway] 任务不存在: {task_id}")
        raise HTTPException(status_code=404, detail=f"任务 {task_id} 不存在")

    logger.info(f"[Gateway] 任务状态: {task_id} -> {task.status}")
    return {
        "status": "ok",
        "task": task.model_dump()
    }


@router.get("", response_model=dict)
async def list_tasks(status: TaskStatus = None):
    """获取所有任务"""
    board = get_task_board()

    if status:
        if status == TaskStatus.PENDING:
            task_ids = await board.get_all_pending()
        elif status == TaskStatus.DISPATCHED:
            task_ids = await board.get_dispatched_tasks()
        elif status == TaskStatus.RUNNING:
            task_ids = await board.get_running_tasks()
        elif status == TaskStatus.COMPLETED:
            task_ids = await board.get_completed_tasks()
        elif status == TaskStatus.FAILED:
            task_ids = await board.get_failed_tasks()
        else:
            task_ids = await board.get_all_pending()
    else:
        task_ids = board._task_order

    tasks = []
    for tid in task_ids:
        task = await board.get_task(tid)
        if task:
            tasks.append(task.model_dump())

    return {
        "status": "ok",
        "count": len(tasks),
        "tasks": tasks
    }


@router.post("/{task_id}/dispatch", dependencies=[Depends(require_gateway_api_key)])
async def dispatch_task(task_id: str, agent_id: str = None):
    """
    下发任务给 Agent
    """
    import httpx

    logger.info(f"[Gateway] 收到任务下发请求: {task_id} -> agent_id: {agent_id}")
    board = get_task_board()
    tracker = get_agent_tracker()

    # 检查任务是否存在且可下发
    task = await board.get_task(task_id)
    if not task:
        logger.warning(f"[Gateway] 任务不存在，无法下发: {task_id}")
        raise HTTPException(status_code=404, detail=f"任务 {task_id} 不存在")

    if task.status != TaskStatus.PENDING:
        logger.warning(f"[Gateway] 任务状态不是 PENDING，无法下发: {task_id}, 当前状态: {task.status}")
        raise HTTPException(status_code=400, detail=f"任务状态为 {task.status}，无法下发")

    # 先检查真实 Cluster 健康状态，避免把任务下发到不可用 Agent。
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            status_response = await client.get(f"{get_cluster_url()}/status")
            status_response.raise_for_status()
            cluster_status = status_response.json()
    except Exception as e:
        logger.warning(f"[Gateway] 获取 Cluster Manager 状态失败: {e}")
        raise HTTPException(status_code=503, detail=f"Cluster Manager 状态不可用: {e}")

    if cluster_status.get("healthy") is False and not cluster_status.get("can_accept_tasks", False):
        unhealthy_agents = cluster_status.get("unhealthy_agents", [])
        logger.warning(f"[Gateway] Cluster 不健康，拒绝下发任务: unhealthy_agents={unhealthy_agents}")
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Cluster 不健康，拒绝下发任务",
                "unhealthy_agents": unhealthy_agents,
            },
        )

    # 标记已下发
    logger.info(f"[Gateway] 正在下发任务: {task_id}")
    success = await board.dispatch_task(task_id, agent_id or "unassigned")
    if not success:
        logger.error(f"[Gateway] 任务下发失败: {task_id}")
        raise HTTPException(status_code=500, detail="任务下发失败")

    # 调用 cluster manager 的 HTTP 接口实际执行任务
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{get_cluster_url()}/tasks/dispatch",
                json={
                    "task_id": task_id,
                    "task_description": task.description,
                    "task_info": task.model_dump(),
                }
            )
            response.raise_for_status()
            assigned_agent_id = response.json().get("agent_id") or agent_id or "unassigned"
            logger.info(f"[Gateway] 已通知 Cluster Manager 执行任务: {task_id}")
    except Exception as e:
        logger.warning(f"[Gateway] 通知 Cluster Manager 失败: {e}")
        await board.fail_task(task_id, f"通知 Cluster Manager 失败: {e}")
        raise HTTPException(status_code=503, detail=f"通知 Cluster Manager 失败: {e}")

    # 更新任务真实执行状态与追踪器
    await board.start_task(task_id, assigned_agent_id)
    await tracker.assign_task(assigned_agent_id, task_id, task.description)
    logger.info(f"[Gateway] 任务下发成功: {task_id} -> {assigned_agent_id}")

    return {
        "status": "ok",
        "agent_id": assigned_agent_id,
        "message": f"任务 {task_id} 已下发给 {assigned_agent_id}"
    }


@router.post("/{task_id}/callback", dependencies=[Depends(require_gateway_api_key)])
async def task_callback(task_id: str, callback: TaskCallbackRequest):
    """
    任务完成回调
    Agent 完成任务后调用此接口
    """
    logger.info(f"[Gateway] 收到任务回调: task_id={callback.task_id}, status={callback.status}, agent_id={callback.agent_id}")
    if task_id != callback.task_id:
        raise HTTPException(
            status_code=400,
            detail=f"路径任务ID {task_id} 与回调任务ID {callback.task_id} 不一致",
        )

    board = get_task_board()
    tracker = get_agent_tracker()
    compressor = get_context_compressor()
    pool = get_agent_pool()

    # 处理回调
    success = await board.handle_callback(callback)
    if not success:
        logger.error(f"[Gateway] 回调处理失败: {callback.task_id}")
        raise HTTPException(status_code=400, detail="回调处理失败")

    # 获取任务信息
    task = await board.get_task(callback.task_id)

    # 更新追踪器
    if callback.agent_id:
        if callback.status == TaskStatus.COMPLETED:
            logger.info(f"[Gateway] 任务完成: {callback.task_id}, agent={callback.agent_id}")
            await tracker.complete_task(callback.agent_id, callback.result)
            await pool.release_agent(callback.agent_id, True)
            logger.info(f"[Gateway] Agent 已释放: {callback.agent_id}, success=True")
        elif callback.status == TaskStatus.FAILED:
            logger.warning(f"[Gateway] 任务失败: {callback.task_id}, agent={callback.agent_id}, error={callback.error}")
            await tracker.fail_task(callback.agent_id, callback.error or "未知错误")
            await pool.release_agent(callback.agent_id, False)
            logger.info(f"[Gateway] Agent 已释放: {callback.agent_id}, success=False")
        elif callback.status == TaskStatus.RUNNING:
            logger.info(
                f"[Gateway] 前台/长运行任务已上报 running: {callback.task_id}, agent={callback.agent_id}（不释放 Gateway 池位）"
            )
        elif callback.status == TaskStatus.RETRYING:
            logger.info(f"[Gateway] 任务重试中: {callback.task_id}, agent={callback.agent_id}（不释放池位）")
        else:
            await pool.release_agent(callback.agent_id, False)
            logger.info(f"[Gateway] Agent 已释放: {callback.agent_id}, success=False")

    # 压缩上下文
    if task and task.completed_at:
        context = compressor.compress(
            task_id=task.task_id,
            task_type=task.task_type,
            status=task.status,
            created_at=task.created_at,
            completed_at=task.completed_at,
            input_data={},
            output_data=callback.result,
            error=callback.error,
            subtask_graph={},
            dependents=[]
        )
        compressor.persist_to_markdown(context)

    logger.info(f"[Gateway] 回调处理成功: {callback.task_id}")
    return {
        "status": "ok",
        "message": f"任务 {callback.task_id} 回调处理成功"
    }


@router.get("/{task_id}/result")
async def get_task_result(task_id: str):
    """获取任务结果"""
    logger.info(f"[Gateway] 收到获取任务结果请求: {task_id}")
    board = get_task_board()
    task = await board.get_task(task_id)

    if not task or task.status != TaskStatus.COMPLETED or task.result is None:
        logger.warning(f"[Gateway] 任务结果不存在或任务未完成: {task_id}")
        raise HTTPException(status_code=404, detail=f"任务 {task_id} 结果不存在或任务未完成")

    logger.info(f"[Gateway] 返回任务结果: {task_id}")
    return {
        "status": "ok",
        "result": task.result
    }


