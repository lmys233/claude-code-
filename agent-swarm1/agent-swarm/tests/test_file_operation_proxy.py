import pytest

from core.file_operation_proxy import FileOperationProxy
from core.models import FileRequest, FileRequestType


def test_file_operation_proxy_rejects_paths_outside_registry(tmp_path):
    proxy = FileOperationProxy(base_save_dir=str(tmp_path / "registry"))

    with pytest.raises(ValueError):
        proxy._resolve_safe_path(str(tmp_path / "outside.txt"))


def test_file_operation_proxy_resolves_relative_paths_inside_registry(tmp_path):
    proxy = FileOperationProxy(base_save_dir=str(tmp_path / "registry"))

    resolved = proxy._resolve_safe_path("README.md")

    assert resolved.endswith("registry\\README.md") or resolved.endswith("registry/README.md")


@pytest.mark.asyncio
async def test_file_operation_proxy_locks_canonical_path(tmp_path):
    proxy = FileOperationProxy(base_save_dir=str(tmp_path / "registry"))
    request = FileRequest(
        request_id="req-1",
        request_type=FileRequestType.WRITE,
        file_path="./README.md",
        content="hello",
        task_id="task-1",
        agent_id="agent-1",
    )

    await proxy._process_request(request)

    assert request.file_path == proxy._resolve_safe_path("README.md")
import pytest

from core.file_operation_proxy import FileOperationProxy


def test_file_operation_proxy_rejects_paths_outside_registry(tmp_path):
    proxy = FileOperationProxy(base_save_dir=str(tmp_path / "registry"))

    with pytest.raises(ValueError):
        proxy._resolve_safe_path(str(tmp_path / "outside.txt"))


def test_file_operation_proxy_resolves_relative_paths_inside_registry(tmp_path):
    proxy = FileOperationProxy(base_save_dir=str(tmp_path / "registry"))

    resolved = proxy._resolve_safe_path("README.md")

    assert resolved.endswith("registry\\README.md") or resolved.endswith("registry/README.md")
