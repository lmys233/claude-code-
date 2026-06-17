"""
启动 Gateway
"""

from pathlib import Path

from dotenv import load_dotenv

# .env 必须在 import config / gateway.* 之前加载。
load_dotenv(Path(__file__).parent / ".env")

import uvicorn

from config import config
from core.console_encoding import configure_console_encoding


def main():
    configure_console_encoding()
    uvicorn.run(
        "gateway.main:app",
        host=config.gateway_host,
        port=config.gateway_port,
        reload=config.debug
    )


if __name__ == "__main__":
    main()
