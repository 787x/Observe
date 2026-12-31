# Observe 接口与业务数据

[文档索引](../README.md) · [安装与恢复](../deployment/deployment.md) · [MCP 工具平台](mcp.md)

在平台导航中分别进入 **接口中心**（`#api`）、**项目与应用**（`#projects`）、**数据与文件**（`#business`）与 **自定义看板**（`#dashboard`）。

## 接入一个应用

1. 创建项目或选择默认项目。添加应用，按需勾选预置状态只读权限。签发密钥并保存到调用端的安全凭据库。重新签发或撤销密钥会使基于旧密钥的凭据失效。
2. 在接口中心切换到同一项目，选择应用和认证方式（默认 API Key）。勾选可见设备、链路并保存授权。未选中的设备不参与汇总。修改授权会撤销已有的派生凭据。
3. 新增自定义接口，填入路径名、来源和字段（支持英文别名）。勾选应用，限额按每应用每接口最近 60 秒统计。保存后可预览，再启用发布。匿名开关默认关闭，显式开启需选择公开资源。回退会一并恢复上一版授权、匿名设置与发布状态。
4. 在调用记录中查看耗时与状态码，同秒重复拒绝会合并。列表从全局最近 60 次中筛选当前项目，配置改动另记入管理审计。

| 认证方式 | 调用方法 |
|---|---|
| API Key | 请求头 `X-API-Key` 或 `Authorization: Bearer <key>` |
| OAuth 2.0 | `POST /api/oauth/token` 使用 Basic（用户名为应用编号，密码为应用密钥），表单 `grant_type=client_credentials`，返回只读 Bearer（1 小时有效） |
| 设备令牌 | 保存认证方式后签发，发送 `X-Device-Token`（90 天有效）。默认允许追加业务记录和上传文件。接口中心可单独开启或关闭已授权资源的监控读取，保留原令牌。文件和业务表读取仍受限 |
| HMAC | 保存方式后签发独立密钥。`Authorization` 为 `HMAC <应用编号>:<小写十六进制签名>`。HMAC-SHA256 输入依次为大写方法、路径、原始查询串、Unix 整数秒、随机串、原始正文，字段间以单个 LF 分隔；时间和随机串分别放入 `X-Time` 与 `X-Nonce`（允许偏差 120 秒，随机串 16–80 位字母数字/下划线/连字符） |
| 临时链接 | 在已授权且已发布的接口生成，10 分钟有效，仅限当前接口和版本，可提前撤销 |

预置 `GET /api/v1/status?project=1` 只返回授权设备标识、在线状态、采样时间和缺测标记。自定义 `GET /api/v1/1/<path>` 支持 `?id=<标识>`，`devices` 数据源支持选择 `scheduled_off` 字段以区分计划关机与异常离线（详见[设备开关机与告警静默](power-schedule.md)）。状态码约定：`401` 检查凭据，`403` 检查授权，`404` 检查接口状态，`429` 等待限流窗口结束。

## 可视化数据表

在 **数据与文件** 中创建表并设置各应用的读写权限，字段支持 `text`、`number`、`bool`，记录默认按编号倒序。示例通过环境变量传入密钥，勿将真实密钥写入文档或脚本：

```bash
curl -fsS -X POST "https://observe.example.org/api/v1/1/tables/sensors" \
  -H "X-API-Key: ${OBSERVE_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"sensor":"room","value":22.5,"unit":"C"}'

curl -fsS "https://observe.example.org/api/v1/1/tables/sensors?field=sensor&value=room&page=1&limit=10" \
  -H "X-API-Key: ${OBSERVE_KEY}"
```

单条记录在路径后追加 `/<id>`，支持 `GET`、`PATCH` 和 `DELETE`。分页上限 100，支持精确匹配。业务层实现位于 [business.py](../../platform/backend/business.py)，当前基于 SQLite。

## 文件存储与恢复

在文件存储页选择应用并启用文件 API。每应用独立配置主存储（本地 SQLite、可选 NAS SSH 或可选 Amazon S3）、暂存大小、配额与保留天数（`0` 表示长期，非零值到期自动清理）。可同时配置副本策略与主存储离线行为（暂存、切换备用或拒绝）。

`POST /api/v1/1/files` 以 `application/octet-stream` 上传原始字节（单次上限 8 MiB）。`GET` 同路径支持 `page=1` 分页（每页 100 条），`GET /api/v1/1/files/<id>` 下载。对象以对象编号和 SHA-256 命名，下载校验失败会自动尝试其他副本，无有效副本时返回 `503`。

- **可选 NAS SSH 后端**：在 `.env` 配置 `OBSERVE_NAS_SSH_TARGET`（如 `ops@198.51.100.20`）与 `OBSERVE_NAS_STORE_ROOT`（如 `/srv/observe-storage`），在 NAS 上部署受限强制命令 [nas_store.py](../../helpers/nas-store/nas_store.py)，并在平台宿主机 `/etc/observe/credentials/` 下放置 `nas-key` 与 `nas-hosts`（权限 `0600`），由 systemd `LoadCredential` 注入，切勿复用监控密钥。
- **备份策略**：业务库 `/var/lib/observe-v2/business.db` 与平台库 `/var/lib/observe-v2/platform.db` 须使用 SQLite 在线备份方式同时保存，并独立备份远端 NAS / S3 对象，禁止直接复制运行中的主数据库文件。
- **后台同步控制**：同步线程由 `OBSERVE_WORKERS=1` 启动，每 30 秒检查到期清理与补传任务。需要暂停同步时可执行 `touch /var/lib/observe-v2/pause-sync`，恢复时移除该标记文件。
- **看板链路汇总**：由 `observe-history.timer` 每分钟从采集器库只读生成 `/run/observe-history/history.json`，按实际探测包加权聚合，历史不足时以灰色显示，导出超过 3 分钟未更新时自动回退至原始采样。

## 业务表导出与迁移

在平台宿主机执行导出脚本可将表定义与记录导出为 JSONL（目标文件已存在时拒绝覆盖）：

```bash
/opt/observe/current/venv/bin/python /opt/observe/current/platform/backend/repository.py \
  /var/lib/observe-v2/business.db /tmp/observe-tables.jsonl
```

导出文件包含业务数据与项目编号，请妥善保管；仅迁移表定义与记录，不含应用授权、文件对象或登录密钥。
