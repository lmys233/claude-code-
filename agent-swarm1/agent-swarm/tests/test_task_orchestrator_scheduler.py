import pytest

from claude_code_skill.task_orchestrator import SubTask, TaskOrchestrator, TaskPlan


class RecordingGateway:
    def __init__(self):
        self.dispatched = []
        self.statuses = {}

    async def get_task_result(self, task_id):
        if self.statuses.get(task_id) == "completed":
            return {"result": {"ok": True}}
        raise RuntimeError("not completed")

    async def get_task(self, task_id):
        return {"task": {"status": self.statuses.get(task_id, "pending")}}

    async def dispatch_task(self, task_id):
        self.dispatched.append(task_id)
        self.statuses[task_id] = "running"
        return {"status": "ok"}

    async def get_markdown_report(self):
        return "report"


@pytest.mark.asyncio
async def test_dispatch_ready_tasks_only_dispatches_root_tasks_initially():
    gateway = RecordingGateway()
    orchestrator = TaskOrchestrator(gateway)
    plan = TaskPlan(
        plan_id="plan-a",
        original_requirement="demo",
        subtasks=[
            SubTask(task_id="task-1", description="root"),
            SubTask(task_id="task-2", description="child", depends_on=["task-1"]),
        ],
    )

    await orchestrator._dispatch_ready_tasks(plan)

    assert gateway.dispatched == ["task-1"]


@pytest.mark.asyncio
async def test_dispatch_ready_tasks_dispatches_dependency_after_completion():
    gateway = RecordingGateway()
    gateway.statuses["task-1"] = "completed"
    orchestrator = TaskOrchestrator(gateway)
    plan = TaskPlan(
        plan_id="plan-a",
        original_requirement="demo",
        subtasks=[
            SubTask(task_id="task-1", description="root"),
            SubTask(task_id="task-2", description="child", depends_on=["task-1"]),
        ],
    )

    await orchestrator._dispatch_ready_tasks(plan)

    assert gateway.dispatched == ["task-2"]
