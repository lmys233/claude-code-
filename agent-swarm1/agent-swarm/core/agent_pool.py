"""
Agent 池
池化管理 Agent，支持动态扩展/收缩
"""

import asyncio
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .models import AgentInfo, AgentPoolStatus, ClusterStatus, TaskStatus


@dataclass
class PooledAgent:
    """池化 Agent"""
    agent_id: str
    endpoint: str
    status: str = "idle"  # idle | busy | offline
    current_task_id: Optional[str] = None
    tasks_completed: int = 0
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_active: str = field(default_factory=lambda: datetime.now().isoformat())


class AgentPool:
    """
    Agent 池
    类似 Java ThreadPoolExecutor 的池化策略

    配置:
    - core_pool_size: 核心 Agent 数（常驻）
    - max_pool_size: 最大 Agent 数
    - expansion_ratio: 触发扩展的任务/Agent 比值
    - shrink_ratio: 触发收缩的比值
    - idle_timeout: 空闲回收时间(秒)
    """

    def __init__(
        self,
        core_pool_size: int = 3,
        max_pool_size: int = 6,
        expansion_ratio: float = 5.0,
        shrink_ratio: float = 0.5,
        idle_timeout: int = 600,
        max_tasks_per_agent: int = 10,
        queue_max_size: int = 100
    ):
        self.core_pool_size = core_pool_size
        self.max_pool_size = max_pool_size
        self.expansion_ratio = expansion_ratio
        self.shrink_ratio = shrink_ratio
        self.idle_timeout = idle_timeout
        self.max_tasks_per_agent = max_tasks_per_agent
        self.queue_max_size = queue_max_size

        # Agent 存储
        self._core_agents: list[PooledAgent] = []
        self._dynamic_agents: list[PooledAgent] = []
        self._all_agents: dict[str, PooledAgent] = {}

        # 等待队列 (task_id, priority, task_info)
        self._waiting_queue: deque = deque(maxlen=queue_max_size)

        # 锁
        self._lock = asyncio.Lock()

        # 初始化核心池
        for i in range(core_pool_size):
            agent = PooledAgent(
                agent_id=f"core-{i}",
                endpoint=f"http://localhost:{7001 + i}"
            )
            self._core_agents.append(agent)
            self._all_agents[agent.agent_id] = agent

    # ==================== 核心接口 ====================

    async def submit_task(self, task_id: str, task_info: dict, priority: int = 0) -> Optional[str]:
        """
        提交任务给池
        返回被分配的 agent_id，如果没有可用 Agent 则加入等待队列
        """
        async with self._lock:
            # 尝试获取空闲 Agent
            agent = await self._try_acquire_agent()

            if agent:
                await self._assign_task_to_agent(agent, task_id, task_info)
                return agent.agent_id

            # 检查队列是否已满
            if len(self._waiting_queue) >= self.queue_max_size:
                return None

            # 加入等待队列
            self._waiting_queue.append({
                "task_id": task_id,
                "task_info": task_info,
                "priority": priority,
                "queued_at": datetime.now().isoformat()
            })

            return None

    async def _try_acquire_agent(self) -> Optional[PooledAgent]:
        """尝试获取一个空闲 Agent"""
        # 1. 核心池有空闲
        for agent in self._core_agents:
            if agent.status == "idle":
                return agent

        # 2. 动态扩展（未达最大）
        total_agents = len(self._core_agents) + len(self._dynamic_agents)
        if total_agents < self.max_pool_size:
            new_agent = PooledAgent(
                agent_id=f"dynamic-{uuid.uuid4().hex[:8]}",
                endpoint=f"http://localhost:{9001 + len(self._dynamic_agents)}"
            )
            self._dynamic_agents.append(new_agent)
            self._all_agents[new_agent.agent_id] = new_agent
            return new_agent

        return None

    async def _assign_task_to_agent(self, agent: PooledAgent, task_id: str, task_info: dict):
        """分配任务给 Agent"""
        agent.status = "busy"
        agent.current_task_id = task_id
        agent.last_active = datetime.now().isoformat()
        agent.tasks_completed += 1

    async def release_agent(self, agent_id: str, success: bool = True):
        """
        释放 Agent 回池
        """
        async with self._lock:
            if agent_id not in self._all_agents:
                return

            agent = self._all_agents[agent_id]
            agent.status = "idle"
            agent.current_task_id = None
            agent.last_active = datetime.now().isoformat()

            # 尝试处理等待队列
            await self._process_waiting_queue()

            # 尝试收缩池
            await self._try_shrink()

    async def _process_waiting_queue(self):
        """处理等待队列"""
        while self._waiting_queue:
            agent = await self._try_acquire_agent()
            if not agent:
                break

            task = self._waiting_queue.popleft()
            await self._assign_task_to_agent(agent, task["task_id"], task["task_info"])

    async def _try_shrink(self):
        """尝试收缩池"""
        total_agents = len(self._core_agents) + len(self._dynamic_agents)
        if total_agents <= self.core_pool_size:
            return

        ratio = len(self._waiting_queue) / total_agents if total_agents > 0 else 0

        if ratio < self.shrink_ratio:
            # 移除一个动态空闲 Agent
            for agent in reversed(self._dynamic_agents):
                if agent.status == "idle":
                    self._dynamic_agents.remove(agent)
                    self._all_agents.pop(agent.agent_id, None)
                    break

    # ==================== 状态查询 ====================

    async def get_status(self) -> AgentPoolStatus:
        """获取池状态"""
        async with self._lock:
            total = len(self._all_agents)
            busy = sum(1 for a in self._all_agents.values() if a.status == "busy")

            return AgentPoolStatus(
                agent_count=total,
                busy_agents=busy,
                idle_agents=total - busy,
                queue_length=len(self._waiting_queue),
                max_pool_size=self.max_pool_size,
                core_pool_size=self.core_pool_size,
                expansion_threshold=self.expansion_ratio
            )

    async def get_cluster_status(self) -> ClusterStatus:
        """获取集群状态"""
        pool_status = await self.get_status()

        total_agents = pool_status.agent_count
        queue_len = pool_status.queue_length
        current_ratio = queue_len / total_agents if total_agents > 0 else 0

        return ClusterStatus(
            agent_pool=pool_status,
            queue_available=queue_len < self.queue_max_size,
            can_expand=total_agents < self.max_pool_size and current_ratio >= self.expansion_ratio,
            current_ratio=current_ratio
        )

    async def get_agent_info(self, agent_id: str) -> Optional[AgentInfo]:
        """获取 Agent 信息"""
        if agent_id not in self._all_agents:
            return None

        agent = self._all_agents[agent_id]
        return AgentInfo(
            agent_id=agent.agent_id,
            endpoint=agent.endpoint,
            status=agent.status,
            current_task_id=agent.current_task_id,
            tasks_completed=agent.tasks_completed
        )

    async def list_agents(self) -> list[AgentInfo]:
        """列出所有 Agent"""
        return [
            AgentInfo(
                agent_id=a.agent_id,
                endpoint=a.endpoint,
                status=a.status,
                current_task_id=a.current_task_id,
                tasks_completed=a.tasks_completed
            )
            for a in self._all_agents.values()
        ]

    async def list_idle_agents(self) -> list[str]:
        """列出空闲的 Agent"""
        return [
            a.agent_id for a in self._all_agents.values()
            if a.status == "idle"
        ]

    async def list_busy_agents(self) -> list[str]:
        """列出忙碌的 Agent"""
        return [
            a.agent_id for a in self._all_agents.values()
            if a.status == "busy"
        ]

    # ==================== 维护接口 ====================

    async def mark_agent_offline(self, agent_id: str):
        """标记 Agent 离线"""
        async with self._lock:
            if agent_id in self._all_agents:
                self._all_agents[agent_id].status = "offline"

    async def get_queue_length(self) -> int:
        """获取等待队列长度"""
        return len(self._waiting_queue)


# 全局单例
_pool: Optional[AgentPool] = None


def get_agent_pool() -> AgentPool:
    """获取 Agent 池单例"""
    global _pool
    if _pool is None:
        _pool = AgentPool()
    return _pool
