"""
Gateway 服务 — Pydantic v2 数据模型。
"""

from typing import Optional

from pydantic import BaseModel, Field


class SubTaskItem(BaseModel):
    task_id: str
    description: str
    task_type: str = "implementation"
    depends_on: list[str] = Field(default_factory=list)
    reviewer_agent_id: str = ""
    acceptor: str = "requester"
    input_schema: dict = Field(default_factory=dict)
    output_schema: dict = Field(default_factory=dict)
    max_retries: int = 3
    timeout: int = 600


class CreatePlanRequest(BaseModel):
    requirement: str
    subtasks: list[SubTaskItem]
    workspace_root: str
    plan_id: str = ""


class CreatePlanResponse(BaseModel):
    success: bool = True
    plan_id: str = ""
    plan_md_path: str = ""


class SubmitPlanResponse(BaseModel):
    success: bool = True
    plan_id: str = ""
    message: str = ""


class PlanStatusResponse(BaseModel):
    success: bool = True
    plan_id: str = ""
    total_tasks: int = 0
    completed_tasks: int = 0
    tasks: list[dict] = Field(default_factory=list)
    agents: list[dict] = Field(default_factory=list)


class ClusterStatusResponse(BaseModel):
    success: bool = True
    pool_size: int = 0
    agents: list[dict] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    success: bool = False
    error: str = ""
