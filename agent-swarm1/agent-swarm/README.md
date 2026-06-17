# Agent Swarm

Multi-Agent Task Orchestration System based on Claude Code as the central decision-maker.

## 项目结构

```
agent-swarm/
├── core/                          # 核心模块
│   ├── models.py                  # Pydantic 数据模型
│   ├── minimax_client.py          # MinMax API 客户端
│   ├── file_operation_proxy.py     # 文件操作代理
│   ├── agent_pool.py              # Agent 池管理
│   ├── task_board.py              # 任务看板
│   ├── agent_task_tracker.py      # 谁在干什么
│   ├── context_compressor.py      # 上下文压缩
│   └── test_module.py             # 测试执行模块
├── gateway/                       # FastAPI 网关
│   ├── main.py                   # 主入口
│   ├── routes/                   # 路由
│   │   ├── tasks.py
│   │   ├── files.py
│   │   └── cluster.py
│   └── skills/
│       ├── who_is_doing_what.py # 任务追踪 Skill
│       └── test_module.py         # 测试执行 Skill
├── agent/                         # Agent 客户端
│   ├── base_agent.py             # Agent 基类
│   ├── minmax_agent.py           # MinMax API 套壳 Agent
│   └── cluster_manager.py         # Agent 集群管理器
├── plan_executor/                 # 计划执行器
│   ├── engine.py                 # 执行引擎
│   ├── registry.py               # 任务注册表
│   ├── dependency_analyzer.py    # 依赖分析
│   ├── dep_queue.py              # 依赖队列
│   ├── retry_queue.py            # 重试队列
│   └── scheduler.py              # 调度器
├── claude_code_skill/             # Claude Code MCP Skill
│   ├── mcp_server.py             # MCP stdio 入口
│   ├── task_orchestrator.py      # 任务编排器
│   ├── skill_definition.py       # Skill 定义
│   └── client.py                 # Gateway 客户端
├── tests/                        # 自动化测试
├── config.py                     # 配置文件
├── requirements.txt
├── start_gateway.py              # 启动 Gateway
├── start_cluster.py              # 启动 Agent 集群
└── smoke_lifecycle.py            # Gateway 生命周期冒烟检查
```

## 安装

```bash
pip install -r requirements.txt
```

## 快速启动

### 1. 启动 Gateway

```bash
python start_gateway.py
```

Gateway 会在 http://localhost:8000 启动

### 2. 启动 Agent 集群

```bash
python start_cluster.py
```

启动 2-6 个 MinMax Agent 实例

### 3. 生命周期冒烟检查

Gateway 启动后可先验证任务创建、回调和状态查询闭环：

```bash
python smoke_lifecycle.py
```

## API 接口

### Gateway API

| 接口 | 说明 |
|------|------|
| `POST /api/v1/tasks` | 创建任务 |
| `POST /api/v1/tasks/{id}/dispatch` | 下发任务 |
| `POST /api/v1/tasks/{id}/callback` | 任务回调 |
| `GET /api/v1/tasks/{id}` | 查询任务 |
| `GET /api/v1/tasks/{id}/result` | 查询任务结果 |
| `GET /api/v1/tasks/report/markdown` | Markdown 进度报告 |
| `GET /api/v1/cluster/status` | 集群状态 |
| `GET /api/v1/cluster/agents` | Agent 列表 |
| `GET /api/v1/cluster/agents/idle` | 空闲 Agent |
| `POST /api/v1/files/submit-plan` | 文件操作 |
| `POST /api/v1/skills/who-is-doing-what` | 任务查询 |
| `POST /api/v1/skills/test-module/run` | 执行测试 |

`/api/v1/cluster/*` 会优先代理 Cluster Manager 的真实运行状态；Cluster 不可用时才回退到 Gateway 进程内的本地池状态。

### 启动后访问

- Gateway: http://localhost:8000
- API Docs: http://localhost:8000/docs

## 核心设计

### 1. MinMax API 客户端

`core/minimax_client.py` - 封装 MinMax API 调用

```python
from core.minimax_client import create_minimax_client

client = create_minimax_client(
    api_key="your-api-key",
    base_url="https://api.minimaxi.com/anthropic",
    model="MiniMax-M2.7-highspeed"
)

result = await client.chat(
    messages=[{"role": "user", "content": "Hello"}]
)
```

### 2. MinMaxAgent

`agent/minmax_agent.py` - 具备上下文持久化、Skill 调用能力的 Agent

- 上下文持久化
- Skill 调用（file_operation, who_is_doing_what, test_module）
- 自动化任务执行循环

### 3. AgentClusterManager

`agent/cluster_manager.py` - 集群管理器

- 启动/停止 Agent 实例
- 任务分配
- 心跳监控
- 动态扩展/收缩

### 4. TestModule

`core/test_module.py` - 测试执行模块

- 支持 pytest, unittest, jest
- 返回测试结果和 Markdown 报告

## 配置

### 环境变量

