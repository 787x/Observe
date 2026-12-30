# AI 智能配置

[文档索引](../README.md) · [开关机与告警静默](power-schedule.md) · [工作流手册](workflows.md) · [MCP 工具平台](mcp.md)

Observe 内置 **AI 智能配置**能力，支持在全平台复杂配置表单中通过自然语言描述需求，由大语言模型生成**可视化、可逐条勾选确认的配置草稿**，经后端严格校验清洗后一键回填表单，人工复核后再保存生效。

配置入口：**偏好设置（`#prefs`）→ AI 模型配置与多套管理**。

## 支持的协议与供应商预设

| 预设 | 默认 Base URL | 支持协议 | 推理等级与协议适配 | API Key 控制台 |
|---|---|---|---|---|
| **OpenAI 兼容** | `https://api.openai.com/v1` | Chat Completions / Responses API | Chat 透传 `reasoning_effort`；Responses 透传 `reasoning: { effort, summary: "auto" }`（支持 Ollama / vLLM 等本机回环地址） | 用户自填（已预留 *Sign in with ChatGPT* 订阅认证槽位） |
| **DeepSeek** | `https://api.deepseek.com/v1` | Chat Completions（默认） / Responses | 适配 DeepSeek V4 与 `deepseek-reasoner`：自动映射 `thinking` 开关与 `reasoning_effort`（`medium` 自动映射为 `high`），多轮对话严格剥离历史 `reasoning_content` 防止 HTTP 400 | [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) |
| **Xiaomi MiMo** | `https://api.xiaomimimo.com/v1` | Chat Completions / Responses API | Chat 模式自动映射 `thinking` 开关与 `reasoning_effort`；Responses 模式使用 `reasoning.effort`（Token Plan 用户可改为 `https://token-plan-cn.xiaomimimo.com/v1`） | [Xiaomi MiMo 开放平台](https://mimo.mi.com/platform/console/api-keys) |

- **自动拉取并过滤可用模型**：点击「自动获取可用模型」调用 `{base_url}/models`，自动排除 TTS、ASR、Whisper、STT、Audio、Embedding、Rerank、Image、Video、Moderation 等非对话模型，同时支持手动输入任意模型 ID。
- **展开查看模型推理过程**：生成结果页提供可展开的「模型推理过程」折叠面板，统一展示 Chat `reasoning_content` / `<think>` 与 Responses `output[type=reasoning]` 思考链、模型、协议、推理等级、耗时与 Token 用量，并支持一键复制。

## 多配置管理、连接测试与定时自动巡检

1. **多套模型配置管理**：最多支持保存 30 套独立命名配置（同一供应商可保存多套不同模型/推理等级/协议的配置），支持随时编辑、删除、清除密钥与一键设为当前；在任意功能页的「AI 智能配置」顶部也可通过下拉框快捷切换本次使用的模型配置。
2. **红/绿连接测试**：点击「测试连接」（`POST /api/ai/test`）按所选协议与模型发送极简探测请求。测试通过按钮变为**绿色**并显示耗时，失败变为**红色**并提示具体原因；修改连接参数后自动重置为中性态。
3. **双模式定时自动测试与告警**：
   - **按间隔时间**：最低 `5` 分钟，不设 `1440` 分钟上限（支持如 24 小时、7 天等任意大间隔）。
   - **按每日特定时间**：支持配置 1–12 个每日固定时间点（`HH:MM`）与 IANA 时区（默认 `Asia/Shanghai`），同分钟去重触发。
   - **检测范围与提醒渠道**：可选择「仅检测当前启用模型」或「检测全部已保存模型」。检测到不可用时自动在 **首页（`#home`）→ 异常与待办中心** 标红/标橙提醒（点击直达 `#prefs`），并可选发送管理员告警邮件（首次故障发 1 封、恢复后再发 1 封，避免重复刷屏）。

## 已接入的 9 大可视化配置场景

所有场景均提供 **「自定义配置 / AI 智能配置」双模式切换**、预设示例提示词、多轮上下文微调、**中文可视化配置表（支持全选与逐条勾选）**及折叠原始 JSON 查看：

| 场景 | 入口位置 | 可逐条勾选确认的内容 |
|---|---|---|
| 设备开关机与告警静默策略 | `#overview` → 设备管理 → 编辑 | 多条关机时段、宽限期、窗口采集策略、已触发告警处理、5 项静默开关 |
| 单设备独立告警阈值 | `#overview` → 设备管理 → 编辑 | CPU、内存、磁盘、热区/硬盘温度、丢包、延迟、流量、连续次数 |
| 工作流编排 | `#workflows` → 新建/编辑工作流 | 触发器与逐条步骤（取消勾选步骤时自动清理授权与越界分支跳转） |
| 自定义只读查询接口 | `#api` → 新增/修改接口 | 返回字段与别名、授权应用、匿名访问开关、发布状态 |
| MCP 工具实例与权限矩阵 | `#mcp` → 新建/配置实例 | 按应用粒度的只读/写入工具授权（写入/执行类工具高亮提示） |
| 可视化业务数据表建表 | `#business` → 新建数据表 | 逐列字段名与数据类型（`text` / `number` / `bool`） |
| 应用文件存储策略 | `#business` → 文件存储 | 主存储、离线容灾模式、配额与暂存、保留天数 |
| 执行中心巡检任务 | `#execution` → 选择执行节点 | 目标执行节点、动作、采样次数/间隔/超时/并发/重试 |
| 部署 `.env` 配置助手 | `#prefs` → 部署 `.env` 智能配置助手 | 逐条环境变量与单行合法 JSON 校验结果 |

## 安全边界与维护

- **只生成草稿、绝不自动落库**：AI 输出必须通过各模块既有的后端白名单与策略校验器（如 `validate_schedule`、`flows.validate`），高风险项（匿名接口、MCP 写工具、脚本/发布步骤、自动清理天数）高亮警示，由管理员手动核对后提交。
- **密钥与网络安全**：API Key 仅保存在服务端 `platform.db`（脱敏展示，永不回传明文）；修改/保存模型配置受管理员二次验证（`428`）保护；`base_url` 执行 SSRF 校验，仅允许 `https://` 或本机回环 `http://127.0.0.1` / `localhost`。
- **代码与测试**：后端位于 [ai_assist.py](../../platform/backend/ai_assist.py)，前端位于 [AiSettings.vue](../../platform/frontend/src/AiSettings.vue)、[AiConfigAssist.vue](../../platform/frontend/src/AiConfigAssist.vue) 与 [aiPreview.ts](../../platform/frontend/src/aiPreview.ts)，隔离单元测试位于 [test_ai_assist.py](../../tests/unit/test_ai_assist.py)。
