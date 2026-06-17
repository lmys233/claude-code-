"""
Claude Code Skill 定义

这个文件定义了 Skill 的接口规范，供 Claude Code 调用
"""

# Skill 名称
SKILL_NAME = "agent_swarm"

# Skill 描述
SKILL_DESCRIPTION = """
任务拆分与下发 Skill。用于将复杂需求拆分为独立子任务，下发到 Agent 集群执行。

主要功能：
1. 拆分任务 - 将需求拆分为独立、可并行的子任务
2. 下发任务 - 将子任务下发到 Gateway
3. 查询状态 - 查询任务执行状态
4. 收集结果 - 获取任务执行结果

使用流程：
1. 调用 create_plan 拆分任务
2. 调用 submit_plan 下发任务
3. 调用 get_status 查询状态
4. 调用 wait_completion 等待完成
"""

# Skill 接口定义
SKILL_INTERFACE = {
    "name": "agent_swarm",
    "description": "任务拆分与下发 Skill，用于与 Agent 集群交互",
    "tools": [
        {
            "name": "create_plan",
            "description": "将需求拆分为独立子任务",
            "input_schema": {
                "type": "object",
                "properties": {
                    "requirement": {
                        "type": "string",
                        "description": "原始需求描述"
                    }
                },
                "required": ["requirement"]
            }
        },
        {
            "name": "submit_plan",
            "description": "下发任务到 Agent 集群",
            "input_schema": {
                "type": "object",
                "properties": {
                    "plan_id": {
                        "type": "string",
                        "description": "任务计划 ID"
                    },
                    "auto_dispatch": {
                        "type": "boolean",
                        "description": "是否自动下发任务",
                        "default": True
                    }
                },
                "required": ["plan_id"]
            }
        },
        {
            "name": "get_status",
            "description": "查询任务计划状态",
            "input_schema": {
                "type": "object",
                "properties": {
                    "plan_id": {
                        "type": "string",
                        "description": "任务计划 ID"
                    }
                },
                "required": ["plan_id"]
            }
        },
        {
            "name": "wait_completion",
            "description": "等待任务计划完成",
            "input_schema": {
                "type": "object",
                "properties": {
                    "plan_id": {
                        "type": "string",
                        "description": "任务计划 ID"
                    },
                    "poll_interval": {
                        "type": "number",
                        "description": "轮询间隔(秒)",
                        "default": 5
                    },
                    "timeout": {
                        "type": "number",
                        "description": "超时时间(秒)",
                        "default": 3600
                    }
                },
                "required": ["plan_id"]
            }
        },
        {
            "name": "get_cluster_status",
            "description": "获取 Agent 集群状态",
            "input_schema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "list_idle_agents",
            "description": "列出空闲的 Agent",
            "input_schema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "get_markdown_report",
            "description": "获取 Markdown 格式的进度报告",
            "input_schema": {
                "type": "object",
                "properties": {}
            }
        }
    ]
}


# Skill 使用示例
SKILL_USAGE_EXAMPLES = '''
## 使用示例

### 1. 拆分并下发任务

```json
// 1. 拆分任务
{
    "tool": "agent_swarm",
    "name": "create_plan",
    "params": {
        "requirement": "实现一个用户注册模块，包括用户名密码验证、数据库存储、邮件通知"
    }
}

// 返回: plan_id = "plan_xxx"

// 2. 下发任务
{
    "tool": "agent_swarm",
    "name": "submit_plan",
    "params": {
        "plan_id": "plan_xxx",
        "auto_dispatch": true
    }
}

// 3. 查询状态
{
    "tool": "agent_swarm",
    "name": "get_status",
    "params": {
        "plan_id": "plan_xxx"
    }
}

// 4. 等待完成
{
    "tool": "agent_swarm",
    "name": "wait_completion",
    "params": {
        "plan_id": "plan_xxx",
        "poll_interval": 5,
        "timeout": 3600
    }
}
```

### 2. 查询集群状态

```json
{
    "tool": "agent_swarm",
    "name": "get_cluster_status",
    "params": {}
}
```

### 3. 获取进度报告

```json
{
    "tool": "agent_swarm",
    "name": "get_markdown_report",
    "params": {}
}
```
'''

# 错误代码
ERROR_CODES = {
    "PLAN_NOT_FOUND": "任务计划不存在",
    "GATEWAY_ERROR": "Gateway 连接错误",
    "TASK_FAILED": "任务执行失败",
    "TIMEOUT": "等待超时",
    "NO_IDLE_AGENT": "没有空闲 Agent"
}
