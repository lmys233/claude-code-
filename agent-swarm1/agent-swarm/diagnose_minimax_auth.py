"""
Diagnose MiniMax Anthropic-compatible authentication without printing secrets.

Tries several auth header variants and both Anthropic / OpenAI endpoints to
identify which form the current API key actually accepts.

Run from agent-swarm:
    python diagnose_minimax_auth.py
"""

import asyncio
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv


def mask_secret(value: str | None) -> str:
    if not value:
        return "UNSET"
    return f"SET(len={len(value)}, head={value[:6]}, tail={value[-4:]})"


def get_api_key() -> str | None:
    return (
        os.getenv("MINIMAX_API_KEY")
        or os.getenv("ANTHROPIC_API_KEY")
        or os.getenv("ANTHROPIC_AUTH_TOKEN")
    )


def get_base_url() -> str:
    return (os.getenv("ANTHROPIC_BASE_URL") or "https://api.minimaxi.com/anthropic").rstrip("/")


def get_model() -> str:
    return (
        os.getenv("ANTHROPIC_SMALL_FAST_MODEL")
        or os.getenv("ANTHROPIC_DEFAULT_SONNET_MODEL")
        or "MiniMax-M2.7-highspeed"
    )


CLAUDE_CLI_UA = "claude-cli/1.0.119 (external, cli)"


async def try_anthropic(label: str, headers: dict, base_url: str, model: str):
    url = f"{base_url}/v1/messages"
    payload = {
        "model": model,
        "max_tokens": 16,
        "messages": [{"role": "user", "content": [{"type": "text", "text": "Hi"}]}],
        "temperature": 1.0,
    }
    print(f"\n[{label}]")
    print(f"  POST {url}")
    print(f"  headers: {sorted(headers.keys())}")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(url, headers=headers, json=payload)
        print(f"  status: {r.status_code}")
        print(f"  body  : {r.text[:280]}")
    except Exception as exc:
        print(f"  transport error: {type(exc).__name__}: {exc}")


async def try_openai(label: str, base_url: str, key: str, model: str):
    url = "https://api.minimaxi.com/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Hi"}],
        "max_tokens": 16,
    }
    print(f"\n[{label}]")
    print(f"  POST {url}")
    print(f"  headers: {sorted(headers.keys())}")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(url, headers=headers, json=payload)
        print(f"  status: {r.status_code}")
        print(f"  body  : {r.text[:280]}")
    except Exception as exc:
        print(f"  transport error: {type(exc).__name__}: {exc}")


async def main():
    load_dotenv(Path(__file__).parent / ".env")

    key = get_api_key()
    base_url = get_base_url()
    model = get_model()

    print("MiniMax auth diagnostics")
    print(f"  MINIMAX_API_KEY     : {mask_secret(os.getenv('MINIMAX_API_KEY'))}")
    print(f"  ANTHROPIC_API_KEY   : {mask_secret(os.getenv('ANTHROPIC_API_KEY'))}")
    print(f"  ANTHROPIC_AUTH_TOKEN: {mask_secret(os.getenv('ANTHROPIC_AUTH_TOKEN'))}")
    print(f"  base_url            : {base_url}")
    print(f"  model               : {model}")

    if not key:
        print("No key configured, abort.")
        return

    common = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "anthropic-version": "2023-06-01",
        "User-Agent": CLAUDE_CLI_UA,
        "x-app": "cli",
    }

    # 1) Bearer + x-api-key + claude-cli UA
    await try_anthropic(
        "1) Anthropic | Bearer + x-api-key + claude-cli UA",
        {**common, "Authorization": f"Bearer {key}", "x-api-key": key},
        base_url,
        model,
    )

    # 2) Authorization 只放裸 key（无 Bearer）
    await try_anthropic(
        "2) Anthropic | Authorization=<raw key> (no Bearer)",
        {**common, "Authorization": key},
        base_url,
        model,
    )

    # 3) 只放 x-api-key
    await try_anthropic(
        "3) Anthropic | only x-api-key",
        {**common, "x-api-key": key},
        base_url,
        model,
    )

    # 4) Bearer，普通 httpx UA（不伪装 Claude Code）
    await try_anthropic(
        "4) Anthropic | Bearer + default httpx UA",
        {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "anthropic-version": "2023-06-01",
            "Authorization": f"Bearer {key}",
            "x-api-key": key,
        },
        base_url,
        model,
    )

    # 5) OpenAI 兼容端点用同一把 key
    await try_openai(
        "5) OpenAI compat | api.minimaxi.com/v1/chat/completions",
        base_url,
        key,
        model,
    )


if __name__ == "__main__":
    asyncio.run(main())
