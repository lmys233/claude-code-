"""
Claude Code backed Agent executor.

Each task runs a non-interactive Claude Code process inside an isolated
workspace so generated code is written to disk instead of returned only as
markdown text.
"""

import asyncio
import shlex
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from core.models import TaskStatus
from core.plan_artifacts import ensure_community_inbox

ALLOWED_CLAUDE_FLAGS_WITH_VALUE = {
    "--model",
    "--max-turns",
    "--output-format",
    "--permission-mode",
    "--allowedTools",
    "--disallowedTools",
}
ALLOWED_CLAUDE_BOOLEAN_FLAGS = {
    "--verbose",
    "--dangerously-skip-permissions",
}


class ClaudeCodeAgent:
    """Run tasks through a background Claude Code CLI process."""

    def __init__(
        self,
        agent_id: str,
        command: str = "claude",
        extra_args: str | list[str] | None = None,
        workspace_root: str | Path = "./generated_workspaces",
        context_root: str | Path = "./agent_context",
        context_heartbeat_interval: float = 20.0,
        timeout: int = 1800,
        gateway_url: str | None = None,
    ):
        self.agent_id = agent_id
        self.command = command
        self.extra_args = extra_args or []
        self.workspace_root = Path(workspace_root)
        self.context_root = Path(context_root)
        self.context_heartbeat_interval = context_heartbeat_interval
        self.timeout = timeout
        self.gateway_url = gateway_url

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return None

    async def stop(self) -> None:
        """Claude Code is spawned per task, so there is no resident process."""
        return None

    async def health_check(self) -> bool:
        """Verify the configured Claude Code command can start."""
        process = await asyncio.create_subprocess_exec(
            *self._command_parts(),
            "--version",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            await asyncio.wait_for(process.communicate(), timeout=15)
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.communicate()
            raise RuntimeError(f"{self.command} --version timed out") from exc
        if process.returncode != 0:
            raise RuntimeError(f"{self.command} --version failed")
        return True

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
        if par:
            ensure_community_inbox(Path(str(par)).resolve(strict=False), self.agent_id)
        started_at = datetime.now()
        context_file = self._context_file_for(task_id, started_at, task_params)
        prompt_file = workspace / ".agent" / "task_prompt.md"
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text(
            self._build_prompt(task_id, task_description, task_params, workspace),
            encoding="utf-8",
        )
        self._write_context_start(context_file, task_id, task_description, task_params, workspace, started_at)

        before = self._snapshot_files(workspace)
        prompt = (
            "请读取当前目录下 .agent/task_prompt.md 的完整任务说明，"
            "然后在当前工作目录真实创建或修改文件完成任务。"
        )

        try:
            process = await asyncio.create_subprocess_exec(
                *self._command_parts(),
                *self._extra_args(),
                "-p",
                prompt,
                cwd=str(workspace),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            output_buffers: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
            if self._supports_streaming(process):
                wait_task = asyncio.create_task(process.wait())
                stdout_reader = asyncio.create_task(self._read_stream(process.stdout, output_buffers["stdout"]))
                stderr_reader = asyncio.create_task(self._read_stream(process.stderr, output_buffers["stderr"]))
                heartbeat_task = asyncio.create_task(
                    self._append_context_heartbeats(
                        context_file=context_file,
                        workspace=workspace,
                        before=before,
                        started_at=started_at,
                        process=process,
                        stop_task=wait_task,
                        output_buffers=output_buffers,
                    )
                )
                try:
                    await asyncio.wait_for(
                        asyncio.shield(wait_task),
                        timeout=self.timeout,
                    )
                finally:
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        pass
                    await asyncio.gather(stdout_reader, stderr_reader, return_exceptions=True)
                stdout = bytes(output_buffers["stdout"])
                stderr = bytes(output_buffers["stderr"])
            else:
                communicate_task = asyncio.create_task(process.communicate())
                heartbeat_task = asyncio.create_task(
                    self._append_context_heartbeats(
                        context_file=context_file,
                        workspace=workspace,
                        before=before,
                        started_at=started_at,
                        process=process,
                        stop_task=communicate_task,
                        output_buffers=output_buffers,
                    )
                )
                try:
                    stdout, stderr = await asyncio.wait_for(
                        asyncio.shield(communicate_task),
                        timeout=self.timeout,
                    )
                    output_buffers["stdout"].extend(stdout)
                    output_buffers["stderr"].extend(stderr)
                finally:
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        pass
        except asyncio.TimeoutError:
            process.kill()
            try:
                if "wait_task" in locals():
                    await wait_task
                else:
                    await communicate_task
            except (asyncio.CancelledError, RuntimeError):
                await process.communicate()
            result = self._failed_result(
                task_id,
                f"Claude Code task timed out after {self.timeout}s",
                workspace,
                context_file,
            )
            self._append_context_result(context_file, result, "", result["result"]["stderr_tail"])
            return result
        except FileNotFoundError:
            result = self._failed_result(
                task_id,
                f"Claude Code command not found: {self.command}",
                workspace,
                context_file,
            )
            self._append_context_result(context_file, result, "", result["result"]["stderr_tail"])
            return result

        stdout_text = stdout.decode("utf-8", "replace")
        stderr_text = stderr.decode("utf-8", "replace")
        changed_files = self._changed_files(workspace, before)

        if process.returncode != 0:
            error = stderr_text.strip() or stdout_text.strip() or f"Claude Code exited with {process.returncode}"
            result = {
                "task_id": task_id,
                "agent_id": self.agent_id,
                "status": TaskStatus.FAILED.value,
                "result": {
                    "workspace_path": str(workspace),
                    "agent_context_path": str(context_file),
                    "changed_files": changed_files,
                    "stdout_tail": stdout_text[-4000:],
                    "stderr_tail": stderr_text[-4000:],
                    "exit_code": process.returncode,
                },
                "error": error,
            }
            self._append_context_result(context_file, result, stdout_text, stderr_text)
            return result

        result = {
            "task_id": task_id,
            "agent_id": self.agent_id,
            "status": TaskStatus.COMPLETED.value,
            "result": {
                "response": stdout_text,
                "workspace_path": str(workspace),
                "agent_context_path": str(context_file),
                "changed_files": changed_files,
                "stdout_tail": stdout_text[-4000:],
                "stderr_tail": stderr_text[-4000:],
                "exit_code": process.returncode,
            },
            "error": None,
        }
        self._append_context_result(context_file, result, stdout_text, stderr_text)
        return result

    def _workspace_for(self, task_id: str, task_params: dict) -> Path:
        input_schema = task_params.get("input_schema") or {}
        par = input_schema.get("plan_artifact_root")
        if par:
            root = Path(str(par)).resolve(strict=False)
            return root / "outputs" / self._safe_name(task_id)
        plan_id = (
            task_params.get("plan_id")
            or task_params.get("planId")
            or input_schema.get("plan_id")
            or "default_plan"
        )
        return self.workspace_root / self._safe_name(str(plan_id)) / self._safe_name(task_id)

    def _build_prompt(
        self,
        task_id: str,
        task_description: str,
        task_params: dict,
        workspace: Path,
    ) -> str:
        input_schema = (task_params or {}).get("input_schema") or {}
        plan_md = input_schema.get("plan_md_path", "")
        ws_root = input_schema.get("workspace_root", "")
        boundary = ""
        if plan_md:
            boundary = (
                f"\n进度与边界以 plan.md 为准：请先阅读 `{plan_md}` 顶部 `## system`。"
                f"\nWorkspaceRoot 为 `{ws_root}`；禁止越出该目录。仅处理已分配给你的 task_id（本任务为 `{task_id}`）。"
                "\n任务完成后，你须在 plan.md 中将本任务对应小节的状态更新为「已完成」；失败则写「失败」与 error；禁止虚报完成。"
            )
        return f"""你是 agent-swarm 后台 Claude Code Agent，代号 {self.agent_id}。

请在当前工作目录中完成任务，必须真实创建或修改文件，不要只返回 Markdown 代码块。
你拥有后台执行权限，但必须把所有读写和命令执行限制在当前工作目录内，不要访问或修改当前工作目录之外的文件。{boundary}

任务 ID: {task_id}
工作目录: {workspace}

任务描述:
{task_description}

任务参数:
{task_params}

完成要求:
1. 把代码、配置、README 等产物写入当前工作目录。
2. 保持模块边界清晰，避免写出当前任务范围之外的文件。
3. 如需运行命令，先确认命令只作用于当前工作目录。
4. 完成后用简短 JSON 总结输出，包括 summary 和 changed_files。
"""

    def _snapshot_files(self, root: Path) -> dict[str, tuple[int, int]]:
        snapshot: dict[str, tuple[int, int]] = {}
        for path in root.rglob("*"):
            if path.is_file() and not self._is_ignored(path):
                stat = path.stat()
                snapshot[self._relative(path, root)] = (stat.st_mtime_ns, stat.st_size)
        return snapshot

    def _changed_files(self, root: Path, before: dict[str, tuple[int, int]]) -> list[str]:
        changed: list[str] = []
        for path in root.rglob("*"):
            if not path.is_file() or self._is_ignored(path):
                continue
            rel = self._relative(path, root)
            stat = path.stat()
            current = (stat.st_mtime_ns, stat.st_size)
            if before.get(rel) != current:
                changed.append(rel)
        return sorted(changed)

    def _context_file_for(self, task_id: str, now: datetime, task_params: dict | None = None) -> Path:
        suffix = uuid.uuid4().hex[:6]
        filename = f"{now.strftime('%H%M%S')}-{self._safe_name(self.agent_id)}-{self._safe_name(task_id)}-{suffix}.md"
        task_params = task_params or {}
        input_schema = task_params.get("input_schema") or {}
        par = input_schema.get("plan_artifact_root")
        if par:
            logs = Path(str(par)).resolve(strict=False) / "logs"
            return logs / filename
        return self.context_root / f"{now.year}" / f"{now.month:02d}" / f"{now.day:02d}" / filename

    def _write_context_start(
        self,
        context_file: Path,
        task_id: str,
        task_description: str,
        task_params: dict,
        workspace: Path,
        started_at: datetime,
    ) -> None:
        try:
            context_file.parent.mkdir(parents=True, exist_ok=True)
            context_file.write_text(
                "\n".join(
                    [
                        f"# Agent Context - {self.agent_id}",
                        "",
                        "- Status: running",
                        f"- Started At: {started_at.isoformat(timespec='seconds')}",
                        f"- Task ID: {task_id}",
                        f"- Workspace: {workspace}",
                        "",
                        "## Task Description",
                        "",
                        task_description,
                        "",
                        "## Task Params",
                        "",
                        f"```python\n{task_params}\n```",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
        except OSError:
            return

    def _append_context_result(self, context_file: Path, result: dict, stdout_text: str, stderr_text: str) -> None:
        payload = result.get("result") or {}
        changed_files = payload.get("changed_files") or []
        stdout_summary = self._stdout_stderr_summary_for_context(stdout_text, stderr_text)
        lines = [
            "",
            "## Result",
            "",
            f"- Status: {result.get('status')}",
            f"- Finished At: {datetime.now().isoformat(timespec='seconds')}",
            f"- Exit Code: {payload.get('exit_code')}",
            f"- Error: {result.get('error') or ''}",
            "",
            "## Changed Files",
            "",
        ]
        lines.extend(f"- {path}" for path in changed_files)
        if not changed_files:
            lines.append("- (none)")
        lines.extend(
            [
                "",
                "## Agent Output Summary (code fences removed)",
                "",
                f"```text\n{stdout_summary}\n```",
                "",
            ]
        )
        try:
            context_file.parent.mkdir(parents=True, exist_ok=True)
            with context_file.open("a", encoding="utf-8") as file:
                file.write("\n".join(lines))
        except OSError:
            return

    def _stdout_stderr_summary_for_context(self, stdout_text: str, stderr_text: str) -> str:
        """Reuse heartbeat filtering so context files do not dump fenced code verbatim."""
        buf = {
            "stdout": bytearray(stdout_text[-8000:], "utf-8", errors="replace"),
            "stderr": bytearray(stderr_text[-8000:], "utf-8", errors="replace"),
        }
        return self._filtered_agent_output(buf)

    async def _append_context_heartbeats(
        self,
        context_file: Path,
        workspace: Path,
        before: dict[str, tuple[int, int]],
        started_at: datetime,
        process,
        stop_task: asyncio.Task,
        output_buffers: dict[str, bytearray],
    ) -> None:
        while not stop_task.done():
            await asyncio.sleep(self.context_heartbeat_interval)
            if stop_task.done():
                break
            changed_files = self._changed_files(workspace, before)
            workspace_summary = self._workspace_summary(workspace, before)
            now = datetime.now()
            agent_output = self._filtered_agent_output(output_buffers)
            lines = [
                "",
                "--------------",
                "",
                "## Heartbeat",
                "",
                f"- At: {now.isoformat(timespec='seconds')}",
                f"- Elapsed Seconds: {int((now - started_at).total_seconds())}",
                f"- Timeout Remaining Seconds: {max(0, int(self.timeout - (now - started_at).total_seconds()))}",
                f"- PID: {getattr(process, 'pid', '')}",
                "- Status: running",
                "- Process Wait State: waiting_for_claude_code_exit",
                f"- Workspace File Count: {workspace_summary['file_count']}",
                f"- Changed File Count: {len(changed_files)}",
                f"- Last Workspace Activity: {workspace_summary['last_activity'] or '(none)'}",
                "",
                "### Current Changed Files",
                "",
            ]
            lines.extend(f"- {path}" for path in changed_files[:50])
            if not changed_files:
                lines.append("- (none)")
            lines.extend(["", "### Recent Workspace Files", ""])
            lines.extend(
                f"- {item['path']} ({item['size']} bytes, modified {item['modified_at']})"
                for item in workspace_summary["recent_files"]
            )
            if not workspace_summary["recent_files"]:
                lines.append("- (none)")
            lines.extend(
                [
                    "",
                    "### Recent Agent Output",
                    "",
                    "```text",
                    agent_output or "(no non-code output yet)",
                    "```",
                ]
            )
            lines.append("")
            try:
                context_file.parent.mkdir(parents=True, exist_ok=True)
                with context_file.open("a", encoding="utf-8") as file:
                    file.write("\n".join(lines))
            except OSError:
                continue

    @staticmethod
    def _supports_streaming(process) -> bool:
        return (
            getattr(process, "stdout", None) is not None
            and getattr(process, "stderr", None) is not None
            and hasattr(process, "wait")
        )

    @staticmethod
    async def _read_stream(stream, buffer: bytearray, max_bytes: int = 200_000) -> None:
        while True:
            chunk = await stream.readline()
            if not chunk:
                break
            buffer.extend(chunk)
            if len(buffer) > max_bytes:
                del buffer[: len(buffer) - max_bytes]

    def _workspace_summary(self, root: Path, before: dict[str, tuple[int, int]]) -> dict[str, Any]:
        files: list[dict[str, Any]] = []
        for path in root.rglob("*"):
            if not path.is_file() or self._is_ignored(path):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            rel = self._relative(path, root)
            files.append(
                {
                    "path": rel,
                    "size": stat.st_size,
                    "modified_ns": stat.st_mtime_ns,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                    "changed": before.get(rel) != (stat.st_mtime_ns, stat.st_size),
                }
            )

        recent_files = sorted(files, key=lambda item: item["modified_ns"], reverse=True)[:10]
        return {
            "file_count": len(files),
            "last_activity": recent_files[0]["modified_at"] if recent_files else "",
            "recent_files": recent_files,
        }

    @staticmethod
    def _filtered_agent_output(output_buffers: dict[str, bytearray]) -> str:
        stdout_text = bytes(output_buffers["stdout"]).decode("utf-8", "replace")
        stderr_text = bytes(output_buffers["stderr"]).decode("utf-8", "replace")
        text = "\n".join(part for part in [stdout_text, stderr_text] if part.strip())
        if not text.strip():
            return ""

        filtered_lines: list[str] = []
        in_code_block = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("```"):
                in_code_block = not in_code_block
                continue
            if in_code_block or not stripped:
                continue
            if stripped.startswith(("{", "}", "<", "</")):
                continue
            filtered_lines.append(stripped)

        return "\n".join(filtered_lines)[-3000:]

    def _failed_result(self, task_id: str, error: str, workspace: Path, context_file: Path) -> dict:
        return {
            "task_id": task_id,
            "agent_id": self.agent_id,
            "status": TaskStatus.FAILED.value,
            "result": {
                "workspace_path": str(workspace),
                "agent_context_path": str(context_file),
                "changed_files": [],
                "stdout_tail": "",
                "stderr_tail": error,
                "exit_code": None,
            },
            "error": error,
        }

    @staticmethod
    def _relative(path: Path, root: Path) -> str:
        return path.relative_to(root).as_posix()

    @staticmethod
    def _safe_name(value: str) -> str:
        return "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in value)

    @staticmethod
    def _is_ignored(path: Path) -> bool:
        return any(part in {".agent", ".git", "__pycache__", ".pytest_cache"} for part in path.parts)

    def _command_parts(self) -> list[str]:
        return [str(self.command)]

    def _extra_args(self) -> list[str]:
        if isinstance(self.extra_args, str):
            args = shlex.split(self.extra_args, posix=True)
        else:
            args = list(self.extra_args)

        self._validate_extra_args(args)
        return args

    @staticmethod
    def _validate_extra_args(args: list[str]) -> None:
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ALLOWED_CLAUDE_BOOLEAN_FLAGS:
                i += 1
                continue
            if arg in ALLOWED_CLAUDE_FLAGS_WITH_VALUE:
                if i + 1 >= len(args) or args[i + 1].startswith("--"):
                    raise ValueError(f"Claude Code 参数缺少值: {arg}")
                i += 2
                continue
            raise ValueError(f"不允许的 Claude Code 参数: {arg}")
