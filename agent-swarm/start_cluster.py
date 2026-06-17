"""
启动 Cluster 服务 + Agent 池
"""

import asyncio
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from cluster.main import main

if __name__ == "__main__":
    asyncio.run(main())
