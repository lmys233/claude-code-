"""
File Routes - 文件操作路由
"""

import logging
from fastapi import APIRouter, Depends, HTTPException

from gateway.auth import require_gateway_api_key
from core.models import FileOperationPlan, FileResult
from core.file_operation_proxy import get_file_proxy

logger = logging.getLogger("gateway.files")
router = APIRouter(prefix="/api/v1/files", tags=["files"])


@router.post("/submit-plan", response_model=dict, dependencies=[Depends(require_gateway_api_key)])
async def submit_file_plan(plan: FileOperationPlan):
    """
    提交文件操作计划
    Agent 一次性提交所有需要的文件操作
    """
    logger.info(f"[Gateway] 收到文件操作计划，包含 {len(plan.operations)} 个操作")

    proxy = get_file_proxy()
    results = await proxy.submit_plan(plan)

    # 检查是否有失败的操作
    failed = [r for r in results if r.status not in ["success", "file_not_found"]]
    if failed:
        logger.warning(f"[Gateway] 文件操作部分失败: {len(failed)} 个失败，{len(results) - len(failed)} 个成功")
        return {
            "status": "partial",
            "message": f"{len(failed)} 个操作失败",
            "results": [r.model_dump() for r in results]
        }

    logger.info(f"[Gateway] 文件操作全部成功: {len(results)} 个操作")
    return {
        "status": "ok",
        "message": f"成功执行 {len(results)} 个操作",
        "results": [r.model_dump() for r in results]
    }


@router.get("/lock/{file_path:path}")
async def get_lock_info(file_path: str):
    """获取文件锁信息"""
    logger.info(f"[Gateway] 查询文件锁: {file_path}")
    proxy = get_file_proxy()
    lock_info = await proxy.get_lock_info(file_path)

    return {
        "status": "ok",
        "file_path": file_path,
        "lock_info": lock_info
    }


@router.get("/locks")
async def get_all_locks():
    """获取所有锁信息"""
    logger.info("[Gateway] 查询所有文件锁")
    proxy = get_file_proxy()
    locks = await proxy.get_all_locks()

    logger.info(f"[Gateway] 当前锁数量: {len(locks)}")
    return {
        "status": "ok",
        "locks": locks
    }
