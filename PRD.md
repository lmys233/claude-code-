# Agent Swarm - 多Agent任务编排系统 PRD

> 版本: 1.0.0
> 日期: 2026-04-28
> 状态: 设计完成

---

## 1. 项目概述

### 1.1 项目背景

Agent Swarm 是一个基于 Claude Code 作为核心决策中枢的多Agent任务编排系统。该系统旨在将复杂需求拆分为独立可并行的子任务，通过Agent集群并发执行，大幅提升复杂项目的开发效率。

### 1.2 核心价值

- **任务拆分**: 将复杂需求智能拆分为独立、可并行的子任务
- **并发执行**: 支持多Agent同时工作，最大化资源利用率
- **依赖管理**: 自动分析任务间的依赖关系，确保执行顺序正确
- **集群调度**: 动态管理Agent池，根据负载自动扩缩容
- **上下文压缩**: 任务完成后自动压缩保存上下文，支持后续任务查询

### 1.3 技术栈

| 组件 | 技术 |
|------|------|
| 网关服务 | FastAPI + Uvicorn |
| Agent运行时 | MinMax API (M2.7模型) |
| 通信协议 | HTTP/REST + MCP (Model Context Protocol) |
| 语言 | Python 3.10+ |
| 任务编排 | 自研PlanExecutor |

---

## 2. 系统架构

### 2.1 整体架构图

```
┌─────────────────────────────────────────────────────────────────┐
│                      Claude Code (决策中枢)                       │
│  - 理解需求                                                      │
│  - 拆分任务                                                      │
│  - 调用 Skill 与集群交互                                          │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                     Claude Code Skill Layer                      │
│  claude_code_skill/                                              │
│  - skill_definition.py (Skill接口定义)                            │
│  - task_orchestrator.py (任务编排器)                              │
│  - mcp_server.py (MCP协议适配)                                   │
│  - client.py (Gateway客户端)                                      │
└─────────────────────────────────────────────────────────────────┘
                                │
                    ┌───────────┴───────────┐
                    ▼                       ▼
┌──────────────────────────┐  ┌──────────────────────────┐
│     Gateway (8000)        │  │  Cluster Manager (9000)   │
│     FastAPI 服务          │  │  Agent 生命周期管理       │
└──────────────────────────┘  └──────────────────────────┘
         │                            │
         ▼                            ▼
┌──────────────────────────┐  ┌──────────────────────────┐
│      Task Routes         │  │     Agent Pool           │
│      File Routes         │  │  - 核心Agent (常驻)       │
│      Cluster Routes       │  │  - 动态Agent (按需扩展)   │
│      Skills Routes       │  └──────────────────────────┘
└──────────────────────────┘            │
         │                              ▼
         ▼                    ┌──────────────────────────┐
┌──────────────────────────┐ │    MinMaxAgent 实例       │
│      Core Modules         │ │  - 任务执行              │
│  - TaskBoard (任务看板)   │ │  - Skill调用             │
│  - AgentPool (Agent池)    │ │  - 上下文持久化          │
│  - AgentTaskTracker       │ └──────────────────────────┘
│  - ContextCompressor      │
│  - FileOperationProxy      │
│  - MinimaxClient          │
└──────────────────────────┘
```

### 2.2 目录结构

```
agent-swarm/
├── core/                          # 核心模块
│   ├── models.py                  # Pydantic数据模型定义
│   ├── minimax_client.py          # MinMax API客户端封装
│   ├── file_operation_proxy.py     # 文件操作代理
│   ├── agent_pool.py              # Agent池管理（类似线程池）
│   ├── task_board.py              # 任务看板（任务存储与状态管理）
│   ├── agent_task_tracker.py      # 任务追踪（谁在干什么）
│   ├── context_compressor.py      # 上下文压缩
│   └── test_module.py             # 测试执行模块
│
├── gateway/                       # FastAPI网关
│   ├── main.py                    # 主入口
│   ├── routes/                    # API路由
│   │   ├── tasks.py               # 任务管理 (/api/v1/tasks)
│   │   ├── files.py               # 文件操作 (/api/v1/files)
│   │   └── cluster.py             # 集群管理 (/api/v1/cluster)
│   └── skills/                    # 内置Skills
│       ├── who_is_doing_what.py   # 任务查询Skill
│       └── test_module.py         # 测试执行Skill
│
├── agent/                         # Agent客户端
│   ├── base_agent.py             # Agent基类
│   ├── minmax_agent.py           # MinMax API Agent实现
│   └── cluster_manager.py         # 集群管理器
│
├── plan_executor/                 # 计划执行器
│   ├── engine.py                 # 执行引擎（核心编排逻辑）
│   ├── registry.py                # 任务注册表
│   ├── dependency_analyzer.py     # 依赖分析器
│   ├── dep_queue.py              # 依赖队列
│   ├── retry_queue.py            # 重试队列
│   └── scheduler.py              # 调度器
│
├── claude_code_skill/             # Claude Code Skill
│   ├── skill_definition.py        # Skill接口定义
│   ├── task_orchestrator.py      # 任务编排器
│   ├── mcp_server.py             # MCP协议适配
│   └── client.py                 # Gateway客户端
│
├── config.py                     # 配置文件
├── requirements.txt
├── start_gateway.py              # 启动Gateway脚本
└── start_cluster.py             # 启动集群脚本
```

