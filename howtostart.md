# Agent Swarm 启动指南

本文说明如何在本机启动 `agent-swarm` 项目。

## 1. 进入项目目录

```powershell
cd "c:\Users\Administrator\Desktop\claude code+蜂群\agent-swarm"
```

## 2. 安装依赖

```powershell
python -m pip install -r requirements.txt
```

## 3. 配置环境变量

在 `agent-swarm\.env` 中写入以下配置：

```env
MINIMAX_API_KEY=你的API_KEY
ANTHROPIC_AUTH_TOKEN=你的API_KEY
ANTHROPIC_BASE_URL=https://api.minimaxi.com/anthropic

GATEWAY_HOST=0.0.0.0
GATEWAY_PORT=8000
GATEWAY_URL=http://localhost:8000

CLUSTER_HOST=127.0.0.1
CLUSTER_PORT=9000
CLUSTER_URL=http://127.0.0.1:9000

MIN_POOL_SIZE=2
MAX_POOL_SIZE=6
AGENT_IDLE_TIMEOUT=300
TASK_TIMEOUT=600
HEARTBEAT_INTERVAL=30

AGENT_RUNTIME=claude_code
CLAUDE_CODE_COMMAND=claude
CLAUDE_CODE_ARGS=
AGENT_WORKSPACE_ROOT=./generated_workspaces
AGENT_TASK_TIMEOUT=1800
```

其中建议优先设置 `MINIMAX_API_KEY`，也兼容 `ANTHROPIC_API_KEY` 和 `ANTHROPIC_AUTH_TOKEN`。如果你的 MinMax/Anthropic 兼容接口地址不同，也要同步修改 `ANTHROPIC_BASE_URL`。

默认 `AGENT_RUNTIME=claude_code`，Cluster 会后台启动 Claude Code CLI 执行任务并把文件写入 `generated_workspaces/<plan_id>/<task_id>/`。如果要回退到旧的 MiniMax 文本 Agent，可改为 `AGENT_RUNTIME=minimax`。

## 4. 启动 Gateway

打开第一个终端，在 `agent-swarm` 目录执行：

```powershell
python start_gateway.py
```

启动后可访问：

- Gateway: `http://localhost:8000`
- API Docs: `http://localhost:8000/docs`

## 5. 启动 Agent 集群

打开第二个终端，在 `agent-swarm` 目录执行：

```powershell
python start_cluster.py
```

Cluster 默认监听 `http://127.0.0.1:9000`，并连接 Gateway `http://localhost:8000`。

## 6. 验证启动是否成功

Gateway 启动后，可执行生命周期冒烟检查：

```powershell
python smoke_lifecycle.py
```

看到类似输出即表示 Gateway 的任务创建、回调、状态更新链路正常：

```text
Smoke lifecycle passed for smoke_task_001
```

也可以打开 `http://localhost:8000/docs`，手动调用：

- `GET /health`
- `GET /api/v1/cluster/status`
- `GET /api/v1/tasks/report/markdown`

## 7. Claude/Cursor MCP 配置入口

如果要作为 MCP 工具接入 Claude/Cursor，入口文件是：

```powershell
python claude_code_skill/mcp_server.py
```

常用 MCP 工具流程：

1. `get_cluster_status`：检查集群状态。
2. `create_plan`：把需求拆成子任务。
3. `submit_plan`：提交计划并下发任务。
4. `get_status` 或 `get_markdown_report`：查看进度。
5. `retry_failed`：重试失败任务。

## 8. 常见问题

### `start_cluster.py` 提示缺少 `ANTHROPIC_AUTH_TOKEN`

检查 `agent-swarm\.env` 是否存在，并确认写入了：

```env
MINIMAX_API_KEY=你的API_KEY
```

### Gateway 能启动，但集群状态为空

确认第二个终端已执行：

```powershell
python start_cluster.py
```

并确认 `.env` 中的 `CLUSTER_URL` 与 Cluster 启动地址一致。

### 端口被占用

修改 `.env` 中的端口：

```env
GATEWAY_PORT=8001
GATEWAY_URL=http://localhost:8001
CLUSTER_PORT=9001
CLUSTER_URL=http://127.0.0.1:9001
```

然后重新启动 Gateway 和 Cluster。
