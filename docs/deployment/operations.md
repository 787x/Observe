# Observe 运维手册

[文档索引](../README.md) · [安装、升级与恢复](deployment.md) · [应用配置](configuration.md) · [SSH 设备管理](../guides/devices.md)

## 日常告警与日报

在采集器设置页（`#settings`）可配置 SMTP 邮箱、收件人、全局告警阈值与每日汇总报告。

- 配置邮件时填写 SMTP 地址、端口、SSL 或 STARTTLS、登录名、授权码、发件人和收件人（多个收件人以英文逗号分隔）。测试发送与保存配置为两个独立操作。
- 在告警日报页（`#events`）可预览昨日汇总、查看活跃告警与待发邮件队列。队列积压时请检查宿主机网络、SMTP 凭据与收件地址。
- 默认全局规则下，普通监控与 Web 探测连续 3 次异常触发告警，资源超限连续 5 次触发。告警按状态变化去重并记录恢复；单设备覆盖阈值优先于全局值。

| 默认阈值项 | 参考值 |
|---|---|
| CPU、内存 | 90% |
| 存储卷占用 | 85% |
| 热区、硬盘温度 | 80°C、50°C |
| 网络丢包、延迟 | 20%、150 ms |
| 采样保留期 | 30 天 |

降低保留天数会在后续采集周期自动清理超期样本。网卡流量按相邻样本计数器差值累加，包含内网与隧道流量，不直接等同于云厂商账单流量。

## 首页、偏好设置与本机服务管理

- **统一首页与偏好设置**：登录后默认进入 `#home` 综合首页，可在 `#prefs` 配置默认进入页、深色/浅色/跟随系统主题、自动刷新频率、默认项目筛选以及配置 JSON 导入导出。配置保存在 `platform.db` 的 `prefs` 表中。
- **本机服务管理（`#services`）与最小权限助手**：`observe-v2` 以低权限 `DynamicUser` 运行，仅通过组授权 Unix Socket `/run/observe-svcctl.sock`（`observe-svcctl.socket` + `observe-svcctl@.service`）调用 [svcctl.py](../../helpers/svcctl/svcctl.py)。助手支持自动发现本机 systemd 服务与 Docker 容器、查询日志及启停控制，并内置保护名单防止误停 `observe`、`observe-v2`、`nginx`、`ssh` 等核心服务。
- 如需关闭页面服务控制能力，在宿主机执行：

```bash
sudo systemctl disable --now observe-svcctl.socket
```

## 只读巡检命令

在部署宿主机上执行以下命令检查服务与定时器健康状态（共享日志前请务必脱敏）：

```bash
systemctl status observe.service observe-v2.service
systemctl list-units 'observe*' --no-legend
systemctl list-timers 'observe*' --no-legend
journalctl -u observe -u observe-v2 -n 100 --no-pager
curl -fsS http://127.0.0.1:13020/ >/dev/null && echo "Platform OK"
```

使用内置 Nginx 与自动证书时，可额外检查：

```bash
sudo nginx -t
systemctl list-timers observe-renew.timer
journalctl -u observe-renew.service -n 50 --no-pager
```

## 备份、升级与恢复

- **数据目录**：采集器数据位于 `/var/lib/observe/`（含 `metrics.db`、`settings.json`、`password` 及设备 SSH 密钥与指纹），平台数据位于 `/var/lib/observe-v2/`（含 `platform.db`、`business.db`、`events.db`、`execution.db`）。请使用 SQLite 在线备份方式定期导出，并妥善保管至独立存储。
- **升级与回滚**：标准升级、版本保留（最近 3 份代码与备份）、自动故障恢复与手动回滚流程请严格按照[安装、升级与恢复](deployment.md)执行 `sudo bash deploy/install.sh --upgrade` 与 `--rollback`。
