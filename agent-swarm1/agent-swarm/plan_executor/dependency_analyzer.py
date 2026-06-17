"""
DependencyAnalyzer - 依赖分析器
使用 LLM 分析所有任务之间的依赖关系（新任务之间 + 新任务与已完成任务）
"""

import json
import logging
import re
from typing import Optional

logger = logging.getLogger("plan_executor.analyzer")


class DependencyAnalyzer:
    """
    依赖分析器

    分析所有任务之间的依赖关系（新任务之间 + 新任务与已完成任务）
    依赖关系包括：输入/输出依赖、数据流依赖、概念依赖
    """

    # LLM Prompt - 使用 CoT 模式思考，尽量节约 token
    PROMPT_TEMPLATE = """## 任务
分析所有任务之间的依赖关系。依赖是指：任务A的输出是任务B的输入，或任务B需要任务A的产出才能执行。

## 思考模式（Chain of Thought）
对每个新任务，逐个分析：
1. 这个任务需要什么输入？（数据、文件、前置模块的产出）
2. 哪些已完成任务的输出可以作为输入？
3. 哪些其他新任务的输出可以作为输入？
4. 如果任务间有数据流或概念上的依赖，也要标记

## 所有任务（格式：id: 任务描述或结果摘要）

### 已完成的任务
{completed}

### 新任务
{new_tasks}

## 输出格式（严格 JSON）
```json
{{
  "dependencies": [
    {{"task_id": "task_003", "depends_on": ["task_001", "task_002"]}},
    {{"task_id": "task_004", "depends_on": ["task_003"]}}
  ]
}}
```

## 规则
- 只标记有依赖的任务，无依赖的不出现
- depends_on 使用 task_id
- 依赖可以是已完成任务，也可以是其他新任务
- 节约 token：描述不超过 50 字
"""

    def __init__(self, llm_client=None):
        """
        Args:
            llm_client: LLM 客户端，如果没有则使用简单匹配
        """
        self._llm = llm_client

    async def analyze(
        self,
        new_tasks: list[dict],
        completed_tasks: list[dict],
    ) -> list[dict]:
        """
        分析所有任务之间的依赖关系

        Args:
            new_tasks: 新任务 [{"task_id": "...", "description": "..."}, ...]
            completed_tasks: 已完成任务 [{"task_id": "...", "result_summary": "..."}, ...]

        Returns:
            list[dict]: 依赖关系 [{"task_id": "...", "depends_on": [...]}, ...]
        """
        if not new_tasks:
            logger.info("[Analyzer] 无新任务，跳过依赖分析")
            return []

        # 构建上下文
        completed_str = "\n".join(
            f"- {t['task_id']}: {t.get('result_summary', '')[:50]}"
            for t in completed_tasks
        ) if completed_tasks else "- （无已完成任务）"

        new_str = "\n".join(
            f"- {t['task_id']}: {t.get('description', '')[:50]}"
            for t in new_tasks
        )

        logger.info(
            f"[Analyzer] 开始依赖分析，已完成任务: {len(completed_tasks)}，新任务: {len(new_tasks)}"
        )

        # 如果有 LLM 客户端，使用 LLM 分析
        if self._llm:
            return await self._analyze_with_llm(completed_str, new_str, new_tasks)
        else:
            # 简单匹配（关键词匹配）
            return self._analyze_simple(completed_str, new_str, new_tasks, completed_tasks)

    async def _analyze_with_llm(
        self,
        completed_str: str,
        new_str: str,
        new_tasks: list[dict],
    ) -> list[dict]:
        """使用 LLM 分析"""
        prompt = self.PROMPT_TEMPLATE.format(
            completed=completed_str,
            new_tasks=new_str,
        )

        logger.info(f"[Analyzer] 调用 LLM 分析依赖")

        try:
            messages = [{"role": "user", "content": prompt}]
            result = await self._llm.chat(messages=messages)
            content = result.get("content", "")

            # 提取 JSON
            json_str = self._extract_json(content)
            if json_str:
                data = json.loads(json_str)
                deps = data.get("dependencies", [])
                logger.info(f"[Analyzer] LLM 分析完成，依赖关系: {deps}")
                return deps
            else:
                logger.warning("[Analyzer] LLM 返回中未找到 JSON，使用简单匹配")
                return self._analyze_simple(completed_str, new_str, new_tasks, [])

        except Exception as e:
            logger.error(f"[Analyzer] LLM 分析失败: {e}，使用简单匹配")
            return self._analyze_simple(completed_str, new_str, new_tasks, [])

    def _analyze_simple(
        self,
        completed_str: str,
        new_str: str,
        new_tasks: list[dict],
        completed_tasks: list[dict],
    ) -> list[dict]:
        """
        简单依赖分析

        基于关键词匹配，简单判断是否有依赖
        仅在无 LLM 时作为兜底
        """
        logger.info("[Analyzer] 使用简单匹配分析依赖")

        # 构建所有已知任务的关键词
        all_known = {}
        for t in completed_tasks:
            words = set(re.findall(r"[a-zA-Z_]+", t.get('result_summary', '')))
            all_known[t['task_id']] = words

        # 新任务之间的依赖分析
        new_task_ids = [t['task_id'] for t in new_tasks]
        dependencies = []

        for task in new_tasks:
            task_id = task["task_id"]
            desc = task.get("description", "")
            words = set(re.findall(r"[a-zA-Z_]+", desc))

            depends_on = []

            # 检查对已完成任务的依赖
            for comp_id, comp_words in all_known.items():
                overlap = words & comp_words
                if len(overlap) >= 2:
                    depends_on.append(comp_id)

            # 检查对新任务之间其他任务的依赖
            for other_task in new_tasks:
                if other_task["task_id"] == task_id:
                    continue
                other_words = set(re.findall(r"[a-zA-Z_]+", other_task.get("description", "")))
                overlap = words & other_words
                if len(overlap) >= 3:  # 新任务间要求更高重叠
                    depends_on.append(other_task["task_id"])

            if depends_on:
                dependencies.append({
                    "task_id": task_id,
                    "depends_on": list(set(depends_on)),  # 去重
                })

        logger.info(f"[Analyzer] 简单分析完成，依赖关系: {dependencies}")
        return dependencies

    @staticmethod
    def _extract_json(content: str) -> str | None:
        """从 LLM 返回内容中提取 JSON"""
        # 尝试 ```json ... ``` 格式
        match = re.search(r"```json\s*(.*?)\s*```", content, re.DOTALL)
        if match:
            return match.group(1)

        # 尝试 ``` ... ``` 格式
        match = re.search(r"```\s*(.*?)\s*```", content, re.DOTALL)
        if match:
            return match.group(1)

        # 尝试直接解析
        try:
            json.loads(content)
            return content
        except:
            pass

        return None
