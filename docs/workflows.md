# 工作流使用手册

[文档索引](README.md) · [执行中心](execution-center.md) · [事件与通知](events.md) · [MCP 工具平台](mcp.md)

在平台导航中进入 **工作流**（`#workflows`）。

## 创建与运行

1. 在工作流页选择项目并点击 **新建工作流**。可组合节点检查、数值计算、HTTP 健康检查、人工审批与站内通知等步骤，支持拖拽排序。
2. 填写名称并保存新版本（新版本默认处于停用状态）。核对权限后启用并点击 **立即运行**。节点检查复用执行中心能力，单次采样、超时 30 秒、最多重试一次，可在执行中心按任务编号追溯。
3. 在审批与运行记录中打开待审批项，核对版本、来源、步骤与输出后批准或拒绝。拒绝会终止后续步骤，已执行的检查与通知不会撤销。
4. 停用工作流或保存新版本会取消当前版本未完成的运行。恢复上一版本会生成新的停用版本，核对后再启用。执行中心处于全局暂停期间不调度工作流。

## 数据流与条件分支

变量 `x` 初始值为 `0`。节点检查步骤可选择一个数字字段更新 `x`。计算步骤采用受限表达式求值（仅支持数字、变量 `x`、括号与四则/取模运算，不可导入模块或执行任意脚本）。HTTP 步骤仅支持预设健康检查目标的 `GET` 请求并返回状态码，非 2xx 或连接失败将中止流程。条件节点支持按比较结果继续、跳转到后续步骤、正常结束或失败；通知模板支持 `{x}` 占位符。

每个工作流支持独立的测试版本标记机制：一次运行最多写入一次，并发互斥，后续步骤失败、取消或被拒时自动回滚至旧标记，用于演练发布流程控制逻辑而不影响生产资源。

## 触发器与授权

- **手动与定时触发**：定时模式支持 1–43200 分钟间隔，启用后开始计时，停机期间错过的周期不会批量补跑。
- **GitHub Webhook 触发**：绑定同项目下已启用的仓库订阅与精确事件名（如 `release`），仅消费启用后的新事件并按投递编号去重。
- **API 触发**：获授权的应用可通过 API Key 或 HMAC 调用 `POST /api/v1/{project}/flows/{flow}/run`，须携带 `Idempotency-Key` 请求头（8–96 位字母、数字、短横线或下划线）实现幂等去重。只读 OAuth、设备令牌与临时链接不可启动工作流。全局未结束并发运行上限为 100 条。

```bash
curl -fsS -X POST "https://observe.example.org/api/v1/${PROJECT_ID}/flows/${FLOW_ID}/run" \
  -H "X-API-Key: ${OBSERVE_KEY}" \
  -H "Idempotency-Key: ${REQUEST_ID}"
```

## 维护、验证与回退

- 后端实现位于 [flows.py](../platform/backend/flows.py)，前端界面位于 [Flows.vue](../platform/frontend/src/Flows.vue)，定义、版本、运行、审批与日志存储在 `/var/lib/observe-v2/execution.db`，依赖 `OBSERVE_WORKERS=1`。
- 隔离单元测试位于 [test_flows.py](../tests/unit/test_flows.py)，可执行 `python3 -m pytest tests/unit/test_flows.py`。
- 出现流程异常时优先在页面停用对应工作流并复核审批/执行队列；版本级回退请使用 `sudo bash deploy/install.sh --rollback`。
