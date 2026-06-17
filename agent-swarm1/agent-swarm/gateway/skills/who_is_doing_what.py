"""
WhoIsDoingWhat Skill
渐进式披露 Agent-任务映射信息
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.agent_task_tracker import get_agent_tracker
from core.models import SkillResponse

router = APIRouter(prefix="/api/v1/skills/who-is-doing-what", tags=["skills"])


class SkillRequest(BaseModel):
    """Skill 操作请求"""
    operation: str
    params: dict = {}


@router.post("", response_model=dict)
async def handle_skill(request: SkillRequest):
    """
    处理 Skill 请求

    支持的操作:
    - list_running: 列出所有运行中的任务
    - search_by_keyword: 按关键词搜索任务
    - get_task_info: 获取任务详情
    - get_agent_task: 获取 Agent 的任务
    """
    tracker = get_agent_tracker()
    result = await tracker.skill_handle(request.operation, request.params)

    return result


@router.get("/running")
async def list_running():
    """列出所有运行中的任务"""
    tracker = get_agent_tracker()
    return await tracker.skill_list_running()


@router.get("/search")
async def search(keyword: str):
    """按关键词搜索任务"""
    tracker = get_agent_tracker()
    return await tracker.skill_search(keyword)


@router.get("/task/{task_id}")
async def get_task_info(task_id: str):
    """获取任务详情"""
    tracker = get_agent_tracker()
    return await tracker.skill_get_task_info(task_id)


@router.get("/agent/{agent_id}")
async def get_agent_task(agent_id: str):
    """获取 Agent 的任务"""
    tracker = get_agent_tracker()
    return await tracker.skill_get_agent_task(agent_id)
