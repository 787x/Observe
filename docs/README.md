# Observe 文档索引

本目录包含 Observe 的安装、配置、运维与各功能模块使用手册。首次部署请从[安装、升级与恢复](deployment.md)开始。

## 安装与配置

- [安装、升级与恢复](deployment.md)：单机/标准/自定义组件安装、网络入口、TLS 证书与版本化升级回滚。
- [应用配置](configuration.md)：环境变量优先级、最小配置、可选模块与测试说明。
- [环境变量示例](../.env.example)：所有受支持环境变量及默认值说明。

## 核心功能与运维手册

| 模块 | 文档 | 适用场景 |
|---|---|---|
| 日常运维与告警 | [运维手册](operations.md) | 告警阈值、SMTP 日报、存储健康、`svcctl` 服务管理、日志排查与备份恢复 |
| SSH 设备管理 | [SSH 设备管理](devices.md) | 添加 Linux / OpenWrt 设备、校验主机指纹、分组、间隔、阈值与退役 |
| 接口、数据表与文件 | [接口与业务数据](api-storage.md) | API Key / OAuth 2.0 / 设备令牌 / HMAC 认证、自定义只读接口、可视化数据表与文件存储 |
| 事件通知与心跳 | [事件、通知和心跳](events.md) | GitHub Webhook 验签订阅、站内与邮件通知队列、HTTPS 心跳上报 |
| 执行中心 | [执行中心](execution-center.md) | 本机、SSH 与受管 Agent 节点只读巡检、并发与重试控制 |
| 工作流 | [工作流手册](workflows.md) | 编排检查/计算/HTTP/审批/通知步骤、定时与 Webhook/API 幂等触发 |
| MCP 网关 | [MCP 工具平台](mcp.md) | Streamable HTTP MCP 网关、细粒度工具白名单与调用审计 |

## 目录结构速览

| 目录 | 职责 |
|---|---|
| `collector/` | V1 采集、告警与日报引擎（`observe.py`、`fleet.py`、`ddns.py`、`mail.py`、`node.sh`、`probe.sh`） |
| `platform/backend/` | V2 综合运维平台后端（Flask / Gunicorn，提供统一首页、API、数据表、事件、执行中心、工作流、MCP 等） |
| `platform/frontend/` | V2 前端应用（Vue 3 + Vite） |
| `helpers/` | 特权与隔离助手（`svcctl` 服务控制、`numeric` 沙箱计算、`runner` 远端代理、`nas-store` 受限对象存储命令） |
| `deploy/` | 幂等安装/升级/回滚脚本（`install.sh` / `install.py`）、systemd 单元与 Nginx 模板 |
| `tests/` | 单元测试（`tests/unit/`）与参数化冒烟测试（`tests/smoke/`） |
