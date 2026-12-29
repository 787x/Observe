# 执行中心

[文档索引](../README.md) · [安装与恢复](../deployment/deployment.md) · [工作流手册](workflows.md)

在平台导航中进入 **执行中心**（`#execution`）。

## 操作流程

1. 使用管理员账号登录并选择任务归属项目。执行节点在所有项目间共享，任务与结果按项目隔离查询。应用密钥与 Webhook 无权派发任务。
2. 选择一个或多个节点及预设只读检查动作（系统运行时间与核心数、负载、内存与交换空间、根分区容量、非回环接口累计流量）。
3. 配置采样次数（1–10）、间隔（1–30 秒）、单次尝试超时（5–300 秒）、批次并发（1–4）与重试上限（0–3）。全局最多同时执行 4 项任务，每个节点标识同时限 1 项。
4. 查看执行结果与日志。SSH 状态反映上次检查结果，远端 Agent 在 15 秒内有回报视为在线。取消任务会停止后续采样并拒收迟到结果；全局暂停会取消执行中任务并保留排队任务；停用节点会取消其未完成任务。
5. 执行中心仅运行预设只读检查，结果仅接收白名单数值字段，原始标准错误、任意文本与凭据不会写入任务结果。状态不明（`unknown`）时禁止自动重试，需人工核实。

## 节点接入方式

| 节点类型 | 连接方式 | 执行约束 |
|---|---|---|
| 本机节点（`ecs`） | 平台低权限系统账号本机调用 | [inspect.sh](../../helpers/runner/inspect.sh) |
| 受限 SSH 节点 | 独立 Ed25519 密钥 + 固定主机指纹 | 目标机 `authorized_keys` 强制命令，网页不可输入任意主机或命令 |
| 远端 Linux Agent | 主动出站 `HTTPS POST /api/agent/poll` | `observe-runner.service`（`DynamicUser=true` + 固定动作脚本） |

- **SSH 执行节点**：在 `.env` 配置 `OBSERVE_SSH_TARGETS`，并将专用密钥与 `known_hosts` 放入 `/etc/observe/credentials/`（如 `run-hosts`、`run-<节点ID>`，权限 `0600`），由 systemd `LoadCredential` 挂载，切勿复用监控采集或文件存储密钥。
- **远端 Linux Agent**：在平台节点管理中注册节点并保存仅显示一次的令牌。在目标 Linux 主机将令牌写入仅 root 可读的 `/etc/observe/credentials/token`，在 `.env` 配置 `OBSERVE_AGENT_ENDPOINT=https://observe.example.org/api/agent/poll`，执行：

```bash
sudo bash deploy/install.sh --component runner
```

Agent 空闲时每 2 秒轮询一次，异常时自动退避至最多 30 秒，需要 Python 3、系统 CA 证书与到平台公网入口的出站 HTTPS 连接。

## 维护、验证与回退

- 任务与节点状态存储在 `/var/lib/observe-v2/execution.db`，请采用 SQLite 在线备份。调度线程依赖 `OBSERVE_WORKERS=1`（单 Gunicorn 工作进程）。
- 隔离单元测试位于 [test_execution.py](../../tests/unit/test_execution.py)，可执行 `python3 -m pytest tests/unit/test_execution.py`。
- 紧急止血可直接在页面开启全局暂停或停用目标节点；撤销 Agent 令牌后服务端会立即拒绝旧凭据，随后在受管主机执行 `systemctl disable --now observe-runner.service` 停止轮询。
- 版本回退请使用 `sudo bash deploy/install.sh --rollback`，详见[安装、升级与恢复](../deployment/deployment.md)。
