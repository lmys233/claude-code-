"""
启动 Agent 集群管理器
"""

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv

# 必须在任何 from config / from agent.* 之前加载 .env，
# 否则 config.py 里 dataclass 字段会在 import 时就用默认值。
env_path = Path(__file__).parent / ".env"
load_dotenv(env_path)

from core.console_encoding import configure_console_encoding, get_encoding_diagnostics
from agent.cluster_manager import AgentClusterManager, run_http_server
from config import config

configure_console_encoding()

print("[Cluster] 环境变量已加载")
print(f"[Cluster] 编码诊断: {get_encoding_diagnostics()}")
print(f"[Cluster] ANTHROPIC_AUTH_TOKEN: {'已设置' if os.getenv('ANTHROPIC_AUTH_TOKEN') else '未设置'}")
print(f"[Cluster] AGENT_RUNTIME: {config.agent_runtime}")
print(f"[Cluster] CLAUDE_CODE_COMMAND: {config.claude_code_command}")
print(f"[Cluster] AGENT_WORKSPACE_ROOT: {config.agent_workspace_root}")
print(f"[Cluster] GATEWAY_URL: {config.gateway_url}")
print(f"[Cluster] CLUSTER_URL: {config.cluster_url}")


async def main():
    api_key = os.getenv("ANTHROPIC_AUTH_TOKEN")
    if not api_key:
        print("[Cluster] 错误: 未找到 ANTHROPIC_AUTH_TOKEN 环境变量")
        print("[Cluster] 请在 .env 文件中设置或导出 ANTHROPIC_AUTH_TOKEN")
        return

    manager = AgentClusterManager(
        minmax_api_key=api_key,
        gateway_url=config.gateway_url,
        min_pool_size=config.core_pool_size,
        max_pool_size=config.max_pool_size,
        agent_idle_timeout=config.idle_timeout,
        task_timeout=config.task_timeout,
        heartbeat_interval=config.heartbeat_interval,
    )

    await manager.start()

    print("[Cluster] Agent Cluster 启动成功")
    print(f"[Cluster] Gateway: {manager.gateway_url}")
    print(f"[Cluster] Min/Max Agents: {manager.min_pool_size}/{manager.max_pool_size}")

    async def status_monitor():
        try:
            while True:
                status = await manager.get_status()
                print(f"\n=== Cluster Status ===")
                print(f"Healthy: {status['healthy']}")
                print(f"Total Agents: {status['total_agents']}")
                print(f"Idle: {status['idle_agents']}, Running: {status['running_agents']}")
                if not status["healthy"]:
                    print(f"Unhealthy Agents: {status['unhealthy_agents']}")
                await asyncio.sleep(30)
        except asyncio.CancelledError:
            pass

    try:
        await asyncio.gather(
            run_http_server(manager, host=config.cluster_host, port=config.cluster_port),
            status_monitor()
        )
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        await manager.stop()


if __name__ == "__main__":
    asyncio.run(main())
