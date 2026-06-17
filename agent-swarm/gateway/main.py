"""
Gateway 服务 — FastAPI 入口。
"""

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from shared import config
from gateway.routes.tasks import router as tasks_router

app = FastAPI(title="Agent Swarm Gateway", version="2.0.0")
app.include_router(tasks_router)


@app.middleware("http")
async def api_key_middleware(request: Request, call_next):
    """验证 X-API-Key 请求头。"""
    if request.method == "OPTIONS":
        return await call_next(request)

    # 允许无鉴权访问的路由
    public_paths = {"/docs", "/openapi.json", "/redoc"}
    if request.url.path in public_paths:
        return await call_next(request)

    api_key = request.headers.get("X-API-Key", "")
    if not api_key or api_key != config.GATEWAY_API_KEY:
        return JSONResponse(
            status_code=401,
            content={"success": False, "error": "无效或缺失 API Key"},
        )

    return await call_next(request)


def main():
    print(f"Gateway 启动: http://{config.GATEWAY_HOST}:{config.GATEWAY_PORT}")
    uvicorn.run(
        "gateway.main:app",
        host=config.GATEWAY_HOST,
        port=config.GATEWAY_PORT,
    )


if __name__ == "__main__":
    main()
