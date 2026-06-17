创建一个团队来实现 agent-swarm v2 重写。架构已确认：方案 A（plan.md 驱动），Gateway + Cluster 重写，MCP Server 适配。

## 项目背景

agent-swarm 是一个多 Agent 编排系统。主 Claude Code 通过 MCP Server 将复杂任务拆分并下发给 Gateway，Gateway 写入 plan.md，Cluster 管理 3 个固定前台 Claude Code Agent 执行编码任务。plan.md 是唯一真相源。

## 源码目录结构

agent-swarm/
├── claude_code_skill/          # MCP Server (已有，需适配)
│   ├── mcp_server.py
│   ├── client.py
│   ├── task_orchestrator.py
│   └── skill_definition.py
├── gateway/                    # Gateway 服务 (新建)
│   ├── __init__.py
│   ├── main.py                 # FastAPI 入口
│   ├── routes/tasks.py         # /api/v1/tasks/* 路由
│   ├── models.py               # Pydantic 数据模型
│   └── plan_writer.py          # plan.md 读写
├── cluster/                    # Cluster 服务 (新建)
│   ├── __init__.py
│   ├── main.py                 # Cluster 入口
│   ├── agent_launcher.py       # Claude Code 终端启动器
│   ├── dispatcher.py           # 任务派发
│   └── monitor.py              # Agent 进程监控
├── shared/                     # 共享模块 (新建)
│   ├── __init__.py
│   ├── config.py               # 全局配置 (env 读取)
│   └── plan_reader.py          # plan.md 解析
├── start_cluster.py            # 启动 Cluster + Agent (重写)
├── start_gateway.py            # 启动 Gateway (重写)
└── 初版设计.md                  # 设计文档 (参考)

## 团队分工

### teammate-1: shared 模块 + Gateway 服务
负责 shared/ 和 gateway/ 全部代码。

shared/config.py:
- 从 .env 读取 GATEWAY_HOST/PORT、CLUSTER_HOST/PORT、AGENT_POOL_SIZE(默认3)、CLAUDE_CODE_COMMAND、GATEWAY_API_KEY、AGENT_WORKSPACE_ROOT
- 提供 config 对象或模块级常量

shared/plan_reader.py:
- parse_plan(plan_md_path) → dict: 解析 plan.md，返回 system 字段 + 任务列表
- update_task_status(plan_md_path, task_id, status, **kwargs): 更新某个任务的状态
- get_agent_tasks(plan_md_path, agent_id) → list: 获取分配给该 agent 的任务
- find_idle_task(plan_md_path, agent_id) → dict|None: 找到分配给该 agent 的第一个「待执行」任务

gateway/main.py:
- FastAPI app，host/port 从 shared.config 读取
- 挂载 routes/tasks.py 的路由
- 启动时打印 Gateway 地址

gateway/models.py:
- CreatePlanRequest: requirement, subtasks(list), workspace_root
- CreatePlanResponse: plan_id, plan_md_path
- SubmitPlanResponse: plan_id, status
- PlanStatusResponse: plan_id, tasks(list of task status)
- ClusterStatusResponse: pool_size, agents(list of agent status)

gateway/routes/tasks.py:
- POST /api/v1/plans — 接收任务需求，生成 plan_id，调用 plan_writer 创建目录树和 plan.md，返回 plan_id
- POST /api/v1/plans/{plan_id}/submit — 通知 Cluster 有新任务（HTTP 调用 Cluster）
- GET /api/v1/plans/{plan_id}/status — 读 plan.md 返回进度
- GET /api/v1/cluster/status — 转发 Cluster 状态

gateway/plan_writer.py:
- create_plan_tree(workspace_root, plan_id, requirement, subtasks) → plan_md_path
  在 <workspace_root>/agent-swarm/<plan_id>/ 下创建完整目录树和 plan.md
- plan.md 格式严格按初版设计.md 中的模板

### teammate-2: Cluster 服务 + 启动脚本
负责 cluster/ 全部代码 + start_cluster.py + start_gateway.py。

cluster/main.py:
- 启动时读取 shared.config
- 初始化 AgentLauncher + Dispatcher + Monitor
- 启动 HTTP server（uvicorn），提供内部接口
- POST /dispatch — Gateway 通知有新任务（agent_id + task_id）
- GET /status — 返回 agent 池状态
- 启动时自动拉起 AGENT_POOL_SIZE 个 Claude Code Agent

cluster/agent_launcher.py:
- AgentLauncher 类
- launch_agent(agent_id, workspace_root, plan_artifact_root) → subprocess.Popen
  在 Windows 上执行: start "agent-{id}" cmd /k "{CLAUDE_CODE_COMMAND}"
  通过 --system-prompt 或项目根 CLAUDE.md 注入 bootstrap prompt
- kill_agent(agent_id)
- restart_agent(agent_id)
- 关键：launch 时需要传入 bootstrap prompt，告诉 agent 它的角色和工作方式