---

## 3. 模块职责

### 3.1 Claude Code Skill Layer

**职责**: 作为Claude Code与Agent集群之间的桥梁，将自然语言需求转换为可执行的任务计划。

**核心文件**:
- `claude_code_skill/skill_definition.py` - 定义Skill接口规范
- `claude_code_skill/task_orchestrator.py` - 任务编排逻辑
- `claude_code_skill/mcp_server.py` - MCP协议适配层
- `claude_code_skill/client.py` - Gateway HTTP客户端

**Skill API**:
| 方法 | 说明 |
|------|------|
| `create_plan` | 将需求拆分为独立子任务 |
| `submit_plan` | 下发任务到Agent集群 |
| `get_status` | 查询任务执行状态 |
| `wait_completion` | 阻塞等待任务完成 |
| `get_cluster_status` | 获取集群状态 |
| `list_idle_agents` | 列出空闲Agent |
| `get_markdown_report` | 获取Markdown进度报告 |

### 3.2 Gateway (FastAPI网关)

**职责**: 统一入口，管理任务、文件操作、集群状态查询。

**核心文件**:
- `gateway/main.py` - FastAPI应用主入口
- `gateway/routes/tasks.py` - 任务CRUD与下发
- `gateway/routes/files.py` - 文件操作
- `gateway/routes/cluster.py` - 集群状态

**API接口**:
| 端点 | 方法 | 说明 |
|------|------|------|
| `/api/v1/tasks` | POST | 创建任务 |
| `/api/v1/tasks/{id}` | GET | 获取任务信息 |
| `/api/v1/tasks/{id}/dispatch` | POST | 下发任务 |
| `/api/v1/tasks/{id}/callback` | POST | 任务回调 |
| `/api/v1/tasks/{id}/result` | GET | 获取任务结果 |
| `/api/v1/tasks/report/markdown` | GET | 获取Markdown进度报告 |
| `/api/v1/cluster/status` | GET | 集群状态 |
| `/api/v1/cluster/agents` | GET | Agent列表 |
| `/api/v1/cluster/agents/idle` | GET | 空闲Agent列表 |
| `/api/v1/files/submit-plan` | POST | 文件操作 |
| `/api/v1/skills/who-is-doing-what` | POST | 任务查询 |
| `/api/v1/skills/test-module/run` | POST | 执行测试 |

### 3.3 Core Modules

#### 3.3.1 TaskBoard (任务看板)

**职责**: 任务存储与状态管理。

**核心功能**:
- 任务创建与存储
- 状态流转管理 (PENDING → DISPATCHED → RUNNING → COMPLETED/FAILED)
- 任务查询与列表
- Markdown进度报告生成

#### 3.3.2 AgentPool (Agent池)

**职责**: 池化管理Agent实例，支持动态扩缩容。

**核心概念**:
- **核心池(core_pool)**: 常驻Agent，最小数量保证
- **动态池(dynamic_pool)**: 按需创建，负载降低时回收
- **等待队列**: 无空闲Agent时任务入队

**扩缩容策略**:
```python
# 扩展条件
if 队列长度/Agent数 >= expansion_ratio:
    创建新的dynamic Agent

# 收缩条件
if 队列长度/Agent数 < shrink_ratio AND 动态Agent存在:
    移除一个动态Agent
```

#### 3.3.3 AgentTaskTracker (任务追踪器)

**职责**: 记录"谁在干什么"，支持Agent间通信查询。

**核心功能**:
- 查询某个Agent当前执行的任务
- 查询某任务被哪个Agent执行
- 任务结果存储与获取

