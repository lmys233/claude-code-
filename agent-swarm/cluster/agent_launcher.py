"""
代理启动器 — subprocess.Popen 启动 Claude Code Agent 终端。
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from shared import config

BOOTSTRAP_PROMPT = """你是 Agent Swarm 中的 {agent_id}。你的工作区是 {workspace_root}。

## 你的工作流程

1. 扫描 {workspace_root}/agent-swarm/ 下所有 plan.md，找到有任务分配给 {agent_id} 的计划
2. 打开相应 plan.md，严格遵守「## system」中的所有规则
3. 在「## 任务」表格中查找「分配给」={agent_id} 且「状态」=「待执行」的任务
4. 选择一个任务开始执行（多轮编码、测试、调试）
5. 产出写入对应 plan 下的 outputs/<task_id>/ 目录
6. 任务实际完成后方可将 plan.md 中该任务状态更新为「已完成」，填写产出路径和完成时间
7. 如遇到不可恢复错误，将状态标记为「失败」并写明 error 信息
8. 重复步骤 1-7
9. 如果长时间没有待执行任务，回复 "agent {agent_id} 空闲，等待新任务"

## 严肃规则

- 禁止在未完成任务时标记「已完成」
- 误标视为严重协议违反
- 仅允许执行已分配给你的 task_id；禁止执行未分配任务
- 所有读写、bash、依赖安装必须限制在 WorkspaceRoot 内
- 遇到无法解决的错误，将状态标记为「失败」并写明 error 信息；禁止虚报完成
"""


class AgentLauncher:
    """负责启动、终止、重启 Claude Code Agent 终端进程。"""

    def __init__(self):
        self._processes: dict[str, subprocess.Popen] = {}
        self._agent_ids: list[str] = []

    def _write_agent_prompt(self, agent_id: str, workspace_root: str) -> Path:
        """将 bootstrap prompt 写入 ~/.claude/agents/，Claude Code 启动时自动加载。"""
        agents_dir = Path.home() / ".claude" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)

        prompt = BOOTSTRAP_PROMPT.format(
            agent_id=agent_id,
            workspace_root=workspace_root,
        )

        agent_file = agents_dir / f"agent-swarm-{agent_id}.md"
        agent_file.write_text(prompt, encoding="utf-8")
        return agent_file

    def launch_agent(
        self,
        agent_id: str,
        workspace_root: str | None = None,
    ) -> subprocess.Popen:
        """启动一个 Claude Code Agent 终端进程。

        Args:
            agent_id: 代理标识（如 agent-1）。
            workspace_root: 工作区根目录，默认从 config 读取。

        Returns:
            subprocess.Popen: 启动的进程对象。
        """
        ws = workspace_root or config.AGENT_WORKSPACE_ROOT

        # 注入 bootstrap prompt
        self._write_agent_prompt(agent_id, ws)

        claude_cmd = config.CLAUDE_CODE_COMMAND

        if sys.platform == "win32":
            # Windows: 用 CREATE_NEW_CONSOLE 在新终端窗口中启动，获得真实进程句柄
            proc = subprocess.Popen(
                ["cmd", "/k", claude_cmd],
                cwd=ws,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        else:
            # Unix: 在后台启动
            proc = subprocess.Popen(
                [claude_cmd],
                cwd=ws,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        self._processes[agent_id] = proc
        self._agent_ids.append(agent_id)
        return proc

    def kill_agent(self, agent_id: str) -> None:
        """终止指定 agent 进程。"""
        proc = self._processes.get(agent_id)
        if proc is None:
            return

        try:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception:
            pass

    def restart_agent(self, agent_id: str, workspace_root: str | None = None) -> Optional[subprocess.Popen]:
        """重启指定的 agent。"""
        self.kill_agent(agent_id)
        ws = workspace_root or config.AGENT_WORKSPACE_ROOT
        return self.launch_agent(agent_id, ws)

    def launch_all(self, count: int | None = None) -> list[subprocess.Popen]:
        """启动所有 agent（默认 AGENT_POOL_SIZE 个）。

        Returns:
            启动的进程对象列表。
        """
        pool_size = count or config.AGENT_POOL_SIZE
        ws = config.AGENT_WORKSPACE_ROOT
        procs = []

        for i in range(1, pool_size + 1):
            agent_id = f"agent-{i}"
            proc = self.launch_agent(agent_id, ws)
            procs.append(proc)

        return procs

    @property
    def agent_ids(self) -> list[str]:
        return list(self._agent_ids)

    def get_process(self, agent_id: str) -> Optional[subprocess.Popen]:
        return self._processes.get(agent_id)
