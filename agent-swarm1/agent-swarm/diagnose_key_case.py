"""
Quick check: try the chat-history version of the key (lowercase 'f' at position 62)
to see if it's the .env that has a typo.

Does NOT modify .env, just runs in-memory.
"""

import asyncio

import httpx

BASE_URL = "https://api.minimaxi.com/anthropic"
MODEL = "MiniMax-M2.7-highspeed"

# 字符 62 处大小写对比，其他完全一致
KEY_LOWER_F = (
    "sk-cp-Ncdvm3Gk1Mq-6DGImgM_AC-dqhrgP3RBbrLoSKxoIkyWOSeqkxo-"
    "nE9kVfs6jDY03rkxUdbTuFzTChaw9j8PkSkq7AlrT3nw9B7dw39T9SGBlVCET-EWMNI"
)
KEY_UPPER_F = (
    "sk-cp-Ncdvm3Gk1Mq-6DGImgM_AC-dqhrgP3RBbrLoSKxoIkyWOSeqkxo-"
    "nE9kVFs6jDY03rkxUdbTuFzTChaw9j8PkSkq7AlrT3nw9B7dw39T9SGBlVCET-EWMNI"
)


async def hit(label: str, key: str):
    url = f"{BASE_URL}/v1/messages"
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {key}",
        "anthropic-version": "2023-06-01",
        "User-Agent": "claude-cli/1.0.119 (external, cli)",
        "x-app": "cli",
    }
    payload = {
        "model": MODEL,
        "max_tokens": 16,
        "messages": [{"role": "user", "content": [{"type": "text", "text": "Hi"}]}],
        "temperature": 1.0,
    }
    print(f"\n[{label}] tail={key[-4:]} char62={key[61]!r}")
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(url, headers=headers, json=payload)
    print(f"  status: {r.status_code}")
    print(f"  body  : {r.text[:240]}")


async def main():
    await hit("KEY with lowercase f (from chat history)", KEY_LOWER_F)
    await hit("KEY with uppercase F (from .env file)   ", KEY_UPPER_F)


if __name__ == "__main__":
    asyncio.run(main())
