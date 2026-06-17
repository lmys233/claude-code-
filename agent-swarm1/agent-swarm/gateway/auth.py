"""
Optional Gateway API key guard.

When GATEWAY_API_KEY is configured, mutating routes must include
Authorization: Bearer <token>. Leaving it unset keeps local tests and
single-user development frictionless.
"""

import os

from fastapi import Header, HTTPException


async def require_gateway_api_key(authorization: str | None = Header(default=None)):
    expected = os.getenv("GATEWAY_API_KEY")
    if not expected:
        return

    if authorization != f"Bearer {expected}":
        raise HTTPException(status_code=401, detail="Invalid gateway API key")


def gateway_auth_headers() -> dict[str, str]:
    token = os.getenv("GATEWAY_API_KEY")
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}
