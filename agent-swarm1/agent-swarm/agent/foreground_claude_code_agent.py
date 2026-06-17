"""
前台启动 Claude Code：在新控制台打开交互会话，不阻塞等待退出。

适用于 Windows（CREATE_NEW_CONSOLE）；非 Windows 时退化为后台子进程，仍返回 running。
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from core.models import TaskStatus
from core.plan_artifacts import ensure_community_inbox

from agent.claude_code_agent import ClaudeCodeAgent


class ForegroundClaudeCodeAgent(ClaudeCodeAgent):
    """准备目录与 bootstrap 后，在新窗口启动 `claude`，立即返回 running。"""

    async def execute_task(
        self,
        task_id: str,
        task_description: str,
        task_params: dict | None = None,
    ) -> dict:
        task_params = task_params or {}
        workspace = self._workspace_for(task_id, task_params)
        workspace.mkdir(parents=True, exist_ok=True)

        inp = task_params.get("input_schema") or {}
        par = inp.get("plan_artifact_root")
        community_path: Path | None = None
        if par:
            community_path = ensure_community_inbox(Path(str(par)).resolve(strict=False), self.agent_id)

        started_at = datetime.now()
        context_file = self._context_file_for(task_id, started_at, task_params)
        context_file.parent.mkdir(parents=True, exist_ok=True)

        bootstrap = workspace / "bootstrap_prompt.md"
        plan_md = inp.get("plan_md_path", "")
        bootstrap.write_text(
            self._foreground_bootstrap(task_id, task_description, plan_md, workspace, community_path),
            encoding="utf-8",
        )
        self._write_context_start(context_file, task_id, task_description, task_params, workspace, started_at)

        prompt = (
            f"请完整阅读工作目录下的 bootstrap_prompt.md（路径：{bootstrap}），"
            "严格按其中约束执行；需要 Yes/No 时在窗口内人工确认。"
        )
        argv = [*self._command_parts(), *self._extra_args(), "-p", prompt]
        creation = 0
        if sys.platform == "win32":
            creation = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(workspace),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation,
            )
            pid = proc.pid
        except FileNotFoundError:
            return self._failed_result(
                task_id,
                f"Claude Code 命令未找到: {self.command}",
                workspace,
                context_file,
            )
        except OSError as exc:
            return self._failed_result(task_id, str(exc), workspace, context_file)

        self._append_foreground_note(context_file, pid, bootstrap)

        result_body: dict[str, Any] = {
            "mode": "foreground_claude_code",
            "workspace_path": str(workspace),
            "bootstrap_prompt": str(bootstrap),
            "plan_md_path": plan_md,
            "context_path": str(context_file),
            "pid": pid,
        }
        if community_path is not None:
            result_body["community_path"] = str(community_path)
        result_body["note"] = (
            "已尝试在新控制台启动 Claude Code；进度以 plan.md 为准，完成后由执行者在 plan.md 更新任务状态。"
        )

        return {
            "task_id": task_id,
            "agent_id": self.agent_id,
            "status": TaskStatus.RUNNING.value,
            "result": result_body,
            "error": None,
        }

    def _foreground_bootstrap(
        self,
        task_id: str,
        task_description: str,
        plan_md: str,
        workspace: Path,
        community_path: Path | None,
    ) -> str:
        comm = f"\n- 协作文档: `{community_path}`（若存在，操作前先扫描未读消息）\n" if community_path else "\n"
        return f"""# 前台 Claude Code 任务说明

## 你的身份
- 你是 agent-swarm 子 Agent，代号 **{self.agent_id}**。
- 当前任务 ID：**{task_id}**（禁止执行未分配给本 task_id 的工作）。

## 必读
- 若存在 plan.md：`{plan_md}`  
  先阅读顶部 **## system**，遵守 WorkspaceRoot / PlanArtifactRoot 边界。
- 工作目录（本任务产出目录）：`{workspace}`  
  所有新建/修改文件应落在此目录内。
{comm}
## 任务描述
{task_description}

## 状态
- 仅在实际交付完成后，到 plan.md 将本任务对应小节改为 **已完成**；失败写 **失败** 与 error；禁止虚报完成。
"""

    @staticmethod
    def _append_foreground_note(context_file: Path, pid: int, bootstrap: Path) -> None:
        try:
            with context_file.open("a", encoding="utf-8") as f:
                f.write(
                    "\n## Foreground Launch\n\n"
                    f"- PID: {pid}\n"
                    f"- Bootstrap: {bootstrap}\n"
                    "- Status: running (detached console)\n"
                )
        except OSError:
            return
