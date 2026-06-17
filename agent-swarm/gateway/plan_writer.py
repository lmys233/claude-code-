"""
plan.md 与目录树创建。
"""

import uuid
from datetime import datetime, timezone
from pathlib import Path

from shared.config import TASK_PENDING

PLAN_MD_TEMPLATE = """## system

- WorkspaceRoot: {workspace_root}
- PlanArtifactRoot: {workspace_root}/agent-swarm/{plan_id}
- 规则：所有读写、bash、依赖安装必须限制在 WorkspaceRoot 内
- 规则：仅允许执行已分配给你的 task_id；禁止执行未分配任务
- 规则：由你执行的任务，仅在实际完成后将对应任务状态更新为「已完成」；失败写「失败」与 error；禁止虚报完成

## 任务

| task_id | 描述 | 分配给 | 状态 |
|---------|------|--------|------|
{tasks}

{task_details}
"""


def create_plan_tree(
    workspace_root: str,
    plan_id: str,
    requirement: str,
    subtasks: list,
) -> str:
    """在 workspace_root/agent-swarm/plan_id/ 下创建完整目录树和 plan.md。

    Args:
        workspace_root: 工作区根目录。
        plan_id: plan 标识；若为空字符串则自动生成。
        requirement: 需求描述。
        subtasks: SubTaskItem 列表或 dict 列表。

    Returns:
        plan_md_path: 生成的 plan.md 绝对路径。
    """
    if not plan_id:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        uid = uuid.uuid4().hex[:8]
        plan_id = f"plan-{ts}-{uid}"

    plan_root = Path(workspace_root) / "agent-swarm" / plan_id

    # 创建目录树
    for subdir in ("tasks", "logs", "agents", "outputs"):
        (plan_root / subdir).mkdir(parents=True, exist_ok=True)

    # 构建任务表格行与详情块
    task_rows: list[str] = []
    task_detail_blocks: list[str] = []

    for i, st in enumerate(subtasks):
        if isinstance(st, dict):
            tid = st.get("task_id", f"task_{i+1:03d}")
            desc = st.get("description", "")
            task_type = st.get("task_type", "implementation")
            depends_on = st.get("depends_on", [])
            reviewer = st.get("reviewer_agent_id", "")
            acceptor = st.get("acceptor", "requester")
        else:
            tid = st.task_id
            desc = st.description
            task_type = getattr(st, "task_type", "implementation")
            depends_on = getattr(st, "depends_on", [])
            reviewer = getattr(st, "reviewer_agent_id", "")
            acceptor = getattr(st, "acceptor", "requester")

        task_rows.append(f"| {tid} | {desc} | | {TASK_PENDING} |")

        detail_lines = [
            f"### {tid} - {desc}\n",
            f"- **描述**：{desc}",
            f"- **类型**：{task_type}",
        ]
        if depends_on:
            detail_lines.append(f"- **依赖**：{', '.join(depends_on)}")
        if reviewer:
            detail_lines.append(f"- **复核人**：{reviewer}")
        detail_lines.append(f"- **验收人**：{acceptor}")
        detail_lines.append("- **分配给**：")
        detail_lines.append(f"- **状态**：{TASK_PENDING}")
        detail_lines.append("- **产出路径**：")
        detail_lines.append("- **完成时间**：")

        task_detail_blocks.append("\n".join(detail_lines))

    tasks_text = "\n".join(task_rows)
    details_text = "\n".join(task_detail_blocks)

    plan_md_content = PLAN_MD_TEMPLATE.format(
        workspace_root=workspace_root,
        plan_id=plan_id,
        tasks=tasks_text,
        task_details=details_text,
    )

    plan_md_path = plan_root / "plan.md"
    plan_md_path.write_text(plan_md_content, encoding="utf-8")

    return str(plan_md_path)
