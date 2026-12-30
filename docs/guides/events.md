# 事件、通知和心跳

[文档索引](../README.md) · [安装与恢复](../deployment/deployment.md) · [工作流手册](workflows.md)

在平台导航中进入 **事件与通知**（`#notifications`）。

## GitHub 仓库 Webhook 接入

1. 在事件与通知页选择项目，填写 `owner/repository`。按需填写 `push,issues` 等事件名（留空接收全部）。每个订阅独立生成签名密钥，且仅显示一次。
2. 在目标 GitHub 仓库的 Webhooks 设置中填写订阅地址（`https://observe.example.org/api/hooks/github/<订阅编号>`）和密钥，内容类型选择 `application/json`，保持开启 SSL 验证。
3. 确认 GitHub 发送的 `ping` 出现在收件箱。默认仅启用站内投递；勾选邮件并保存后，后续匹配事件将同步发送给邮件凭据中配置的首个管理员收件人（`ping` 仅投递站内）。暂停订阅后拒收新事件，保留未处理事件与待发邮件。
4. 收件箱分页展示（每页最多 100 条），支持按订阅或失败状态筛选。点击条目可查看投递编号与重试状态。更换密钥后需在 GitHub 同步更新。

## 接收规则与安全边界

- 请求体上限 2 MiB。严格按照 [GitHub Webhook 验签说明](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries) 使用原始请求体校验 `X-Hub-Signature-256`，并核对 `repository.full_name` 与投递 UUID。
- 响应码约定：成功落库 `202`；同订阅重复投递 `200`；投递编号相同但正文或类型冲突 `409`；签名不符 `401`；仓库不符 `403`；未启用 `404`；被过滤事件 `200`（`ignored`）。
- 事件库位于 `/var/lib/observe-v2/events.db`，包含签名密钥与原始正文，须采用 SQLite 在线备份并限制访问权限。投递失败按 30、60、120、240 秒退避重试，第 5 次失败转人工处理。
- 已处理事件正文默认保留约 30 天，审计日志约 90 天；待保留正文总容量上限 512 MiB，超限时返回 `507`。
- 后台任务由单个 Gunicorn 进程在 `OBSERVE_WORKERS=1` 下运行。如需临时暂停事件投递，可创建 `/var/lib/observe-v2/pause-events`（恢复时删除该文件）。

## HTTPS 心跳上报

远端节点（如网关或路由器）可通过定时任务向平台 `POST /api/heartbeat` 上报 HTTPS 心跳。每个站点使用独立令牌，平台通过 `/etc/observe/credentials/pulse`（由 systemd `LoadCredential` 注入）校验令牌摘要与时间戳（允许偏差 120 秒）。

当存在 `forward-pulse` 标记时，平台会将校验后的心跳转发至本机采集器回环地址，与 SSH 采集形成联合在线判定。若对应设备配置了计划关机或按需开机策略并启用 `suppress.heartbeat`，在静默窗口内会自动抑制心跳超时告警与首页心跳待办，详见[设备开关机与告警静默](power-schedule.md)。

## 验证与回退

- 单元测试位于 [test_events.py](../../tests/unit/test_events.py)，可使用 `python3 -m pytest tests/unit/test_events.py` 进行隔离验证。
- 故障排查优先查看 `journalctl -u observe-v2 -n 100 --no-pager` 以及 `/var/lib/observe-v2/pause-events` 标记状态。
- 出现订阅异常时优先暂停对应订阅或后台任务；版本级回退请使用 `sudo bash deploy/install.sh --rollback`，详见[安装、升级与恢复](../deployment/deployment.md)。