#### 3.3.4 ContextCompressor (上下文压缩器)

**职责**: 任务完成后压缩保存上下文，支持后续任务复用。

**压缩内容**:
- 任务输入输出摘要
- 执行时长
- 错误记录
- 依赖关系图

#### 3.3.5 FileOperationProxy (文件操作代理)

**职责**: 代理文件读写操作，支持符号级别的并发控制。

**操作类型**:
- `READ`: 读取文件
- `WRITE`: 写入文件
- `MODIFY`: 修改文件

#### 3.3.6 MinimaxClient (MinMax API客户端)

**职责**: 封装MinMax API调用，提供统一的LLM交互接口。

### 3.4 Plan Executor (计划执行器)

**职责**: 任务计划的执行编排，核心调度逻辑。

**核心组件**:

#### 3.4.1 TaskRegistry (任务注册表)

**职责**: 管理所有注册的任务及其状态。

```python
class TaskEntry:
    task_id: str
    description: str
    status: TaskStatus  # PENDING/WAITING_DEP/DISPATCHED/RUNNING/COMPLETED/FAILED
    depends_on: list[str]  # 依赖的任务ID
    result: Any
    retry_count: int
```

#### 3.4.2 DependencyAnalyzer (依赖分析器)

**职责**: 基于已完成任务，分析新任务的依赖关系。

**输入**: 新任务列表 + 已完成任务概要
**输出**: 每个新任务的 `depends_on` 列表

#### 3.4.3 DependencyQueue (依赖队列)

**职责**: 管理等待依赖的任务，依赖满足时唤醒。

**核心逻辑**:
```
当 task_X 完成时:
    遍历所有 WAITING_DEP 的任务
    如果 task_Y 依赖 task_X 且所有依赖都已满足:
        唤醒 task_Y -> 尝试调度
```

#### 3.4.4 RetryQueue (重试队列)

**职责**: 管理调度失败的任务，支持延迟重试。

**重试策略**:
- 最大重试次数: 可配置 (默认3次)
- 指数退避: 重试间隔递增

#### 3.4.5 Scheduler (调度器)

**职责**: 协调调度任务到Gateway。

**功能**:
- 批量调度就绪任务
- 定时检查重试队列
- 反馈调度结果

### 3.5 Agent (Agent客户端)

#### 3.5.1 BaseAgent (Agent基类)

**职责**: 定义Agent接口规范。

```python
class BaseAgent:
    agent_id: str
    async def chat(messages: list) -> str
    async def execute_task(task_id: str, description: str) -> dict
```

#### 3.5.2 MinMaxAgent (MinMax Agent)

**职责**: 基于MinMax API的实现，具备上下文持久化和Skill调用能力。

**核心功能**:
- 上下文持久化 (基于会话ID)
- Skill调用 (file_operation, who_is_doing_what, test_module)
- 自动化任务执行循环

#### 3.5.3 AgentClusterManager (集群管理器)

**职责**: 管理多个Agent实例的完整生命周期。

**功能**:
- 启动/停止Agent实例
- 任务分配
- 心跳监控 (默认30秒间隔)
- 动态扩缩容
- 空闲超时回收 (默认5分钟)
- 任务超时控制 (默认10分钟)

---

## 4. 工作流程

### 4.1 任务执行完整流程

```
1. [Claude Code] 接收需求
   │
   ▼
2. [Skill] create_plan(requirement)
   - 调用LLM分析需求
   - 拆分为独立子任务
   │
   ▼
3. [PlanExecutor] 注册任务到TaskRegistry
   - 分析依赖关系
   - 批量注册子任务
   │
   ▼
4. [Skill] submit_plan(plan_id)
   - 调用PlanExecutor.submit_plan()
   │
   ▼
5. [PlanExecutor] 任务调度
   a) 检查依赖是否满足
   b) 依赖满足 -> dispatch_to_gateway
   c) 依赖不满足 -> 进入dep_queue
   d) 无空闲Agent -> 进入retry_queue
   │
   ▼
6. [Gateway] 接收dispatch请求
   - 创建/更新任务状态
   - 调用Cluster Manager HTTP接口
   │
   ▼
7. [ClusterManager] 分配任务
   a) 获取空闲Agent
   b) 无空闲则扩展或等待
   c) 执行_execute_task
   │
   ▼
8. [MinMaxAgent] 执行任务
   a) chat() 调用LLM
   b) 解析Skill调用
   c) 执行文件操作/测试
   d) 回调Gateway
   │
   ▼
9. [Gateway] 处理callback
   - 更新任务状态
   - 释放Agent
   - 压缩上下文
   │
   ▼
10. [PlanExecutor] 任务完成反馈
    - 更新TaskRegistry
    - 触发dep_queue检查
    - 唤醒等待的任务
    │
    ▼
11. [Skill] wait_completion() 返回结果
```

