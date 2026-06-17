import pytest


@pytest.fixture(autouse=True)
def reset_in_memory_singletons():
    """Keep tests isolated from module-level in-memory state."""
    import core.agent_pool as agent_pool
    import core.agent_task_tracker as agent_task_tracker
    import core.task_board as task_board

    task_board._board = None
    agent_task_tracker._tracker = None
    agent_pool._pool = None
    yield
    task_board._board = None
    agent_task_tracker._tracker = None
    agent_pool._pool = None
