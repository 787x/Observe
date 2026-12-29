# MCP 工具平台

[文档索引](../README.md) · [接口与业务数据](api-storage.md) · [工作流手册](workflows.md)

在平台导航中进入 **MCP 工具**（`#mcp`）。

## 入口与协议

Observe 提供无状态 Streamable HTTP MCP 网关（JSON-RPC 2.0，支持协议版本 `2025-11-25`、`2025-06-18`、`2025-03-26`）：

- **统一聚合入口**：`POST https://observe.example.org/mcp`（本机或可信私网入口同理），聚合当前应用在所属项目内获授权的全部启用实例，工具名带 `<实例名>__` 前缀（例如 `ops__devices`）。
- **独立实例入口**：`POST https://observe.example.org/mcp/<实例名>`，仅暴露该实例下授权给当前应用的工具，工具名不带前缀（例如 `devices`）。

请求须使用 `Content-Type: application/json`，支持 `initialize`、`notifications/initialized`（返回 `202`）、`ping`、`tools/list`、`tools/call`。非 `POST` 返回 `405`，非白名单 `Origin` 返回 `403`。

## 工具清单与权限模型

| 工具 | 性质 | 说明与前置授权 |
|---|---|---|
| `devices` | 只读 | 查询应用在「接口中心」获授权的设备状态与最新资源用量 |
| `links` | 只读 | 查询应用在「接口中心」获授权的链路延迟与丢包汇总 |
| `tables` | 只读 | 列出应用拥有 `reader` 或 `editor` 权限的数据表 |
| `rows` | 只读 | 分页与按字段精确筛选读取已授权数据表 |
| `insert` | 写入 | 向拥有 `writer` 或 `editor` 权限的数据表追加记录 |
| `files` | 只读 | 列出当前应用已启用文件桶的对象元数据与副本状态 |
| `compute` | 只读 | 调用已授权且已发布的沙箱数值计算服务（不能提交任意代码） |
| `workflows` | 只读 | 列出允许该应用启动的启用工作流 |
| `run` | 执行 | 启动已授权工作流，须提供 8–96 位 `request_key` 实现幂等去重 |
| `status` | 只读 | 查看本应用发起的工作流运行状态 |

- 每个实例可独立配置允许的认证方式（API Key / Bearer、OAuth 2.0、HMAC 签名）、每应用每分钟限流（1–600 次）及按应用的工具白名单。
- OAuth 令牌自动过滤所有非只读工具（`insert`、`run` 不可见且不可调用）；设备令牌与临时链接不可访问 MCP。
- 所有工具调用均经过 JSON Schema 参数校验，并写入 `platform.db` 的 `tool_calls` 审计表（自动保留近 7 天，管理页展示最近 60 条）。

## 客户端调用示例

```bash
curl -fsS -X POST "https://observe.example.org/mcp" \
  -H "Authorization: Bearer ${OBSERVE_KEY}" \
  -H "MCP-Protocol-Version: 2025-11-25" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

## 维护、验证与回退

- 后端实现位于 [mcp_gateway.py](../../platform/backend/mcp_gateway.py)，前端界面位于 [Mcp.vue](../../platform/frontend/src/Mcp.vue)，实例与审计日志存放在 `platform.db`。
- 隔离单元测试位于 [test_mcp.py](../../tests/unit/test_mcp.py)，可执行 `python3 -m pytest tests/unit/test_mcp.py`。
- **紧急回退**：在「MCP 工具」页直接停用实例或撤销应用密钥即可立即阻断 MCP 访问，且不影响业务 REST 接口（`/api/v1/...`）与监控采集。整版回退请使用 `sudo bash deploy/install.sh --rollback`。
