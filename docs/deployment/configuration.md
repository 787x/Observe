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

## 个人部署的兼容设置

使用官方安装器升级后，进入 **登录与审计 → 个人模式** 即可开启或关闭。确认后按提示完成近期身份验证。切换影响所有入口，后续请求和采集自动使用新模式，无需重启。已开始的操作不会中断。

网页选择随平台数据库保存，重启、升级后继续有效。点击「跟随部署配置」恢复 `OBSERVE_SECURITY_PROFILE` 的默认值。显式单项配置始终优先，设备令牌权限独立管理。安装器默认 `OBSERVE_WEB_PROFILE=auto`，仅托管平台启用切换。设置 `OBSERVE_WEB_PROFILE=0` 并重新部署可锁定为部署默认值，已有网页选择保留但不生效。重新启用前请核对原选择。运行时通过 systemd 管理的 /run/observe-policy 目录发布模式，标记不可用时按严格模式处理。

默认使用 `strict`。单人管理且信任本机、局域网和容器的部署，可在 `/etc/observe/observe.env` 设置以下一行。新装使用安装器指定的配置文件。

```dotenv
OBSERVE_SECURITY_PROFILE=personal
```

在新版源码根目录检查并应用。检查只输出待核对的数量，不连接设备，也不打印凭据。

```bash
sudo bash deploy/install.sh --upgrade --compat-check
sudo bash deploy/install.sh --upgrade
```

个人模式允许网页管理普通 Docker 容器、添加私网 SSH 设备及本机和私网 AI 服务。网页管理员因此可以向这些地址发起请求。内网 HTTP 明文传输密钥，优先使用 HTTPS。公网多人管理的实例建议保持严格模式，按需单独授权。以下变量均加 `OBSERVE_` 前缀，多个值用英文逗号分隔。

| 设置 | 效果 |
|---|---|
| `DOCKER_AUTO=1` | 个人模式默认开启。通过服务管理的自动发现或直接填写准确容器名纳管，无需预先修改白名单。跳过特权、额外能力、设备映射、宿主 PID 或挂载 docker.sock 的容器。此筛选不能替代对容器的信任 |
| `DOCKER_AUTO=0` 和 `COMPOSE_PROJECTS=blog,web` | 只自动授权所选 Compose 项目的普通容器。原有精确名单继续生效。之前以只读方式保存的条目需在编辑中取消只读 |
| `LOG_UNITS=ssh.service`、`LOG_CONTAINERS=db` | 单独授予日志读取，填写 systemd 规范名或容器名。日志可能包含敏感数据，不改变启停权限 |
| `SSH_NETWORKS=192.168.1.0/24`、`AI_NETWORKS=10.2.0.0/16` | 分别限定自动授权网段，支持多个 CIDR。个人模式默认允许 RFC1918 和 IPv6 ULA。空值继承模式默认值。未指定网段时可用 `SSH_LAN=0` 或 `AI_LAN=0` 关闭。SSH 精确目标和静态授权继续有效 |
| `AI_LOCAL=1` | 个人模式默认开启，允许 localhost、127.0.0.1 和 ::1。设为 0 回到精确 URL 授权 |
| `AI_REUSE=1` | 个人模式默认开启。编辑已保存模型时，核对新供应商及地址后勾选密钥复用。验证有效期内获取模型、测试、保存共用近期验证 |
| `AI_PROXY=http://127.0.0.1:3128` | 公网 HTTPS 请求经指定 HTTP(S) 代理按 IP 建立 CONNECT 隧道，按原主机名校验证书。代理地址不含凭据，局域网和本机请求直连 |
| `AI_GZIP=1`、`AI_RESPONSE_MIB=4` | 个人模式默认允许 gzip。响应限制默认 2 MiB，可设 1～16，压缩前后分别检查 |
| `TOKEN_LIMIT=1200`、`OAUTH_SOURCE_RPM=120`、`MAX_RPM=1200` | 默认分别为 600、60、600。上限分别是 100000、60000、60000。MAX_RPM 控制应用及接口可保存的最大值，实际配额仍在接口中心设置 |

设备令牌不会自动扩权。在「接口中心」选择应用，核对已保存的设备、链路与接口，点击「开启监控读取（保留现有令牌）」。关闭同样即时生效。普通的「保存授权」仍会撤销旧令牌。恢复严格模式时请另行关闭不再需要的应用授权并清理单项覆盖。

设备重装后，在设备管理选择「重置指纹」，输入界面显示的地址，测试连接并核对新指纹后再启用。删除应用前可保留已撤销的应用及数据，原到期规则不变。确认永久删除会使关联文件立即过期，并异步清理远端副本。

## 严格模式默认权限

在安装使用的配置文件中设置以下选项，重新执行安装以生成服务环境文件。多个值用英文逗号分隔，无空格。

| 配置项 | 示例 | 未配置时的行为 |
|---|---|---|
| `OBSERVE_MANAGED_CONTAINERS` | `web,worker` | Docker 容器仅提供状态。控制与日志读取要求精确容器名，不接受 ID 或通配符 |
| `OBSERVE_LOCAL_AI_URLS` | `http://127.0.0.1:11434/v1` | 本机 AI 地址不可用。请核对每个配置的完整 Base URL，去掉末尾斜杠。外部模型服务须使用公网 HTTPS，直连且不跟随重定向 |
| `OBSERVE_PRIVATE_SSH_TARGETS` | `nas.lan:22,10.0.0.8:2222,[fd00::1]:22` | 界面添加的非公网设备无法连接。静态 `OBSERVE_SSH_TARGETS` 已声明的主机默认允许端口 22。回环和链路本地地址不可放行 |

- 已受保护的 systemd 服务及别名仅提供状态。修改 SSH 主机或端口后须重新测试并核对指纹。非静态设备重装后，可向管理接口 `POST /api/monitor/devices` 提交 `{"op":"reset_host_key","id":"设备编号","confirm":"nas.lan"}`，非默认端口使用 `[nas.lan]:2222`。重置将暂停采集，请通过独立渠道核对新指纹后再启用。
- 公网反向代理须覆盖网关、Host 和来源 IP，清除 `X-Observe-Source`、`X-Observe-Proof`。平台和采集器应一起升级和回退，以保持内部心跳校验一致。本机直连请使用安装程序输出的 127.0.0.1 地址。
- AI 更换供应商或 Base URL 须重新填写密钥。启用二次验证时，获取模型列表和连接测试也需要近期验证。上游需支持未压缩响应，大小上限为 2 MiB。
- 设备令牌默认仅支持追加记录和上传文件。监控读取可以单独开启。业务表、文件和 OAuth 令牌签发分别按应用 RPM 限流。同一应用密钥下每类令牌最多同时保留 600 个。匿名查询按来源 IP 和路由限流，未认证的拒绝请求不写入调用表。
