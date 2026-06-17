"""
文件操作代理
统一处理所有 Agent 的文件操作请求，解决并发冲突
"""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .models import (
    FileOperation, FileOperationPlan, FileRequest,
    FileRequestType, FileResult, TaskStatus
)


@dataclass
class LockEntry:
    """锁条目"""
    owner_request_id: str
    owner_task_id: str
    owner_agent_id: str
    locked_at: float


class InboxQueue:
    """
    Agent 收件箱（内存队列）
    预留接口，可替换为 Redis 实现
    """

    def __init__(self):
        self._inbox: dict[str, list[dict]] = defaultdict(list)
        self._lock = asyncio.Lock()
        self._events: dict[str, asyncio.Event] = {}

    async def push(self, agent_id: str, message: dict):
        async with self._lock:
            self._inbox[agent_id].append(message)
            if agent_id in self._events:
                self._events[agent_id].set()

    async def pop(self, agent_id: str) -> Optional[dict]:
        async with self._lock:
            if self._inbox[agent_id]:
                return self._inbox[agent_id].pop(0)
            return None

    async def peek(self, agent_id: str, limit: int = 10) -> list[dict]:
        async with self._lock:
            return self._inbox[agent_id][-limit:]

    async def get_event(self, agent_id: str) -> asyncio.Event:
        if agent_id not in self._events:
            self._events[agent_id] = asyncio.Event()
        return self._events[agent_id]

    async def clear_event(self, agent_id: str):
        if agent_id in self._events:
            self._events[agent_id].clear()


