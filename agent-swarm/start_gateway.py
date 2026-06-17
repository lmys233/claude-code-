"""
启动 Gateway
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import uvicorn

from shared import config


def main():
    print(f"Gateway 启动: http://{config.GATEWAY_HOST}:{config.GATEWAY_PORT}")
    uvicorn.run(
        "gateway.main:app",
        host=config.GATEWAY_HOST,
        port=config.GATEWAY_PORT,
    )


if __name__ == "__main__":
    main()
