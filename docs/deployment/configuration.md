# 应用配置

从仓库根目录复制 `.env.example` 为 `.env`，按实际运行环境修改。配置由 `observe_config.py` 加载，优先级为：进程环境变量 > 配置文件 > 代码默认值。可通过 `OBSERVE_ENV_FILE` 指定其他配置文件路径。每行一个键值，支持成对引号，不执行变量展开或命令。修改后重启相关服务。请限制文件读取权限（如 `chmod 600 .env`），不要将真实配置提交到版本库。

## 本机最小配置

- 公网、私网、SSH、NAS、DDNS 和链路均可留空或保持空对象。默认平台来源为 `http://127.0.0.1:13020`。若使用其他端口，请同步调整平台监听端口。
- 采集器和平台分别使用独立且可写的绝对数据目录（默认 `/var/lib/observe` 与 `/var/lib/observe-v2`）。采集器缺少 `settings.json` 时读取 `collector/settings.example.json`。实际登录需要采集器 `password` 文件及平台对应的凭据。
- 新库默认仅初始化本机节点 `ecs`，其余设备、服务与首页快捷方式由管理员按需添加。升级不会删除既有设备、服务或快捷方式。
- 默认仅从本机管理端口进入采集器设置。使用外部反向代理时必须覆盖 `X-Observe-Gateway` 请求头（公网入口设为 `external`）。`OBSERVE_PUBLIC_ORIGIN` 和 `OBSERVE_PRIVATE_ORIGIN` 须填写完整协议与主机（可含端口）且不能相同。公网入口未配置时，公网管理写请求会被拒绝。
- 生产部署请通过[安装、升级与恢复](deployment.md)使用 `deploy/install.sh`。内置 Nginx 模板位于 `deploy/nginx/`，由安装器按入口与证书选项渲染。

## 可选能力与测试

- `OBSERVE_SSH_TARGETS`、`OBSERVE_DDNS_RECORDS` 和 `OBSERVE_LINKS` 使用 `.env.example` 中的 JSON 格式。远端探针读取所在主机的环境变量。NAS 上的受限命令需单独设置 `OBSERVE_NAS_STORE_ROOT`。远端 Agent 需配置 `OBSERVE_AGENT_ENDPOINT` 与独立令牌凭据。
- 运行单元测试需安装 `collector/requirements.txt`、`platform/backend/requirements.txt` 和 `pytest`，执行 `python3 -m pytest tests/unit`。前端在 `platform/frontend` 执行 `npm ci && npm run build`。
- `tests/smoke/` 下的冒烟脚本通过 `OBSERVE_SMOKE_PASSWORD` 等环境变量驱动。单机部署可直接运行 `smoke_local.py` 与 `smoke.py`；涉及公网、远端节点或 NAS 的脚本仅限在隔离测试环境运行，执行期间会写入并清理临时测试数据。

## 升级前核对访问权限

在安装使用的配置文件中设置以下选项，重新执行安装以生成服务环境文件。多个值用英文逗号分隔，无空格。

| 配置项 | 示例 | 未配置时的行为 |
|---|---|---|
| `OBSERVE_MANAGED_CONTAINERS` | `web,worker` | Docker 容器仅提供状态。控制与日志读取要求精确容器名，不接受 ID 或通配符 |
| `OBSERVE_LOCAL_AI_URLS` | `http://127.0.0.1:11434/v1` | 本机 AI 地址不可用。请核对每个配置的完整 Base URL，去掉末尾斜杠。外部模型服务须使用公网 HTTPS，直连且不跟随重定向 |
| `OBSERVE_PRIVATE_SSH_TARGETS` | `nas.lan:22,10.0.0.8:2222,[fd00::1]:22` | 界面添加的非公网设备无法连接。静态 `OBSERVE_SSH_TARGETS` 已声明的主机默认允许端口 22。回环和链路本地地址不可放行 |

- 已受保护的 systemd 服务及别名仅提供状态。修改 SSH 主机或端口后须重新测试并核对指纹。非静态设备重装后，可向管理接口 `POST /api/monitor/devices` 提交 `{"op":"reset_host_key","id":"设备编号","confirm":"nas.lan"}`，非默认端口使用 `[nas.lan]:2222`。重置将暂停采集，请通过独立渠道核对新指纹后再启用。
- 公网反向代理须覆盖网关、Host 和来源 IP，清除 `X-Observe-Source`、`X-Observe-Proof`。平台和采集器应一起升级和回退，以保持内部心跳校验一致。本机直连请使用安装程序输出的 127.0.0.1 地址。
- AI 更换供应商或 Base URL 须重新填写密钥。启用二次验证时，获取模型列表和连接测试也需要近期验证。上游需支持未压缩响应，大小上限为 2 MiB。
- 设备令牌仅支持追加记录和上传文件。请在升级前为监控读取配置独立应用。业务表、文件和 OAuth 令牌签发分别按应用 RPM 限流。同一应用密钥下每类令牌最多同时保留 600 个。匿名查询按来源 IP 和路由限流，未认证的拒绝请求不写入调用表。