class FileOperationProxy:
    """
    文件操作代理
    统一处理所有 Agent 的文件操作请求

    核心机制:
    1. 一次性获取所有需要的锁（文件锁 + 符号锁）
    2. 并发读 + 串行写
    3. 锁等待超时 + 死锁检测
    """

    def __init__(
        self,
        lock_timeout: float = 300.0,
        base_save_dir: str = "./file_registry"
    ):
        # 锁表
        self._file_locks: dict[str, LockEntry] = {}
        self._method_locks: dict[str, LockEntry] = {}  # path:symbol -> entry
        self._prop_locks: dict[str, LockEntry] = {}     # path:symbol -> entry

        # 队列
        self._read_queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._write_queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._wait_queue: list[FileRequest] = []

        # 信号量
        self._lock = asyncio.Lock()
        self._dispatcher_running = False

        # 配置
        self._lock_timeout = lock_timeout
        self._base_save_dir = str(Path(base_save_dir).resolve())

        # 任务结果存储
        self._results: dict[str, dict] = {}

        # 确保目录存在
        os.makedirs(self._base_save_dir, exist_ok=True)

    # ==================== Agent 调用接口 ====================

    async def submit_plan(self, plan: FileOperationPlan) -> list[FileResult]:
        """
        Agent 提交文件操作计划
        返回所有操作的结果
        """
        results = []

        for op in plan.operations:
            request_id = f"{plan.request_id}_{len(results)}"

            request = FileRequest(
                request_id=request_id,
                request_type=op.type,
                file_path=op.file_path,
                content=op.content or op.new_content,
                symbols=op.symbols,
                task_id=plan.task_id,
                agent_id=plan.agent_id,
                priority=plan.priority
            )

            result = await self._process_request(request)
            results.append(result)

        return results

    async def _process_request(self, request: FileRequest) -> FileResult:
        """处理单个文件请求"""
        try:
            request.file_path = self._resolve_safe_path(request.file_path)
        except Exception as e:
            return FileResult(
                status="error",
                file_path=request.file_path,
                request_id=request.request_id,
                error=str(e),
            )

        # 尝试获取所有锁
        locks_acquired = await self._try_acquire_all_locks(request)

        if not locks_acquired:
            # 进入等待队列
            return await self._wait_for_locks(request)

        try:
            # 执行操作
            return await self._execute_request(request)
        finally:
            await self._release_all_locks(request)

    async def _wait_for_locks(self, request: FileRequest) -> FileResult:
        """等待锁，带超时"""
        start_time = asyncio.get_event_loop().time()
        max_wait = self._lock_timeout

        while asyncio.get_event_loop().time() - start_time < max_wait:
            # 再尝试获取锁
            locks_acquired = await self._try_acquire_all_locks(request)
            if locks_acquired:
                try:
                    return await self._execute_request(request)
                finally:
                    await self._release_all_locks(request)

            # 等待一小段时间后重试
            await asyncio.sleep(1)

        # 超时，上报失败
        return FileResult(
            status="lock_timeout",
            file_path=request.file_path,
            request_id=request.request_id,
            error=f"等待文件锁超时 ({max_wait}s)"
        )

    # ==================== 锁管理 ====================

    async def _try_acquire_all_locks(self, request: FileRequest) -> bool:
        """一次性获取所有锁"""
        async with self._lock:
            needed_locks = []

            # 检查文件锁
            if request.file_path in self._file_locks:
                entry = self._file_locks[request.file_path]
                # 检查是否超时，可抢占
                elapsed = asyncio.get_event_loop().time() - entry.locked_at
                if elapsed < self._lock_timeout:
                    return False  # 锁被占用且未超时
                # 超时了，可以抢占
                del self._file_locks[request.file_path]

            needed_locks.append(request.file_path)

            # 检查符号锁
            for symbol in request.symbols:
                key = f"{request.file_path}:{symbol}"
                if key in self._method_locks or key in self._prop_locks:
                    entry = self._method_locks.get(key) or self._prop_locks.get(key)
                    elapsed = asyncio.get_event_loop().time() - entry.locked_at
                    if elapsed < self._lock_timeout:
                        return False
                    # 超时了，清理旧锁
                    self._method_locks.pop(key, None)
                    self._prop_locks.pop(key, None)
                needed_locks.append(key)

            # 全部可获取，开始锁定
            now = asyncio.get_event_loop().time()

            self._file_locks[request.file_path] = LockEntry(
                owner_request_id=request.request_id,
                owner_task_id=request.task_id,
                owner_agent_id=request.agent_id,
                locked_at=now
            )

            for symbol in request.symbols:
                key = f"{request.file_path}:{symbol}"
                self._method_locks[key] = LockEntry(
                    owner_request_id=request.request_id,
                    owner_task_id=request.task_id,
                    owner_agent_id=request.agent_id,
                    locked_at=now
                )

            return True

    async def _release_all_locks(self, request: FileRequest):
        """释放所有锁"""
        async with self._lock:
            if request.file_path in self._file_locks:
                entry = self._file_locks[request.file_path]
                if entry.owner_request_id == request.request_id:
                    del self._file_locks[request.file_path]

            for symbol in request.symbols:
                key = f"{request.file_path}:{symbol}"
                self._method_locks.pop(key, None)
                self._prop_locks.pop(key, None)

    # ==================== 操作执行 ====================

    async def _execute_request(self, request: FileRequest) -> FileResult:
        """执行文件操作"""
        try:
            if request.request_type == FileRequestType.READ:
                return await self._do_read(request)
            elif request.request_type == FileRequestType.WRITE:
                return await self._do_write(request)
            elif request.request_type == FileRequestType.MODIFY:
                return await self._do_modify(request)
            else:
                return FileResult(
                    status="error",
                    file_path=request.file_path,
                    request_id=request.request_id,
                    error=f"未知操作类型: {request.request_type}"
                )
        except Exception as e:
            return FileResult(
                status="error",
                file_path=request.file_path,
                request_id=request.request_id,
                error=str(e)
            )

    def _resolve_safe_path(self, file_path: str) -> str:
        """Constrain legacy file proxy operations to the configured registry root."""
        candidate = Path(file_path)
        if not candidate.is_absolute():
            candidate = Path(self._base_save_dir) / candidate
        resolved = candidate.resolve()
        base = Path(self._base_save_dir).resolve()
        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise ValueError(f"文件路径超出允许目录: {file_path}") from exc
        return str(resolved)

    async def _do_read(self, request: FileRequest) -> FileResult:
        """执行读操作"""
        try:
            with open(request.file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            return FileResult(
                status="success",
                file_path=request.file_path,
                content=content,
                request_id=request.request_id
            )
        except FileNotFoundError:
            return FileResult(
                status="file_not_found",
                file_path=request.file_path,
                request_id=request.request_id
            )

    async def _do_write(self, request: FileRequest) -> FileResult:
        """执行写操作"""
        if request.content is None:
            return FileResult(
                status="error",
                file_path=request.file_path,
                request_id=request.request_id,
                error="写操作需要提供 content"
            )

        # 确保目录存在
        os.makedirs(os.path.dirname(request.file_path), exist_ok=True)

        with open(request.file_path, 'w', encoding='utf-8') as f:
            f.write(request.content)

        content_hash = hashlib.md5(request.content.encode()).hexdigest()

        return FileResult(
            status="success",
            file_path=request.file_path,
            content_hash=content_hash,
            request_id=request.request_id
        )

    async def _do_modify(self, request: FileRequest) -> FileResult:
        """执行修改操作"""
        if request.content is None:
            return FileResult(
                status="error",
                file_path=request.file_path,
                request_id=request.request_id,
                error="修改操作需要提供 content"
            )

        # 先读取现有内容
        try:
            with open(request.file_path, 'r', encoding='utf-8') as f:
                original_content = f.read()
        except FileNotFoundError:
            return FileResult(
                status="file_not_found",
                file_path=request.file_path,
                request_id=request.request_id
            )

        # 写回修改后的内容
        with open(request.file_path, 'w', encoding='utf-8') as f:
            f.write(request.content)

        content_hash = hashlib.md5(request.content.encode()).hexdigest()

        return FileResult(
            status="success",
            file_path=request.file_path,
            content_hash=content_hash,
            request_id=request.request_id
        )

    # ==================== 查询接口 ====================

    async def get_lock_info(self, file_path: str) -> dict:
        """获取文件锁信息"""
        async with self._lock:
            if file_path in self._file_locks:
                entry = self._file_locks[file_path]
                return {
                    "locked": True,
                    "owner_task_id": entry.owner_task_id,
                    "owner_agent_id": entry.owner_agent_id,
                    "locked_at": entry.locked_at
                }
            return {"locked": False}

    async def get_all_locks(self) -> dict:
        """获取所有锁信息"""
        async with self._lock:
            return {
                "file_locks": {
                    k: {
                        "owner_task_id": v.owner_task_id,
                        "owner_agent_id": v.owner_agent_id
                    }
                    for k, v in self._file_locks.items()
                },
                "method_locks": {
                    k: {
                        "owner_task_id": v.owner_task_id,
                        "owner_agent_id": v.owner_agent_id
                    }
                    for k, v in self._method_locks.items()
                }
            }


# 全局单例
_proxy: Optional[FileOperationProxy] = None


def get_file_proxy() -> FileOperationProxy:
    """获取文件代理单例"""
    global _proxy
    if _proxy is None:
        _proxy = FileOperationProxy()
    return _proxy
