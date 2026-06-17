"""ClaudeCodeAgent path resolution when plan_artifact_root is present."""

from datetime import datetime
from pathlib import Path

from agent.claude_code_agent import ClaudeCodeAgent


def test_workspace_prefers_plan_artifact_outputs(tmp_path: Path) -> None:
    agent = ClaudeCodeAgent("agent-1", workspace_root=tmp_path / "generated_workspaces")
    par = tmp_path / "ws" / "agent-swarm" / "plan_abc"
    task_params = {
        "input_schema": {
            "plan_artifact_root": str(par),
            "plan_md_path": str(par / "plan.md"),
            "workspace_root": str(tmp_path / "ws"),
        }
    }
    w = agent._workspace_for("task_001", task_params)
    assert w == par.resolve(strict=False) / "outputs" / "task_001"


def test_context_log_under_plan_artifact_logs(tmp_path: Path) -> None:
    agent = ClaudeCodeAgent("agent-1", context_root=tmp_path / "agent_context")
    par = tmp_path / "ws" / "agent-swarm" / "plan_abc"
    task_params = {"input_schema": {"plan_artifact_root": str(par)}}
    now = datetime(2026, 4, 29, 12, 0, 0)
    p = agent._context_file_for("task_001", now, task_params)
    assert p.parent == par.resolve(strict=False) / "logs"
    assert p.suffix == ".md"