```bash
# Gateway
export GATEWAY_HOST=0.0.0.0
export GATEWAY_PORT=8000
export GATEWAY_URL=http://localhost:8000

# Cluster HTTP
export CLUSTER_HOST=127.0.0.1
export CLUSTER_PORT=9000
export CLUSTER_URL=http://127.0.0.1:9000

# MinMax API
export MINIMAX_API_KEY=your-api-key
export ANTHROPIC_AUTH_TOKEN=your-api-key
export ANTHROPIC_BASE_URL=https://api.minimaxi.com/anthropic

# Agent 集群
export MIN_POOL_SIZE=2
export MAX_POOL_SIZE=6
export AGENT_IDLE_TIMEOUT=300
export TASK_TIMEOUT=600
export HEARTBEAT_INTERVAL=30
```

### 配置文件

优先通过环境变量覆盖；`config.py` 会统一读取 Gateway、Cluster、Agent 池和超时配置。

## 工作流程

```
Claude Code (决策中枢)
    │
    ├── 拆分任务
    ├── 任务下发到 Gateway
    │
    ▼
Gateway
    │
    ├── 任务存储 (TaskBoard)
    ├── 文件操作 (FileOperationProxy)
    ├── 集群状态 (代理 Cluster Manager)
    │
    ▼
AgentClusterManager
    │
    ├── 分配任务给 ClaudeCodeAgent
    ├── 后台启动 claude -p
    ├── 在独立 workspace 写入文件
    ├── 采集 stdout/stderr/变更文件
    │
    ▼
ClaudeCodeAgent
    │
    ├── 回调 Gateway
    │
    ▼
任务完成 → ContextCompressor 存档
```

Gateway 是任务生命周期的事实来源。Cluster Manager 只负责运行态 Agent 管理，任务完成或失败后通过 `/api/v1/tasks/{id}/callback` 回写 Gateway。

默认执行层是后台 Claude Code CLI。每个子任务会在 `generated_workspaces/<plan_id>/<task_id>/` 下独立执行并真实写入文件；任务结果会记录 `workspace_path`、`changed_files`、`stdout_tail`、`stderr_tail` 和 `exit_code`。如需回退到旧的 MiniMax 文本 Agent，可设置 `AGENT_RUNTIME=minimax`。

常用执行层配置：

```env
AGENT_RUNTIME=claude_code
CLAUDE_CODE_COMMAND=claude
CLAUDE_CODE_ARGS=
AGENT_WORKSPACE_ROOT=./generated_workspaces
AGENT_TASK_TIMEOUT=1800
```

如果你的 Claude Code CLI 在非交互模式需要额外权限参数，可放到 `CLAUDE_CODE_ARGS`。

## Claude Code MCP 配置

```json
{
  "mcpServers": {
    "agent-swarm": {
      "command": "python",
      "args": ["C:/path/to/agent-swarm/claude_code_skill/mcp_server.py"],
      "env": {
        "GATEWAY_URL": "http://localhost:8000"
      }
    }
  }
}
```

常用工具：`create_plan`、`submit_plan`、`get_status`、`wait_completion`、`get_cluster_status`、`list_idle_agents`、`get_markdown_report`、`retry_failed`。计划任务支持 `reviewer_agent_id` 与 `acceptor` 元数据，用于表达“非负责 Agent review、提出者验收”。

## 测试

```bash
python -m pytest
python -m py_compile core/models.py core/task_board.py gateway/routes/tasks.py gateway/routes/cluster.py agent/cluster_manager.py agent/minmax_agent.py claude_code_skill/client.py claude_code_skill/task_orchestrator.py claude_code_skill/mcp_server.py plan_executor/engine.py plan_executor/registry.py start_cluster.py smoke_lifecycle.py
```

测试默认 mock 外部交互，不要求真实 MinMax API Key。

## 当前边界

- 本轮实现目标是本地单机双进程模式：Gateway + Cluster Manager。
- TaskBoard、Tracker 仍为内存态；数据库持久化和分布式部署保留为后续扩展。
- 自动化测试覆盖核心状态流转，真实 LLM 执行链路需要配置 `ANTHROPIC_AUTH_TOKEN` 后进行手工或冒烟验证。

## Agent 协作示例

### 场景：实现用户注册模块

1. **Claude Code** 拆分任务：
   - task_001: 实现 User 模型
   - task_002: 实现 UserRepository
   - task_003: 实现 UserService
   - task_004: 编写单元测试

2. **Agent-1** 执行 task_001
3. **Agent-2** 执行 task_002（等待 task_001 完成）
4. **Agent-3** 执行 task_003（等待 task_002 完成）
5. **Agent-4** 执行 task_004（等待 task_003 完成）

### Agent 间通信

当 Agent-3 需要 Agent-2 的结果时：

```python
# 通过 who_is_doing_what Skill 查询
result = await agent.call_skill(
    "who_is_doing_what",
    "search_by_keyword",
    {"keyword": "UserRepository"}
)
# 返回: {"agent_id": "agent-2", "task_id": "task_002", "status": "completed", "result": {...}}
```