### 4.2 依赖触发流程

```
任务A完成 ──────────────────┐
                            │
                            ▼
                   [PlanExecutor]
                      on_task_completed(A)
                            │
                            ▼
                   [DependencyQueue]
                   检查依赖A的任务
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
          任务B依赖A      任务C依赖A      任务D依赖A+B
          (B被唤醒)      (C被唤醒)      (D仍等待)
              │             │             │
              ▼             ▼             ▼
         尝试调度B      尝试调度C      继续等待
```

---

## 5. 数据模型

### 5.1 任务状态流转

```
                    ┌─────────────────────────────────────┐
                    │                                     │
                    ▼                                     │
PENDING ───► DISPATCHED ───► RUNNING ───► COMPLETED        │
    │               │            │            ▲            │
    │               │            │            │            │
    │               │            ▼            │            │
    │               │         FAILED ────────┘            │
    │               │            │                       │
    │               │            └──────► RETRYING ─────┘
    │               │                       (可重试时)
    │               │
    │               └─────► WAITING_DEP
    │                        (依赖未满足)
    │
    └────────► RETRYING
              (调度失败，待重试)
```

### 5.2 核心数据模型

```python
# 任务状态
class TaskStatus(str, Enum):
    PENDING = "pending"        # 待下发
    DISPATCHED = "dispatched"  # 已下发
    RUNNING = "running"        # 执行中
    COMPLETED = "completed"    # 已完成
    FAILED = "failed"         # 失败
    RETRYING = "retrying"     # 重试中

# 子任务
class SubTask(BaseModel):
    task_id: str
    description: str
    task_type: str = "generic"
    depends_on: list[str] = []
    max_retries: int = 3
    timeout: int = 600  # 秒

# 任务回调
class TaskCallbackRequest(BaseModel):
    task_id: str
    status: TaskStatus
    result: dict = None
    error: str = None
    agent_id: str = None

# Agent池状态
class AgentPoolStatus(BaseModel):
    agent_count: int
    busy_agents: int
    idle_agents: int
    queue_length: int
    max_pool_size: int
    core_pool_size: int

# 压缩上下文
class CompressedContext(BaseModel):
    task_id: str
    task_type: str
    status: TaskStatus
    duration: float
    input_summary: dict
    output_summary: dict
    error_record: dict = None
    subtask_graph: dict
```

---

## 6. 配置项

### 6.1 Gateway配置

| 环境变量 | 默认值 | 说明 |
|----------|--------|------|
| `GATEWAY_HOST` | 0.0.0.0 | 监听地址 |
| `GATEWAY_PORT` | 8000 | 监听端口 |
| `GATEWAY_URL` | http://localhost:8000 | Cluster/Skill访问Gateway的地址 |
| `CLUSTER_HOST` | 127.0.0.1 | Cluster HTTP监听地址 |
| `CLUSTER_PORT` | 9000 | Cluster HTTP监听端口 |
| `CLUSTER_URL` | http://127.0.0.1:9000 | Gateway访问Cluster Manager的地址 |

### 6.2 Agent集群配置

| 环境变量 | 默认值 | 说明 |
|----------|--------|------|
| `MIN_POOL_SIZE` | 2 | 核心Agent数量 |
| `MAX_POOL_SIZE` | 6 | 最大Agent数量 |
| `AGENT_IDLE_TIMEOUT` | 300 | 空闲超时(秒) |
| `TASK_TIMEOUT` | 600 | 任务超时(秒) |
| `HEARTBEAT_INTERVAL` | 30 | 心跳间隔(秒) |

### 6.3 MinMax API配置

| 环境变量 | 说明 |
|----------|------|
| `ANTHROPIC_AUTH_TOKEN` | MinMax API密钥 |
| `ANTHROPIC_BASE_URL` | API地址 |

---

## 7. 使用示例

### 7.1 场景：实现用户注册模块

**需求**: 实现一个用户注册模块，包括用户名密码验证、数据库存储、邮件通知

**Claude Code Skill调用流程**:

