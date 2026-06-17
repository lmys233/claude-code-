"""
Local smoke check for the Gateway task lifecycle.

Run after starting Gateway:
    python smoke_lifecycle.py
"""

import asyncio
import os

import httpx


async def main():
    gateway_url = os.getenv("GATEWAY_URL", "http://localhost:8000").rstrip("/")
    task_id = os.getenv("SMOKE_TASK_ID", "smoke_task_001")

    async with httpx.AsyncClient(timeout=30) as client:
        create_response = await client.post(
            f"{gateway_url}/api/v1/tasks",
            json={
                "description": "smoke lifecycle check",
                "subtasks": [
                    {
                        "task_id": task_id,
                        "description": "Verify callback updates Gateway state",
                        "task_type": "test",
                        "acceptor": "requester",
                    }
                ],
            },
        )
        create_response.raise_for_status()

        callback_response = await client.post(
            f"{gateway_url}/api/v1/tasks/{task_id}/callback",
            json={
                "task_id": task_id,
                "status": "completed",
                "result": {"response": "smoke ok"},
                "agent_id": "smoke-agent",
            },
        )
        callback_response.raise_for_status()

        task_response = await client.get(f"{gateway_url}/api/v1/tasks/{task_id}")
        task_response.raise_for_status()
        task = task_response.json()["task"]

    if task["status"] != "completed":
        raise SystemExit(f"Expected completed task, got {task['status']}")

    print(f"Smoke lifecycle passed for {task_id}")


if __name__ == "__main__":
    asyncio.run(main())
