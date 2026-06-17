"""ForegroundClaudeCodeAgent: non-blocking start + running result."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent.foreground_claude_code_agent import ForegroundClaudeCodeAgent


@pytest.mark.asyncio
async def test_foreground_execute_returns_running(monkeypatch, tmp_path):
    proc_mock = MagicMock()
    proc_mock.pid = 4242
    mock_popen = MagicMock(return_value=proc_mock)
    monkeypatch.setattr("agent.foreground_claude_code_agent.subprocess.Popen", mock_popen)

    agent = ForegroundClaudeCodeAgent(
        agent_id="agent-0",
        command="claude",
        extra_args=[],
        workspace_root=tmp_path / "gws",
        context_root=tmp_path / "ctx",
        context_heartbeat_interval=1.0,
        timeout=60,
    )

    par = tmp_path / "ws" / "agent-swarm" / "plan_abc"
    par.mkdir(parents=True)
    task_params = {
        "input_schema": {
            "plan_artifact_root": str(par),
            "plan_md_path": str(par / "plan.md"),
        }
    }

    result = await agent.execute_task("task_001", "do something", task_params)

    assert result["status"] == "running"
    assert result["result"]["pid"] == 4242
    assert result["result"]["mode"] == "foreground_claude_code"
    mock_popen.assert_called_once()
    _, kwargs = mock_popen.call_args
    cwd = Path(kwargs["cwd"])
    assert (cwd / "bootstrap_prompt.md").is_file()
