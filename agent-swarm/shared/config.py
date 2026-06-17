"""
全局配置 — 从 .env 读取，提供模块级常量。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")

GATEWAY_HOST = os.getenv("GATEWAY_HOST", "127.0.0.1")
GATEWAY_PORT = int(os.getenv("GATEWAY_PORT", "8000"))
CLUSTER_HOST = os.getenv("CLUSTER_HOST", "127.0.0.1")
CLUSTER_PORT = int(os.getenv("CLUSTER_PORT", "9000"))
AGENT_POOL_SIZE = int(os.getenv("AGENT_POOL_SIZE", "3"))
CLAUDE_CODE_COMMAND = os.getenv("CLAUDE_CODE_COMMAND", "claude")
GATEWAY_API_KEY = os.getenv("GATEWAY_API_KEY", "")
if not GATEWAY_API_KEY:
    raise RuntimeError("GATEWAY_API_KEY 未设置！请在 .env 文件中配置 GATEWAY_API_KEY")
AGENT_WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE_ROOT", str(PROJECT_ROOT))

# -- 任务状态常量（plan.md 使用中文，代码用此常量引用） --
TASK_PENDING = "待执行"
TASK_RUNNING = "执行中"
TASK_COMPLETED = "已完成"
TASK_FAILED = "失败"

# -- Agent 进程状态 --
AGENT_RUNNING = "running"
AGENT_DEAD_PREFIX = "exited"
