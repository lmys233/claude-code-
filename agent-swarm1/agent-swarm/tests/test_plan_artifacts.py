"""Tests for core.plan_artifacts."""

from pathlib import Path

import pytest

from claude_code_skill.task_orchestrator import SubTask, TaskPlan
from core.plan_artifacts import (
    build_plan_markdown,
    ensure_community_inbox,
    normalize_workspace_root,
    plan_artifact_root,
    read_plan_system,
    write_plan_tree,
)


def test_normalize_workspace_root(tmp_path: Path) -> None:
    sub = tmp_path / "proj"
    sub.mkdir()
    got = normalize_workspace_root(str(sub))
    assert got == sub.resolve(strict=False)


def test_normalize_empty_raises() -> None:
    with pytest.raises(ValueError, match="workspace_root"):
        normalize_workspace_root("  ")


def test_write_plan_tree_roundtrip(tmp_path: Path) -> None:
    plan = TaskPlan(
        plan_id="plan_ab12cd34",
        original_requirement="测试需求",
        subtasks=[
            SubTask(task_id="task_001", description="子任务一"),
            SubTask(task_id="task_002", description="子任务二"),
        ],
    )
    paths = write_plan_tree(plan, tmp_path)
    root = Path(paths["plan_artifact_root"])
    assert root == plan_artifact_root(tmp_path.resolve(), plan.plan_id)
    md = Path(paths["plan_md_path"])
    assert md.is_file()
    text = md.read_text(encoding="utf-8")
    assert "## system" in text
    assert "WorkspaceRoot:" in text
    assert "PlanArtifactRoot:" in text
    assert "### task_001" in text
    assert "任务状态: 未完成" in text

    parsed = read_plan_system(md)
    assert parsed.get("plan_id") == plan.plan_id
    assert "workspace_root" in parsed
    assert "plan_artifact_root" in parsed


def test_ensure_community_inbox_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "agent-swarm" / "plan_x"
    p1 = ensure_community_inbox(root, "agent-0")
    p2 = ensure_community_inbox(root, "agent-0")
    assert p1 == p2
    text = p1.read_text(encoding="utf-8")
    assert "ReadState" in text
    assert "----新增" in text


def test_build_plan_markdown_contains_system(tmp_path: Path) -> None:
    plan = TaskPlan(
        plan_id="plan_x",
        original_requirement="r",
        subtasks=[SubTask(task_id="t1", description="d")],
    )
    ws = tmp_path.resolve()
    body = build_plan_markdown(plan, ws)
    assert "## system" in body
    assert str(plan_artifact_root(ws, "plan_x")) in body
