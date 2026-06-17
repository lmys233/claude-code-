"""
核心数据模型定义
所有模块共享的 Pydantic 模型
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field


# ==================== 枚举定义 ====================

class TaskStatus(str, Enum):
    """任务状态"""
    PENDING = "pending"        # 待下发
    DISPATCHED = "dispatched"  # 已下发
    RUNNING = "running"        # 执行中
    COMPLETED = "completed"    # 已完成
    FAILED = "failed"         # 失败
    RETRYING = "retrying"     # 重试中


class FileRequestType(str, Enum):
    """文件操作类型"""
    READ = "read"
    WRITE = "write"
    MODIFY = "modify"


class MessageType(str, Enum):
    """消息类型"""
    REQUEST = "request"
    RESPONSE = "response"
    BROADCAST = "broadcast"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"


# ==================== 任务模型 ====================

class SubTask(BaseModel):
    """子任务定义"""
    task_id: str = Field(..., description="任务ID")
    description: str = Field(..., description="任务描述")
    task_type: str = Field(default="generic", description="任务类型")
    depends_on: list[str] = Field(default_factory=list, description="依赖的任务ID列表")
    reviewer_agent_id: Optional[str] = Field(None, description="负责复核该任务的Agent ID")
    acceptor: Optional[str] = Field(None, description="负责验收该任务的人或角色")
    input_schema: dict[str, Any] = Field(default_factory=dict, description="输入schema")
    output_schema: dict[str, Any] = Field(default_factory=dict, description="输出schema")
    max_retries: int = Field(default=3, description="最大重试次数")
    timeout: int = Field(default=600, description="超时时间(秒)")


class TaskCreateRequest(BaseModel):
    """任务创建请求"""
    description: str = Field(..., description="任务描述")
    subtasks: list[SubTask] = Field(default_factory=list, description="子任务列表")
    callback_url: Optional[str] = Field(None, description="回调URL")


class TaskInfo(BaseModel):
    """任务信息"""
    task_id: str
    description: str
    task_type: str = "generic"
    status: TaskStatus = TaskStatus.PENDING
    depends_on: list[str] = Field(default_factory=list)
    reviewer_agent_id: Optional[str] = None
    acceptor: Optional[str] = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    dispatched_at: Optional[str] = None
    completed_at: Optional[str] = None
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    retry_count: int = 0


class TaskCallbackRequest(BaseModel):
    """任务回调请求"""
    task_id: str
    status: TaskStatus
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    agent_id: Optional[str] = None


# ==================== 文件操作模型 ====================

class FileOperation(BaseModel):
    """文件操作定义"""
    type: FileRequestType = Field(..., description="操作类型")
    file_path: str = Field(..., description="文件路径")
    content: Optional[str] = Field(None, description="文件内容(写操作时)")
    symbols: list[str] = Field(
        default_factory=list,
        description="要锁的方法/属性列表, 格式: 'ClassName.method_name' 或 'ClassName.property_name'"
    )
    new_content: Optional[str] = Field(None, description="修改后的内容(modify操作时)")


class FileOperationPlan(BaseModel):
    """Agent 预声明的文件操作计划"""
    request_id: str = Field(..., description="请求ID")
    task_id: str = Field(..., description="任务ID")
    agent_id: str = Field(..., description="Agent ID")
    operations: list[FileOperation] = Field(..., description="操作列表")
    priority: int = Field(default=0, description="优先级")


class FileRequest(BaseModel):
    """单个文件操作请求"""
    request_id: str
    request_type: FileRequestType
    file_path: str
    content: Optional[str] = None
    symbols: list[str] = Field(default_factory=list)
    task_id: str
    agent_id: str
    priority: int = 0


class FileResult(BaseModel):
    """文件操作结果"""
    status: str  # success | error | file_not_found | lock_timeout
    file_path: Optional[str] = None
    content: Optional[str] = None
    content_hash: Optional[str] = None
    error: Optional[str] = None
    request_id: str


# ==================== Agent 模型 ====================

class AgentInfo(BaseModel):
    """Agent 信息"""
    agent_id: str
    endpoint: str
    status: str = "idle"  # idle | busy | offline
    current_task_id: Optional[str] = None
    tasks_completed: int = 0


class AgentPoolStatus(BaseModel):
    """Agent 池状态"""
    agent_count: int
    busy_agents: int
    idle_agents: int
    queue_length: int
    max_pool_size: int
    core_pool_size: int
    expansion_threshold: float  # 触发扩展的任务/agent比值


class ClusterStatus(BaseModel):
    """集群状态"""
    agent_pool: AgentPoolStatus
    queue_available: bool
    can_expand: bool
    current_ratio: float  # 任务数/agent数


# ==================== 消息模型 ====================

class AgentMessage(BaseModel):
    """Agent 间消息"""
    from_agent: str
    to_agent: str
    content: dict[str, Any]
    message_type: MessageType
    task_id: Optional[str] = None
    reply_to: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())


# ==================== 上下文压缩模型 ====================

class CompressedContext(BaseModel):
    """压缩后的任务上下文"""
    task_id: str
    task_type: str
    status: TaskStatus
    created_at: str
    completed_at: Optional[str] = None
    duration: Optional[float] = None
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    error_record: Optional[dict[str, Any]] = None
    subtask_graph: dict[str, list[str]] = Field(default_factory=dict)
    dependents: list[str] = Field(default_factory=list)


# ==================== 死信模型 ====================

class DeadLetter(BaseModel):
    """死信任务"""
    task_id: str
    block_id: str
    original_task_type: str
    error_summary: str
    failed_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    context_file: str
    retry_count: int
    suggestion: str = "TASK_DESIGN_ISSUE"


# ==================== Skill 响应模型 ====================

class SkillResponse(BaseModel):
    """Skill 操作响应"""
    operation: str
    success: bool
    data: Any = None
    message: str
