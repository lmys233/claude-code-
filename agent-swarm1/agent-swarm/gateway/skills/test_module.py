"""
TestModule Skill Route
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.test_module import get_test_module

router = APIRouter(prefix="/api/v1/skills/test-module", tags=["skills"])


class RunTestsRequest(BaseModel):
    """运行测试请求"""
    test_file: str
    target_module: str = ""
    test_framework: str = "pytest"
    timeout: int = 300
    agent_id: str = ""


@router.post("/run")
async def run_tests(request: RunTestsRequest):
    """
    运行测试

    Agent 调用此接口执行测试
    """
    test_module = get_test_module()

    result = await test_module.run_tests(
        test_file=request.test_file,
        target_module=request.target_module,
        test_framework=request.test_framework,
        timeout=request.timeout
    )

    # 生成 Markdown 报告
    report = await test_module.generate_test_report(result)

    return {
        "status": "ok",
        "test_result": {
            "test_file": result.test_file,
            "status": result.status,
            "total_tests": result.total_tests,
            "passed_tests": result.passed_tests,
            "failed_tests": result.failed_tests,
            "duration": result.duration,
            "error": result.error,
            "executed_at": result.executed_at
        },
        "report": report
    }


@router.get("/report/{test_id}")
async def get_test_report(test_id: str):
    """
    获取测试报告
    """
    # TODO: 存储测试结果到文件，按 test_id 索引
    return {
        "status": "ok",
        "message": "TODO: implement test result storage"
    }
