"""
FastAPI Skill Gateway
主入口
"""

import logging
import sys
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from core.console_encoding import configure_console_encoding, get_encoding_diagnostics
from gateway.routes import tasks, files, cluster
from gateway.skills import who_is_doing_what, test_module

configure_console_encoding()

# 配置中文日志格式
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[logging.StreamHandler(sys.stdout)]
)

logger = logging.getLogger("gateway")

app = FastAPI(
    title="Agent Swarm Gateway",
    description="Multi-Agent Task Orchestration System - Skill Gateway",
    version="0.1.0"
)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(tasks.router)
app.include_router(files.router)
app.include_router(cluster.router)
app.include_router(who_is_doing_what.router)
app.include_router(test_module.router)

logger.info("=" * 50)
logger.info("[Gateway] Agent Swarm Gateway 启动中...")
logger.info("[Gateway] 注册路由: /api/v1/tasks")
logger.info("[Gateway] 注册路由: /api/v1/cluster")
logger.info("[Gateway] 注册路由: /api/v1/files")
logger.info("[Gateway] 注册路由: /api/v1/skills")
logger.info(f"[Gateway] 编码诊断: {get_encoding_diagnostics()}")
logger.info("=" * 50)


@app.get("/")
async def root():
    """根路径"""
    return {
        "service": "Agent Swarm Gateway",
        "version": "0.1.0",
        "status": "running"
    }


@app.get("/health")
async def health():
    """健康检查"""
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn
    logger.info("[Gateway] 启动 Uvicorn 服务器 :8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
