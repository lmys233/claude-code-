"""
Cluster Routes - 集群状态路由
"""

import logging
import os
from fastapi import APIRouter, HTTPException
import httpx

from config import config
from core.agent_pool import get_agent_pool
from core.models import ClusterStatus

logger = logging.getLogger("gateway.cluster")
router = APIRouter(prefix="/api/v1/cluster", tags=["cluster"])


def get_cluster_url() -> str:
    """Return the current Cluster Manager URL, allowing tests/env overrides."""
    return os.getenv("CLUSTER_URL", config.cluster_url).rstrip("/")


@router.get("/status", response_model=dict)
async def get_cluster_status():
    """
    获取集群状态
    用于判断是否可以下发新任务
    """
    logger.info("[Gateway] 收到集群状态查询请求")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{get_cluster_url()}/status")
            response.raise_for_status()
            cluster_status = response.json()
        logger.info(
            f"[Gateway] Cluster Manager 状态: total={cluster_status.get('total_agents')}, "
            f"idle={cluster_status.get('idle_agents')}, running={cluster_status.get('running_agents')}"
        )
        return {
            "status": "ok",
            "cluster": cluster_status,
            "source": "cluster_manager",
        }
    except Exception as e:
        logger.warning(f"[Gateway] 获取 Cluster Manager 状态失败，回退到本地池状态: {e}")

    pool = get_agent_pool()
    status = await pool.get_cluster_status()

    logger.info(f"[Gateway] 集群状态: agent_count={status.agent_pool.agent_count}, "
                f"idle={status.agent_pool.idle_agents}, busy={status.agent_pool.busy_agents}, "
                f"queue={status.agent_pool.queue_length}")
    return {
        "status": "ok",
        "agent_pool": status.agent_pool.model_dump(),
        "queue_available": status.queue_available,
        "can_expand": status.can_expand,
        "current_ratio": status.current_ratio,
        "source": "gateway_local_pool",
    }


@router.get("/agents")
async def list_agents():
    """列出所有 Agent"""
    logger.info("[Gateway] 收到列出所有 Agent 请求")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{get_cluster_url()}/status")
            response.raise_for_status()
            cluster_status = response.json()
        agents = cluster_status.get("agents", [])
        return {
            "status": "ok",
            "count": len(agents),
            "agents": agents,
            "source": "cluster_manager",
        }
    except Exception as e:
        logger.warning(f"[Gateway] 获取 Cluster Agent 列表失败，回退到本地池: {e}")

    pool = get_agent_pool()
    agents = await pool.list_agents()

    logger.info(f"[Gateway] Agent 列表，共 {len(agents)} 个")
    return {
        "status": "ok",
        "count": len(agents),
        "agents": [a.model_dump() for a in agents]
    }


@router.get("/agents/idle")
async def list_idle_agents():
    """列出空闲的 Agent"""
    logger.info("[Gateway] 收到列出空闲 Agent 请求")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{get_cluster_url()}/agents/idle")
            response.raise_for_status()
            data = response.json()
        data["source"] = "cluster_manager"
        return data
    except Exception as e:
        logger.warning(f"[Gateway] 获取 Cluster 空闲 Agent 失败，回退到本地池: {e}")

    pool = get_agent_pool()
    agent_ids = await pool.list_idle_agents()

    logger.info(f"[Gateway] 空闲 Agent 列表: {agent_ids}")
    return {
        "status": "ok",
        "count": len(agent_ids),
        "agents": agent_ids
    }


@router.get("/queue/length")
async def get_queue_length():
    """获取等待队列长度"""
    logger.info("[Gateway] 收到队列长度查询请求")
    pool = get_agent_pool()
    length = await pool.get_queue_length()

    logger.info(f"[Gateway] 队列长度: {length}/{pool.queue_max_size}")
    return {
        "status": "ok",
        "queue_length": length,
        "max_queue_size": pool.queue_max_size,
        "available": length < pool.queue_max_size
    }


@router.post("/agents/{agent_id}/offline")
async def mark_agent_offline(agent_id: str):
    """标记 Agent 离线"""
    logger.info(f"[Gateway] 收到标记 Agent 离线请求: {agent_id}")
    pool = get_agent_pool()
    await pool.mark_agent_offline(agent_id)

    logger.info(f"[Gateway] Agent 已标记为离线: {agent_id}")
    return {
        "status": "ok",
        "message": f"Agent {agent_id} 已标记为离线"
    }
