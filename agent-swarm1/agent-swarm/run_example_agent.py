"""
示例 Agent 运行脚本
"""

import asyncio
import sys

from agent.base_agent import BaseAgent
from config import config


async def main():
    # 创建 Agent
    agent = BaseAgent(
        agent_id=f"agent_{sys.argv[1]}" if len(sys.argv) > 1 else "agent_1",
        gateway_url=config.agent_gateway_url
    )

    async with agent:
        # 示例：获取集群状态
        status = await agent.get_cluster_status()
        print(f"集群状态: {status}")

        # 示例：搜索任务
        tasks = await agent.search_tasks("用户")
        print(f"搜索结果: {tasks}")


if __name__ == "__main__":
    asyncio.run(main())
