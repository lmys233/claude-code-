import asyncio
from pathlib import Path

import pytest

from agent.claude_code_agent import ClaudeCodeAgent


class FakeProcess:
    def __init__(self, stdout: bytes, stderr: bytes = b"", returncode: int = 0):
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode
        self.killed = False
        self.pid = 12345

    async def communicate(self, input=None):
        return self._stdout, self._stderr

    def kill(self):
        self.killed = True


class FakeStream:
    def __init__(self, lines: list[bytes], delay: float = 0.0):
        self._lines = list(lines)
        self._delay = delay

    async def readline(self):
        if self._delay:
            await asyncio.sleep(self._delay)
        if not self._lines:
            return b""
        return self._lines.pop(0)


@pytest.mark.asyncio
async def test_claude_code_agent_executes_in_workspace_and_reports_changed_files(monkeypatch, tmp_path):
    calls = []

    async def fake_create_subprocess_exec(*args, **kwargs):
        calls.append((args, kwargs))
        workspace = Path(kwargs["cwd"])
        (workspace / "README.md").write_text("# generated\n", encoding="utf-8")
        return FakeProcess(b'{"summary":"done"}')

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        command="claude",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        timeout=30,
    )

    result = await agent.execute_task(
        task_id="task-1",
        task_description="create readme",
        task_params={"plan_id": "plan-a"},
    )

    assert result["status"] == "completed"
    assert result["result"]["workspace_path"].endswith("plan-a\\task-1") or result["result"]["workspace_path"].endswith("plan-a/task-1")
    assert result["result"]["agent_context_path"].endswith(".md")
    assert result["result"]["changed_files"] == ["README.md"]
    assert calls[0][0][0] == "claude"
    assert calls[0][1]["cwd"] == str(tmp_path / "plan-a" / "task-1")

    context_file = Path(result["result"]["agent_context_path"])
    assert context_file.exists()
    context_text = context_file.read_text(encoding="utf-8")
    assert "Status: running" in context_text
    assert "Status: completed" in context_text
    assert "README.md" in context_text


@pytest.mark.asyncio
async def test_claude_code_agent_appends_heartbeat_while_task_is_running(monkeypatch, tmp_path):
    async def fake_create_subprocess_exec(*args, **kwargs):
        workspace = Path(kwargs["cwd"])

        class SlowProcess(FakeProcess):
            async def communicate(self, input=None):
                await asyncio.sleep(0.05)
                (workspace / "progress.txt").write_text("working\n", encoding="utf-8")
                await asyncio.sleep(0.05)
                return b'{"summary":"done"}', b""

        return SlowProcess(b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        command="claude",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        context_heartbeat_interval=0.01,
        timeout=30,
    )

    result = await agent.execute_task("task-1", "demo")

    context_text = Path(result["result"]["agent_context_path"]).read_text(encoding="utf-8")
    assert "## Heartbeat" in context_text
    assert "--------------" in context_text
    assert "PID: 12345" in context_text
    assert "Timeout Remaining Seconds" in context_text
    assert "Workspace File Count" in context_text
    assert "Changed File Count: 1" in context_text
    assert "Last Workspace Activity" in context_text
    assert "### Recent Workspace Files" in context_text
    assert "progress.txt" in context_text


@pytest.mark.asyncio
async def test_claude_code_agent_heartbeat_records_filtered_agent_output(monkeypatch, tmp_path):
    async def fake_create_subprocess_exec(*args, **kwargs):
        workspace = Path(kwargs["cwd"])

        class StreamingProcess(FakeProcess):
            def __init__(self):
                super().__init__(b"")
                self.stdout = FakeStream(
                    [
                        b"I will create the product module.\n",
                        b"```python\n",
                        b"print('large generated code')\n",
                        b"```\n",
                        b"Created README and service layout.\n",
                    ],
                    delay=0.005,
                )
                self.stderr = FakeStream([])

            async def wait(self):
                await asyncio.sleep(0.08)
                (workspace / "README.md").write_text("# generated\n", encoding="utf-8")
                self.returncode = 0
                return self.returncode

        return StreamingProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        command="claude",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        context_heartbeat_interval=0.01,
        timeout=30,
    )

    result = await agent.execute_task("task-1", "demo")

    context_text = Path(result["result"]["agent_context_path"]).read_text(encoding="utf-8")
    assert "### Recent Agent Output" in context_text
    assert "I will create the product module." in context_text
    assert "Created README and service layout." in context_text
    assert "print('large generated code')" not in context_text


@pytest.mark.asyncio
async def test_claude_code_agent_marks_nonzero_exit_failed(monkeypatch, tmp_path):
    async def fake_create_subprocess_exec(*args, **kwargs):
        return FakeProcess(b"", b"boom", returncode=2)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        command="claude",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        timeout=30,
    )

    result = await agent.execute_task("task-1", "demo")

    assert result["status"] == "failed"
    assert result["error"] == "boom"
    assert result["result"]["agent_context_path"].endswith(".md")


@pytest.mark.asyncio
async def test_claude_code_agent_marks_missing_command_failed(monkeypatch, tmp_path):
    async def fake_create_subprocess_exec(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        command="missing-claude",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        timeout=30,
    )

    result = await agent.execute_task("task-1", "demo")

    assert result["status"] == "failed"
    assert "command not found" in result["error"]
    assert Path(result["result"]["agent_context_path"]).exists()


@pytest.mark.asyncio
async def test_claude_code_agent_kills_process_on_task_timeout(monkeypatch, tmp_path):
    class BlockingProcess(FakeProcess):
        def __init__(self):
            super().__init__(b"")
            self._killed_event = asyncio.Event()

        async def communicate(self, input=None):
            await self._killed_event.wait()
            return b"", b""

        def kill(self):
            super().kill()
            self._killed_event.set()

    process = BlockingProcess()

    async def fake_create_subprocess_exec(*args, **kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        command="claude",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        context_heartbeat_interval=0.01,
        timeout=0.01,
    )

    result = await agent.execute_task("task-1", "demo")

    assert process.killed is True
    assert result["status"] == "failed"
    assert "timed out" in result["error"]


def test_claude_code_agent_allows_skip_permissions_flag(tmp_path):
    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        extra_args="--dangerously-skip-permissions",
    )

    assert agent._extra_args() == ["--dangerously-skip-permissions"]


def test_claude_code_agent_rejects_unapproved_cli_flags(tmp_path):
    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        extra_args="--unknown-flag",
    )

    with pytest.raises(ValueError):
        agent._extra_args()


def test_claude_code_agent_strips_quotes_from_extra_args(tmp_path):
    agent = ClaudeCodeAgent(
        agent_id="agent-a",
        workspace_root=tmp_path,
        context_root=tmp_path / "context",
        extra_args='--model "MiniMax-M2.7-highspeed"',
    )

    assert agent._extra_args() == ["--model", "MiniMax-M2.7-highspeed"]


@pytest.mark.asyncio
async def test_claude_code_agent_kills_process_on_health_timeout(monkeypatch, tmp_path):
    process = FakeProcess(b"")

    async def fake_create_subprocess_exec(*args, **kwargs):
        return process

    async def fake_wait_for(awaitable, timeout):
        awaitable.close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)

    agent = ClaudeCodeAgent(agent_id="agent-a", workspace_root=tmp_path, context_root=tmp_path / "context")

    with pytest.raises(RuntimeError):
        await agent.health_check()

    assert process.killed is True
