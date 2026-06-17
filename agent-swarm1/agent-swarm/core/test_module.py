"""
TestModule - 测试执行模块
接收 Agent 生成的测试集，执行测试，返回结果
"""

import asyncio
import json
import subprocess
import tempfile
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from core.models import SkillResponse


@dataclass
class TestResult:
    """测试结果"""
    test_file: str
    target_module: str
    status: str  # passed | failed | error
    total_tests: int
    passed_tests: int
    failed_tests: int
    duration: float  # 秒
    output: str  # 测试输出
    error: Optional[str] = None
    executed_at: str = None

    def __post_init__(self):
        if self.executed_at is None:
            self.executed_at = datetime.now().isoformat()


class TestModule:
    """
    测试执行模块

    支持的测试类型：
    1. Python pytest
    2. Java JUnit (通过 mvn test)
    3. JavaScript Jest
    4. 通用 shell 脚本

    Agent 工作流程：
    1. 生成测试文件
    2. 调用 TestModule 执行测试
    3. 根据结果决定下一步
    """

    def __init__(self, workspace_path: str = "./test_workspace"):
        self.workspace_path = workspace_path
        os.makedirs(workspace_path, exist_ok=True)

    async def run_tests(
        self,
        test_file: str,
        target_module: str,
        test_framework: str = "pytest",
        timeout: int = 300
    ) -> TestResult:
        """
        执行测试

        Args:
            test_file: 测试文件路径
            target_module: 被测模块路径
            test_framework: 测试框架 (pytest | unittest | jest | shell)
            timeout: 超时时间(秒)

        Returns:
            TestResult: 测试结果
        """
        start_time = asyncio.get_event_loop().time()

        try:
            if test_framework == "pytest":
                result = await self._run_pytest(test_file, timeout)
            elif test_framework == "unittest":
                result = await self._run_unittest(test_file, timeout)
            elif test_framework == "jest":
                result = await self._run_jest(test_file, timeout)
            elif test_framework == "shell":
                result = await self._run_shell(test_file, timeout)
            else:
                result = TestResult(
                    test_file=test_file,
                    target_module=target_module,
                    status="error",
                    total_tests=0,
                    passed_tests=0,
                    failed_tests=0,
                    duration=0,
                    output="",
                    error=f"Unknown test framework: {test_framework}"
                )
        except asyncio.TimeoutError:
            result = TestResult(
                test_file=test_file,
                target_module=target_module,
                status="error",
                total_tests=0,
                passed_tests=0,
                failed_tests=0,
                duration=timeout,
                output="",
                error=f"Test execution timeout after {timeout}s"
            )
        except Exception as e:
            result = TestResult(
                test_file=test_file,
                target_module=target_module,
                status="error",
                total_tests=0,
                passed_tests=0,
                failed_tests=0,
                duration=asyncio.get_event_loop().time() - start_time,
                output="",
                error=str(e)
            )

        return result

    async def _run_pytest(self, test_file: str, timeout: int) -> TestResult:
        """执行 pytest 测试"""
        cmd = ["python", "-m", "pytest", test_file, "-v", "--tb=short"]

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.workspace_path
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            raise asyncio.TimeoutError()

        output = stdout.decode() + "\n" + stderr.decode()

        # 解析 pytest 输出
        return self._parse_pytest_output(test_file, output, process.returncode)

    async def _run_unittest(self, test_file: str, timeout: int) -> TestResult:
        """执行 unittest 测试"""
        cmd = ["python", "-m", "unittest", test_file, "-v"]

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.workspace_path
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            raise asyncio.TimeoutError()

        output = stdout.decode() + "\n" + stderr.decode()

        return self._parse_unittest_output(test_file, output, process.returncode)

    async def _run_jest(self, test_file: str, timeout: int) -> TestResult:
        """执行 Jest 测试"""
        cmd = ["npx", "jest", test_file, "--verbose"]

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.workspace_path
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            raise asyncio.TimeoutError()

        output = stdout.decode() + "\n" + stderr.decode()

        return self._parse_jest_output(test_file, output, process.returncode)

    async def _run_shell(self, test_script: str, timeout: int) -> TestResult:
        """执行 shell 脚本"""
        process = await asyncio.create_subprocess_exec(
            "bash",
            test_script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.workspace_path
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            raise asyncio.TimeoutError()

        output = stdout.decode() + "\n" + stderr.decode()

        duration = 0  # 需要计算

        return TestResult(
            test_file=test_script,
            target_module="",
            status="passed" if process.returncode == 0 else "failed",
            total_tests=1,
            passed_tests=1 if process.returncode == 0 else 0,
            failed_tests=0 if process.returncode == 0 else 1,
            duration=duration,
            output=output
        )

    def _parse_pytest_output(self, test_file: str, output: str, returncode: int) -> TestResult:
        """解析 pytest 输出"""
        # 提取测试统计
        # 格式: "X passed, Y failed in Zs"
        import re

        total = 0
        passed = 0
        failed = 0
        duration = 0

        # 统计通过/失败
        passed_match = re.findall(r'(\d+) passed', output)
        failed_match = re.findall(r'(\d+) failed', output)

        if passed_match:
            passed = int(passed_match[-1])
        if failed_match:
            failed = int(failed_match[-1])

        total = passed + failed

        # 提取耗时
        duration_match = re.search(r'in ([\d.]+)s', output)
        if duration_match:
            duration = float(duration_match.group(1))

        # 判断状态
        if returncode == 0 and failed == 0:
            status = "passed"
        elif returncode != 0 and failed > 0:
            status = "failed"
        else:
            status = "error"

        return TestResult(
            test_file=test_file,
            target_module="",
            status=status,
            total_tests=total,
            passed_tests=passed,
            failed_tests=failed,
            duration=duration,
            output=output
        )

    def _parse_unittest_output(self, test_file: str, output: str, returncode: int) -> TestResult:
        """解析 unittest 输出"""
        import re

        # 格式: "Ran X tests in Ys"
        total_match = re.search(r'Ran (\d+) tests?', output)
        total = int(total_match.group(1)) if total_match else 0

        # unittest 不直接显示通过/失败数，需要解析输出
        passed = 0
        failed = 0

        if "FAILED" in output:
            failed_match = re.findall(r'FAIL: \w+ \((\w+)\)', output)
            failed = len(failed_match)
        if "OK" in output:
            passed = total - failed

        return TestResult(
            test_file=test_file,
            target_module="",
            status="passed" if returncode == 0 else "failed",
            total_tests=total,
            passed_tests=passed,
            failed_tests=failed,
            duration=0,
            output=output
        )

    def _parse_jest_output(self, test_file: str, output: str, returncode: int) -> TestResult:
        """解析 Jest 输出"""
        import re

        # 格式: "Tests: X passed, Y failed, Z total"
        total_match = re.search(r'Tests:.*?(\d+) total', output)
        passed_match = re.search(r'Tests:.*?(\d+) passed', output)
        failed_match = re.search(r'Tests:.*?(\d+) failed', output)

        total = int(total_match.group(1)) if total_match else 0
        passed = int(passed_match.group(1)) if passed_match else 0
        failed = int(failed_match.group(1)) if failed_match else 0

        return TestResult(
            test_file=test_file,
            target_module="",
            status="passed" if returncode == 0 and failed == 0 else "failed",
            total_tests=total,
            passed_tests=passed,
            failed_tests=failed,
            duration=0,
            output=output
        )

    async def generate_test_report(self, result: TestResult) -> str:
        """生成 Markdown 测试报告"""
        status_icon = {
            "passed": "✅",
            "failed": "❌",
            "error": "⚠️"
        }

        lines = [
            f"# 测试报告",
            "",
            f"**状态**: {status_icon.get(result.status, '❓')} {result.status.upper()}",
            f"**测试文件**: {result.test_file}",
            f"**执行时间**: {result.executed_at}",
            f"**耗时**: {result.duration:.2f}s",
            "",
            f"## 测试统计",
            "",
            f"| 类别 | 数量 |",
            f"|------|------|",
            f"| 总测试数 | {result.total_tests} |",
            f"| 通过 | {result.passed_tests} |",
            f"| 失败 | {result.failed_tests} |",
            ""
        ]

        if result.error:
            lines.extend([
                f"## 错误",
                "",
                f"```",
                f"{result.error}",
                f"```",
                ""
            ])

        lines.extend([
            f"## 输出",
            "",
            f"```",
            f"{result.output[:2000]}",  # 限制长度
            f"```"
        ])

        return "\n".join(lines)


# 全局单例
_test_module: Optional[TestModule] = None


def get_test_module() -> TestModule:
    """获取测试模块单例"""
    global _test_module
    if _test_module is None:
        _test_module = TestModule()
    return _test_module
