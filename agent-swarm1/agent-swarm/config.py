"""
配置文件
"""

import os
from dataclasses import dataclass


@dataclass
class Config:
    """系统配置"""

    # Gateway 配置
    gateway_host: str = os.getenv("GATEWAY_HOST", "0.0.0.0")
    gateway_port: int = int(os.getenv("GATEWAY_PORT", "8000"))
    gateway_url: str = os.getenv("GATEWAY_URL", f"http://localhost:{gateway_port}")

    # Cluster HTTP 配置
    cluster_host: str = os.getenv("CLUSTER_HOST", "127.0.0.1")
    cluster_port: int = int(os.getenv("CLUSTER_PORT", "9000"))
    cluster_url: str = os.getenv("CLUSTER_URL", f"http://{cluster_host}:{cluster_port}")

    # Agent 池配置（初版设计：固定 3；可通过环境变量覆盖）
    core_pool_size: int = int(os.getenv("MIN_POOL_SIZE", os.getenv("CORE_POOL_SIZE", "3")))
    max_pool_size: int = int(os.getenv("MAX_POOL_SIZE", "3"))
    expansion_ratio: float = float(os.getenv("EXPANSION_RATIO", "5.0"))
    shrink_ratio: float = float(os.getenv("SHRINK_RATIO", "0.5"))
    idle_timeout: int = int(os.getenv("AGENT_IDLE_TIMEOUT", os.getenv("IDLE_TIMEOUT", "300")))
    task_timeout: int = int(os.getenv("TASK_TIMEOUT", "600"))
    heartbeat_interval: int = int(os.getenv("HEARTBEAT_INTERVAL", "30"))
    max_tasks_per_agent: int = int(os.getenv("MAX_TASKS_PER_AGENT", "10"))
    queue_max_size: int = int(os.getenv("QUEUE_MAX_SIZE", "100"))

    # 文件操作代理配置
    file_lock_timeout: float = float(os.getenv("FILE_LOCK_TIMEOUT", "300.0"))
    file_registry_path: str = os.getenv("FILE_REGISTRY_PATH", "./file_registry")
    task_contexts_path: str = os.getenv("TASK_CONTEXTS_PATH", "./task_contexts")

    # Agent 配置
    agent_gateway_url: str = os.getenv("AGENT_GATEWAY_URL", "http://localhost:8000")
    agent_start_port: int = int(os.getenv("AGENT_START_PORT", "7001"))
    agent_runtime: str = os.getenv("AGENT_RUNTIME", "claude_code")
    claude_code_command: str = os.getenv("CLAUDE_CODE_COMMAND", "claude")
    claude_code_args: str = os.getenv("CLAUDE_CODE_ARGS", "")
    agent_workspace_root: str = os.getenv("AGENT_WORKSPACE_ROOT", "./generated_workspaces")
    agent_context_root: str = os.getenv("AGENT_CONTEXT_ROOT", "./agent_context")
    agent_context_heartbeat_interval: float = float(os.getenv("AGENT_CONTEXT_HEARTBEAT_INTERVAL", "20"))
    agent_max_concurrency: int = int(os.getenv("AGENT_MAX_CONCURRENCY", os.getenv("MIN_POOL_SIZE", "3")))
    agent_task_timeout: int = int(os.getenv("AGENT_TASK_TIMEOUT", os.getenv("TASK_TIMEOUT", "1800")))

    # 运行模式
    debug: bool = os.getenv("DEBUG", "false").lower() == "true"


# 全局配置实例
config = Config()
