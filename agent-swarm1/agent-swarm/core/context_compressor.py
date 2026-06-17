"""
ContextCompressor - 上下文压缩器
任务完成后压缩上下文并持久化为 md 文件
"""

import json
import os
from datetime import datetime
from typing import Optional

from .models import CompressedContext, TaskStatus


class ContextCompressor:
    """
    上下文压缩器

    压缩策略：
    1. 剔除中间推理过程，只保留关键决策点
    2. 保留输入输出摘要
    3. 保留错误记录（不含敏感信息）
    4. 生成任务图谱快照

    持久化格式：task_contexts/{task_id}.md
    """

    def __init__(self, base_path: str = "./task_contexts"):
        self.base_path = base_path
        os.makedirs(base_path, exist_ok=True)

    def compress(
        self,
        task_id: str,
        task_type: str,
        status: TaskStatus,
        created_at: str,
        completed_at: Optional[str],
        input_data: dict,
        output_data: Optional[dict],
        error: Optional[str],
        subtask_graph: dict,
        dependents: list[str]
    ) -> CompressedContext:
        """
        压缩任务上下文
        """
        # 计算耗时
        duration = None
        if created_at and completed_at:
            try:
                start = datetime.fromisoformat(created_at)
                end = datetime.fromisoformat(completed_at)
                duration = (end - start).total_seconds()
            except ValueError:
                duration = None

        # 压缩输入
        input_summary = self._summarize(input_data)

        # 压缩输出
        output_summary = self._summarize(output_data) if output_data else {}

        # 压缩错误
        error_record = None
        if error:
            error_record = {
                "summary": error[:500] if len(error) > 500 else error,
                "truncated": len(error) > 500
            }

        return CompressedContext(
            task_id=task_id,
            task_type=task_type,
            status=status,
            created_at=created_at,
            completed_at=completed_at,
            duration=duration,
            input_summary=input_summary,
            output_summary=output_summary,
            error_record=error_record,
            subtask_graph=subtask_graph,
            dependents=dependents
        )

    def _summarize(self, data: dict, max_depth: int = 3, max_items: int = 10) -> dict:
        """
        压缩数据为摘要
        """
        if not data:
            return {}

        if max_depth <= 0:
            return {"_summary": "..."}

        result = {}
        items_count = 0

        for key, value in data.items():
            if items_count >= max_items:
                result["_truncated"] = True
                break

            items_count += 1

            if isinstance(value, dict):
                result[key] = self._summarize(value, max_depth - 1)
            elif isinstance(value, list):
                if len(value) > 5:
                    result[key] = {
                        "_type": "list",
                        "_length": len(value),
                        "_preview": value[:3]
                    }
                else:
                    result[key] = value
            elif isinstance(value, str) and len(value) > 200:
                result[key] = {
                    "_type": "string",
                    "_length": len(value),
                    "_preview": value[:100] + "..."
                }
            else:
                result[key] = value

        return result

    def persist_to_markdown(self, context: CompressedContext) -> str:
        """
        持久化为 md 文件
        """
        filepath = os.path.join(self.base_path, f"{context.task_id}.md")

        # 构建错误记录文本
        error_text = "无"
        if context.error_record:
            error_text = context.error_record.get("summary", "未知错误")
            if context.error_record.get("truncated"):
                error_text += "\n\n_错误信息被截断_"

        # 构建子任务图谱文本
        graph_text = self._format_graph(context.subtask_graph)

        # 构建依赖文本
        dep_text = ", ".join(context.dependents) if context.dependents else "无"

        # 构建输出摘要文本
        output_text = json.dumps(context.output_summary, indent=2, ensure_ascii=False)
        if len(output_text) > 500:
            output_text = output_text[:500] + "\n\n_输出信息被截断_"

        content = f"""# Task Context: {context.task_id}

## 元数据

| 字段 | 值 |
|------|-----|
| **任务ID** | {context.task_id} |
| **任务类型** | {context.task_type} |
| **状态** | {context.status.value} |
| **创建时间** | {context.created_at} |
| **完成时间** | {context.completed_at or "进行中"} |
| **耗时** | {f"{context.duration:.2f}s" if context.duration else "N/A"} |

## 输入摘要

```json
{json.dumps(context.input_summary, indent=2, ensure_ascii=False)}
```

## 输出摘要

```json
{output_text}
```

## 错误记录

{error_text}

## 子任务拓扑

{graph_text}

## 依赖本任务的后置任务

{dep_text}

---

_此文件由 ContextCompressor 自动生成_
_生成时间: {datetime.now().isoformat()}_
"""

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)

        return filepath

    def _format_graph(self, graph: dict) -> str:
        """格式化子任务图谱"""
        if not graph:
            return "_无子任务_"

        lines = ["```mermaid", "graph TD"]
        for node, deps in graph.items():
            if deps:
                for dep in deps:
                    lines.append(f"    {dep} --> {node}")
            else:
                lines.append(f"    {node}")
        lines.append("```")

        return "\n".join(lines)

    def read_context(self, task_id: str) -> Optional[CompressedContext]:
        """
        读取已保存的上下文
        """
        filepath = os.path.join(self.base_path, f"{task_id}.md")

        if not os.path.exists(filepath):
            return None

        # 简单解析，从 md 文件中提取关键信息
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()

        # 解析状态
        status = TaskStatus.PENDING
        if "✅ 已完成" in content or "**状态** | ✅" in content:
            status = TaskStatus.COMPLETED
        elif "❌ 失败" in content:
            status = TaskStatus.FAILED

        return CompressedContext(
            task_id=task_id,
            task_type="",
            status=status,
            created_at="",
            completed_at=""
        )

    def list_context_files(self) -> list[str]:
        """列出所有上下文文件"""
        if not os.path.exists(self.base_path):
            return []

        return [
            f.replace('.md', '')
            for f in os.listdir(self.base_path)
            if f.endswith('.md')
        ]


# 全局单例
_compressor: Optional[ContextCompressor] = None


def get_context_compressor() -> ContextCompressor:
    """获取上下文压缩器单例"""
    global _compressor
    if _compressor is None:
        _compressor = ContextCompressor()
    return _compressor