```python
# 1. 拆分任务
plan_id = await skill.create_plan(
    requirement="实现用户注册模块：用户名密码验证、数据库存储、邮件通知"
)
# 返回: plan_id = "plan_a1b2c3d4"

# 2. 提交任务
result = await skill.submit_plan(
    plan_id=plan_id,
    auto_dispatch=True
)
# 返回: {"dispatched": ["task_1"], "enqueued_dep": ["task_2", "task_3"]}

# 3. 等待完成
final_result = await skill.wait_completion(
    plan_id=plan_id,
    poll_interval=5,
    timeout=3600
)
```

**自动生成的任务拆分**:
```
task_1: 实现User模型和密码加密 (无依赖)
task_2: 实现UserRepository数据库操作 (依赖task_1)
task_3: 实现邮件服务 (无依赖，可并行)
task_4: 实现UserService业务逻辑 (依赖task_1, task_2)
task_5: 编写单元测试 (依赖task_4)
```

**并行执行示意**:
```
task_1 ──► task_2 ──► task_4 ──► task_5
   │
   └──► task_3 (并行于task_2)
```

### 7.2 Agent间协作

当Agent需要查询其他Agent的工作成果时:

```python
# 通过 who_is_doing_what Skill 查询
result = await agent.call_skill(
    "who_is_doing_what",
    "search_by_keyword",
    {"keyword": "UserRepository"}
)
# 返回:
# {
#     "agent_id": "agent-1",
#     "task_id": "task_2",
#     "status": "completed",
#     "result": {...}
# }
```

---

## 8. 部署架构

### 8.1 单机部署

```
┌─────────────────────────────────────────┐
│           localhost                       │
│                                         │
│   ┌─────────────┐  ┌─────────────┐     │
│   │  Gateway    │  │   Cluster   │     │
│   │  (8000)     │  │  Manager    │     │
│   └─────────────┘  │  (9000)     │     │
│                    └─────────────┘     │
│                          │             │
│                    ┌─────┴─────┐       │
│                    │ MinMax    │       │
│                    │ Agent-0..N │       │
│                    └───────────┘       │
└─────────────────────────────────────────┘
```

### 8.2 Claude Code集成

Claude Code通过Skill机制与Agent Swarm交互:

```json
// Claude Code 配置 ~/.claude/settings.json
{
  "skills": [{
    "name": "agent-swarm",
    "description": "任务拆分与下发Skill",
    "mcp": true,
    "mcpCommand": "python claude_code_skill/mcp_server.py",
    "mcpTransport": "stdio"
  }]
}
```

---

## 9. 扩展能力

### 9.1 预留扩展点

| 扩展点 | 说明 |
|--------|------|
| Skill系统 | 可注册自定义Skill |
| LLM后端 | 可替换MinMax为其他LLM |
| 存储后端 | TaskBoard可对接数据库 |
| 监控告警 | 可接入Prometheus/Grafana |

### 9.2 内置Skills

| Skill | 功能 |
|-------|------|
| `who_is_doing_what` | 查询任务执行者与状态 |
| `test_module` | 执行pytest/unittest/jest测试 |
| `file_operation` | 文件读写修改操作 |

---

## 10. 未来规划

- [ ] 支持更多LLM后端 (Claude/GPT等)
- [ ] 任务优先级调度
- [ ] 分布式部署支持
- [ ] 可视化任务看板
- [ ] 完整的监控告警体系
- [ ] 任务沙箱执行环境

---

## 附录

### A. 启动命令

```bash
# 1. 启动Gateway
python start_gateway.py

# 2. 启动Agent集群
python start_cluster.py
```

### B. 访问地址

| 服务 | 地址 |
|------|------|
| Gateway | http://localhost:8000 |
| API Docs | http://localhost:8000/docs |
| Cluster HTTP | http://localhost:9000 |


## 11. 补充
代码review时，需要让负责该模块的agent以外的其他agent来review。
遵循问题谁提出谁验收。

当前实现中，任务模型支持 `reviewer_agent_id` 与 `acceptor` 元数据，用于在计划拆分、进度报告和后续调度中表达复核人与验收人。Gateway 是任务生命周期的事实来源；Cluster Manager 只负责运行态 Agent 管理，任务完成或失败后通过 `/api/v1/tasks/{id}/callback` 回写 Gateway。

本轮边界：优先支持本地单机双进程模式（Gateway + Cluster Manager），TaskBoard 与 Tracker 仍为内存态；数据库持久化、分布式部署和完整监控告警保留为后续扩展。