cluster/dispatcher.py:
- Dispatcher 类
- dispatch(plan_md_path, agent_id, task_id): 在 plan.md 中标记该任务分配给该 agent
- get_pending_tasks(plan_md_path) → list: 获取所有待执行任务
- assign_to_idle_agent(plan_md_path, idle_agent_ids) → dict|None: 将待执行任务分配给空闲 agent

cluster/monitor.py:
- Monitor 类
- 轮询检查每个 agent 进程是否存活（通过 subprocess.poll()）
- 如果 agent 崩溃/退出，自动 restart
- track_agent(agent_id, process)
- get_agent_status(agent_id) → str (running/dead/idle)

start_cluster.py:
- 加载 .env
- 导入并运行 cluster/main.py

start_gateway.py:
- 加载 .env
- 导入并运行 gateway/main.py

### teammate-3: MCP Server 适配
负责修改 claude_code_skill/ 中的文件，适配新的 Gateway API。

需要改的地方：
- mcp_server.py: 移除对 plan_executor、core.plan_artifacts、agent.cluster_manager 等已删除模块的引用
- client.py: 适配新的 Gateway API 路由（/api/v1/plans 等），移除 gateway.auth 依赖，改用 shared.config 中的 GATEWAY_API_KEY
- task_orchestrator.py: 移除 core.plan_artifacts 引用，改用 shared.plan_reader
- skill_definition.py: 更新工具描述以匹配新 API

具体来说：
- client.py 中的方法需要适配新路由：
  - create_tasks → POST /api/v1/plans
  - dispatch_task → POST /api/v1/plans/{plan_id}/submit
  - get_task_status → GET /api/v1/plans/{plan_id}/status
  - get_cluster_status → GET /api/v1/cluster/status
  - get_idle_agents → GET /api/v1/cluster/status (从返回中过滤)
  - get_markdown_report → GET /api/v1/plans/{plan_id}/status?format=markdown

- mcp_server.py:
  - 移除 PLAN_EXECUTOR_TOOLS 和相关 PE 方法
  - 移除 PlanExecutor 导入
  - _create_plan 不再调用 write_plan_tree（由 Gateway 负责）
  - _get_agent_progress 不再读 agent_context（或改为读 plan.md）
  - 保持 MCP JSON-RPC 协议不变

## 关键约束

1. plan.md 是唯一真相源 — 所有任务状态读写都走 plan.md
2. Agent bootstrap prompt 需要在 agent_launcher.py 中拼接，格式参考初版设计.md
3. 中文为主 — 用户可见输出用中文，代码标识符用英文
4. 不可变性 — 使用 frozen dataclass 或 NamedTuple
5. 错误处理 — 不能静默吞错，API 返回统一格式 {"success": bool, "data": ..., "error": ...}
6. 扩展性 — Gateway 和 Cluster 之间解耦，后续可独立升级

## plan.md 模板

```markdown
## system

- WorkspaceRoot: {workspace_root}
- PlanArtifactRoot: {workspace_root}/agent-swarm/{plan_id}
- 规则：所有读写、bash、依赖安装必须限制在 WorkspaceRoot 内
- 规则：仅允许执行已分配给你的 task_id；禁止执行未分配任务
- 规则：由你执行的任务，仅在实际完成后将对应任务状态更新为「已完成」；失败写「失败」与 error；禁止虚报完成

## 任务

| task_id | 描述 | 分配给 | 状态 |
|---------|------|--------|------|
{tasks}

{task_details}
```

## Agent Bootstrap Prompt

```text
你是 Agent Swarm 中的 {agent_id}。你的工作方式：

1. 打开并阅读 {plan_artifact_root}/plan.md，重点关注「## system」中的规则
2. 在「## 任务」中，找到所有「分配给」= {agent_id} 且「状态」= 待执行 的任务
3. 选择一个任务开始执行（多轮编码、测试、调试），产出写入 {plan_artifact_root}/outputs/<task_id>/
4. 完成后，将 plan.md 中该任务的状态更新为「已完成」，填写产出路径和完成时间
5. 重复步骤 2-4，直到没有待执行的任务
6. 如果长时间没有待执行任务，回复 "agent {agent_id} 空闲，等待新任务"

严肃规则：
- 禁止在未完成任务或任务失败时标记「已完成」
- 误标视为严重协议违反
- 遇到无法解决的错误，将状态标记为「失败」并写明 error 信息
```

## 团队协作方式

三个 teammate 可以并行工作：
- teammate-1 和 teammate-2 共享 shared/ 模块的接口约定（先对齐 config 和 plan_reader 的 API）
- teammate-3 依赖 teammate-1 确定 Gateway API 路由后才能完成适配

建议顺序：
1. 三个 teammate 先一起对齐 shared/ 接口（config key 清单 + plan_reader 函数签名）
2. teammate-1 和 teammate-2 并行实现 Gateway 和 Cluster
3. teammate-3 在 teammate-1 完成 Gateway 路由后接入适配
