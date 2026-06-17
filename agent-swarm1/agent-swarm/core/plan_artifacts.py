"""
Plan 产物目录与 plan.md（## system 单一真相源）工具函数。

约定：<WorkspaceRoot>/agent-swarm/<plan_id>/plan.md 及 tasks、logs、agents、outputs 子目录。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def normalize_workspace_root(raw: str | Path) -> Path:
    """解析并规范化工作区根路径（必须非空）。"""
    text = str(raw).strip()
    if not text:
        raise ValueError("workspace_root 不能为空")
    p = Path(text).expanduser()
    try:
        return p.resolve(strict=False)
    except OSError as e:
        raise ValueError(f"无法解析 workspace_root: {raw!r}") from e


def plan_artifact_root(workspace: Path, plan_id: str) -> Path:
    return workspace / "agent-swarm" / plan_id


def ensure_plan_directories(plan_root: Path) -> None:
    for sub in ("tasks", "logs", "agents", "outputs"):
        (plan_root / sub).mkdir(parents=True, exist_ok=True)


def render_system_block(
    workspace: Path,
    plan_id: str,
    plan_root: Path,
    plan_md_path: Path,
) -> str:
    ws = str(workspace)
    root = str(plan_root)
    md = str(plan_md_path)
    lines = [
        "## system",
        "",
        f"- WorkspaceRoot: {ws}",
        f"- PlanArtifactRoot: {root}",
        f"- PlanId: {plan_id}",
        f"- PlanMarkdown: {md}",
        "- 规则：所有读写、bash、依赖安装、生成文件必须限制在 WorkspaceRoot 内；本 plan 的 swarm 产出写在 PlanArtifactRoot 下。",
        "- 规则：仅允许执行 plan.md 中已分配给你的 task_id；禁止执行未分配任务。",
        "- 规则：由你执行的任务，仅在实际完成后将本文件中对应任务状态更新为「已完成」；失败写「失败」与 error；禁止虚报完成。",
        "",
    ]
    return "\n".join(lines)


def _task_block_lines(task_id: str, description: str) -> list[str]:
    return [
        f"### {task_id}",
        "",
        "- 任务状态: 未完成",
        f"- 任务说明: {description}",
        "",
    ]


def build_plan_markdown(plan: Any, workspace: Path) -> str:
    """生成完整 plan.md 正文（含 system + 概要 + 任务列表）。"""
    plan_root = plan_artifact_root(workspace, plan.plan_id)
    plan_md_path = plan_root / "plan.md"
    body: list[str] = [
        render_system_block(workspace, plan.plan_id, plan_root, plan_md_path),
        "## 计划概要",
        "",
        f"- 原始需求摘要: {plan.original_requirement[:2000]}",
        "",
        "## 任务列表",
        "",
    ]
    for st in plan.subtasks:
        body.extend(_task_block_lines(st.task_id, st.description))
    return "\n".join(body).rstrip() + "\n"


def write_plan_tree(plan: Any, workspace: Path) -> dict[str, str]:
    """创建目录树并写入 plan.md。返回路径字典。"""
    ws = normalize_workspace_root(workspace)
    root = plan_artifact_root(ws, plan.plan_id)
    ensure_plan_directories(root)
    plan_md = root / "plan.md"
    plan_md.write_text(build_plan_markdown(plan, ws), encoding="utf-8")
    return {
        "workspace_root": str(ws),
        "plan_artifact_root": str(root),
        "plan_md_path": str(plan_md),
    }


def read_plan_system(plan_md_path: Path) -> dict[str, str]:
    """从 plan.md 解析 ## system 中的关键路径（简单行解析）。"""
    if not plan_md_path.is_file():
        return {}
    text = plan_md_path.read_text(encoding="utf-8", errors="replace")
    if "## system" not in text:
        return {}
    section = text.split("## system", 1)[1]
    if "\n## " in section:
        idx = section.find("\n## ", 1)
        if idx != -1:
            section = section[:idx]
    out: dict[str, str] = {}
    for line in section.splitlines():
        line = line.strip()
        if line.startswith("- WorkspaceRoot:"):
            out["workspace_root"] = line.split(":", 1)[1].strip()
        elif line.startswith("- PlanArtifactRoot:"):
            out["plan_artifact_root"] = line.split(":", 1)[1].strip()
        elif line.startswith("- PlanId:"):
            out["plan_id"] = line.split(":", 1)[1].strip()
        elif line.startswith("- PlanMarkdown:"):
            out["plan_md_path"] = line.split(":", 1)[1].strip()
    return out


_COMMUNITY_HEADER_ZH = """## 协作文档（agent-swarm）

发消息时新建 `### msg-<短uuid>` 小节，并包含以下字段（值可改，键名勿改）：

- ReadState: unread（读后改为 read）
- FromAgent: <你的代号>
- ToAgent: <目标 agent，可选>
- TargetTask: <task_id>
- Summary: <一句话说明>
- WorkState: pending（协作完成后改为 done 或 failed）
- Marker: ----新增（读后改为 ----已读）

收到带 `ReadState: unread` 且 `Marker: ----新增` 的消息后，先处理内容，再立即把 ReadState/Marker 改为已读，避免重复处理。

---
"""


def _safe_agent_filename(agent_id: str) -> str:
    return "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in agent_id)


def ensure_community_inbox(plan_root: Path, agent_id: str) -> Path:
    """在 PlanArtifactRoot/agents 下为本 agent 创建 community 收件箱（不存在则写入中文模版）。"""
    agents_dir = plan_root / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    path = agents_dir / f"{_safe_agent_filename(agent_id)}.community.md"
    if not path.exists():
        path.write_text(_COMMUNITY_HEADER_ZH, encoding="utf-8")
    return path
