"""
plan.md 通用读写 — Gateway / Cluster / Agent 三方共用。
"""

import re
from pathlib import Path
from typing import Optional

from shared.config import TASK_PENDING, TASK_COMPLETED, TASK_FAILED, TASK_RUNNING


def parse_plan(plan_md_path: str) -> dict:
    """解析 plan.md，返回 {"system": {...}, "tasks": [...]}。

    system 段：提取「## system」下所有「- Key: Value」行。
    任务段：先解析「## 任务」下的 Markdown 表格，再解析各「### {task_id}」详情块。
    """
    path = Path(plan_md_path)
    if not path.exists():
        raise FileNotFoundError(f"plan.md 不存在: {plan_md_path}")

    content = path.read_text(encoding="utf-8")

    system: dict[str, str] = {}
    tasks: list[dict] = []

    # --- 解析 ## system ---
    system_section = _extract_section(content, "## system", "## 任务")
    if system_section:
        for line in system_section.strip().splitlines():
            line = line.strip()
            if line.startswith("- "):
                item = line[2:].strip()
                if ":" in item:
                    key, _, value = item.partition(":")
                    system[key.strip()] = value.strip()
                else:
                    system[item] = ""

    # --- 解析 ## 任务 表格 ---
    tasks_section = _extract_section(content, "## 任务", None)
    if tasks_section:
        table_rows = _parse_table(tasks_section)
        for row in table_rows:
            tasks.append({
                "task_id": row.get("task_id", ""),
                "description": row.get("描述", row.get("description", "")),
                "assigned_to": row.get("分配给", row.get("assigned_to", "")),
                "status": row.get("状态", row.get("status", "")),
            })

        # --- 解析 ### {task_id} 详情块 ---
        detail_pattern = re.compile(r"^###\s+(task_\S+)\s*-\s*(.+)$", re.MULTILINE)
        detail_blocks = re.split(r"^###\s+task_\S+", tasks_section, flags=re.MULTILINE)[1:]

        detail_starts = list(detail_pattern.finditer(tasks_section))
        for i, m in enumerate(detail_starts):
            tid = m.group(1)
            block = detail_blocks[i] if i < len(detail_blocks) else ""
            details: dict[str, str] = {}
            for line in block.strip().splitlines():
                line = line.strip()
                md_match = re.match(r"^- \*\*(.+?)\*\*[：:]\s*(.*)", line)
                if md_match:
                    details[md_match.group(1).strip()] = md_match.group(2).strip()
            # 合并到对应 task
            for t in tasks:
                if t["task_id"] == tid:
                    t.update(details)
                    # 将中文键同步到英文键，方便程序化访问
                    if "分配给" in details and not details["分配给"]:
                        pass  # 空值不覆盖
                    if "分配给" in details and details["分配给"]:
                        t["assigned_to"] = details["分配给"]
                    if "状态" in details:
                        t["status"] = details["状态"]
                    break

    return {"system": system, "tasks": tasks}


def update_task_status(plan_md_path: str, task_id: str, status: str, **kwargs) -> None:
    """更新 plan.md 中指定任务的状态。

    同时修改表格行中的「状态」列和 ### {task_id} 详情块中的 **状态** 行。
    """
    path = Path(plan_md_path)
    if not path.exists():
        raise FileNotFoundError(f"plan.md 不存在: {plan_md_path}")

    content = path.read_text(encoding="utf-8")

    tasks_section_start = content.find("## 任务")
    if tasks_section_start == -1:
        raise ValueError("plan.md 中未找到「## 任务」段")

    before_tasks = content[:tasks_section_start]
    tasks_section = content[tasks_section_start:]

    # 1) 更新表格行
    table_row_pat = re.compile(
        rf"^\|\s*{re.escape(task_id)}\s*\|.*\|$",
        re.MULTILINE,
    )
    old_row = table_row_pat.search(tasks_section)
    if old_row:
        cells = [c.strip() for c in old_row.group(0).split("|")[1:-1]]
        if len(cells) >= 4:
            cells[3] = status
        if "分配给" in kwargs and len(cells) >= 3:
            cells[2] = kwargs["分配给"]
        new_row = "| " + " | ".join(cells) + " |"
        tasks_section = tasks_section[: old_row.start()] + new_row + tasks_section[old_row.end():]

    # 2) 更新详情块
    detail_header = f"### {task_id}"
    detail_start = tasks_section.find(detail_header)
    if detail_start != -1:
        next_detail = tasks_section.find("\n### ", detail_start + len(detail_header))
        if next_detail == -1:
            next_detail = len(tasks_section)
        detail_block = tasks_section[detail_start:next_detail]

        status_line_pat = re.compile(r"^(- \*\*状态\*\*[：:][^\S\n]*).*$", re.MULTILINE)
        new_block = status_line_pat.sub(rf"\g<1>{status}", detail_block)

        # 如果有额外字段要更新
        for key, value in kwargs.items():
            kv_pat = re.compile(rf"^(- \*\*{re.escape(key)}\*\*[：:][^\S\n]*).*$", re.MULTILINE)
            new_block = kv_pat.sub(rf"\g<1>{value}", new_block)
            # 如果 key 不存在则追加
            if not kv_pat.search(new_block):
                new_block = new_block.rstrip() + f"\n- **{key}**：{value}\n"

        tasks_section = tasks_section[:detail_start] + new_block + tasks_section[next_detail:]

    path.write_text(before_tasks + tasks_section, encoding="utf-8")


def get_agent_tasks(plan_md_path: str, agent_id: str) -> list[dict]:
    """获取分配给指定 agent 的所有任务。"""
    plan = parse_plan(plan_md_path)
    return [t for t in plan["tasks"] if t.get("assigned_to") == agent_id]


def find_idle_task(plan_md_path: str, agent_id: str) -> Optional[dict]:
    """找到分配给该 agent 的第一个「状态 = 待执行」的任务。"""
    agent_tasks = get_agent_tasks(plan_md_path, agent_id)
    for t in agent_tasks:
        if t.get("status") == TASK_PENDING:
            return t
    return None


# ── 内部工具 ──────────────────────────────────────────────

def _extract_section(content: str, start_header: str, end_header: Optional[str]) -> str:
    """提取两个 ## heading 之间的内容。"""
    start_idx = content.find(start_header)
    if start_idx == -1:
        return ""
    start_idx += len(start_header)
    if end_header:
        end_idx = content.find(end_header, start_idx)
        if end_idx == -1:
            end_idx = len(content)
    else:
        # 找下一个 ## 级标题作为结束
        next_heading = re.search(r"^##\s", content[start_idx:], re.MULTILINE)
        end_idx = start_idx + next_heading.start() if next_heading else len(content)
    return content[start_idx:end_idx]


def _parse_table(md_section: str) -> list[dict[str, str]]:
    """解析 Markdown 表格，返回字典列表。"""
    lines = md_section.strip().splitlines()
    header_line_idx = -1
    separator_idx = -1

    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("|") and "---" in stripped:
            separator_idx = i
            header_line_idx = i - 1
            break

    if header_line_idx < 0 or separator_idx < 0:
        return []

    headers = [h.strip() for h in lines[header_line_idx].split("|")[1:-1]]
    rows: list[dict[str, str]] = []

    for line in lines[separator_idx + 1:]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break
        cells = [c.strip() for c in stripped.split("|")[1:-1]]
        row = {}
        for j, header in enumerate(headers):
            row[header] = cells[j] if j < len(cells) else ""
        if row:
            rows.append(row)

    return rows
