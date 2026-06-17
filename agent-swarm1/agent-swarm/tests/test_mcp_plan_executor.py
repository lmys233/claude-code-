import pytest

from claude_code_skill.mcp_server import SkillServer


@pytest.mark.asyncio
async def test_create_plan_registers_subtasks_with_metadata():
    server = SkillServer(gateway_url="http://gateway.test")

    result = await server._create_plan(
        {
            "requirement": "build feature",
            "subtasks": [
                {
                    "task_id": "task_001",
                    "description": "implement",
                    "depends_on": [],
                    "reviewer_agent_id": "agent-reviewer",
                    "acceptor": "requester",
                }
            ],
        }
    )

    payload = result["structuredContent"]
    assert payload["plan_id"].startswith("plan_")
    assert payload["subtasks"] == [
        {
            "task_id": "task_001",
            "description": "implement",
            "depends_on": [],
            "reviewer_agent_id": "agent-reviewer",
            "acceptor": "requester",
        }
    ]


@pytest.mark.asyncio
async def test_get_agent_progress_reads_latest_agent_context(tmp_path, monkeypatch):
    context_root = tmp_path / "agent_context"
    context_dir = context_root / "2026" / "04" / "29"
    context_dir.mkdir(parents=True)
    context_file = context_dir / "150101-agent-a-task-1-abcdef.md"
    context_file.write_text(
        "\n".join(
            [
                "# Agent Context - agent-a",
                "",
                "- Status: running",
                "- Started At: 2026-04-29T15:01:01",
                "- Task ID: task-1",
                "- Workspace: generated_workspaces/plan-a/task-1",
                "",
                "## Heartbeat",
                "",
                "- At: 2026-04-29T15:01:11",
                "- Elapsed Seconds: 10",
                "- PID: 12345",
                "- Status: running",
                "",
                "### Current Changed Files",
                "",
                "- README.md",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_CONTEXT_ROOT", str(context_root))

    server = SkillServer(gateway_url="http://gateway.test")
    result = await server._get_agent_progress({})

    payload = result["structuredContent"]
    assert payload["count"] == 1
    assert payload["agents"][0]["agent_id"] == "agent-a"
    assert payload["agents"][0]["task_id"] == "task-1"
    assert payload["agents"][0]["status"] == "running"
    assert payload["agents"][0]["last_heartbeat_at"] == "2026-04-29T15:01:11"
    assert payload["agents"][0]["changed_files"] == ["README.md"]
    assert "agent-a" in result["content"][0]["text"]
