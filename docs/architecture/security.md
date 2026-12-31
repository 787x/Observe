# 安全模型与权限边界

[文档总索引](../README.md) · [安装、升级与恢复](../deployment/deployment.md) · [应用配置](../deployment/configuration.md)

Observe 面向个人与小团队自托管场景设计，核心安全策略围绕 **默认最小暴露、入口隔离、二次验证与进程最小权限** 展开。

## 1. 网络入口与会话隔离

- **默认仅监听回环地址**：安装器默认采用 `OBSERVE_ACCESS=local`，采集器（`13010`/`13011`）与平台（`13020`）均仅绑定 `127.0.0.1`，推荐通过 SSH 隧道完成首次初始化与验收。
- **公私入口分离**：当同时配置 `OBSERVE_PUBLIC_ORIGIN` 与 `OBSERVE_PRIVATE_ORIGIN` 时，两个入口的登录会话相互隔离，Origin 与 `X-Observe-Gateway` 标头由后端 [security.py](../../platform/backend/security.py) 强制校验。
- **反向代理标头防护**：使用外部反向代理时必须在代理层覆盖客户端传入的 `X-Observe-Gateway`（公网设为 `external`）、`X-Forwarded-For` 与 `X-Forwarded-Proto`，防止伪造网关来源。
- **CSRF 与 Origin 校验**：管理写请求校验 JSON 类型和 Origin 白名单。浏览器以 `X-Observe-Browser: 1` 启用 HttpOnly、SameSite=Strict Cookie，公网使用 Secure 和 `__Host-` 前缀。可信设备 Cookie 使用部署密钥加密并绑定入口，密钥更换后需重新验证。私网 HTTP 保留本地和 SSH 隧道兼容性，请避免在不可信网络上使用明文 HTTP。脚本继续使用 `X-Session`。
- **升级与回退**：前后端一起发布。首次打开会清除旧的浏览器令牌，需要重新登录。清除本地存储不会撤销服务器记录，必要时在登录与审计页面撤销旧会话和可信设备。回退前撤销新会话，回退后重新登录。

在已受信任的浏览器点击“退出”，默认仅结束当前会话。勾选“同时取消信任此设备”并确认后，平台会撤销当前入口的设备信任记录、结束关联会话并删除本机的信任 Cookie。其他设备的独立信任记录不受影响。

## 2. 认证与二次验证

| 入口 / 场景 | 认证要求 |
|---|---|
| 本机 / 可信私网管理入口 | 管理员密码（首次安装自动生成随机密码存放在 `/var/lib/observe/password`，权限 `0600`），可按策略启用 TOTP、邮箱验证码或通行密钥（Passkey）并自由切换 |
| 公网 HTTPS 管理入口 | 强制多因素验证，可在策略中同时启用多种方式（通行密钥 Passkey、TOTP 动态码/一次性恢复码、SMTP 邮箱 8 位一次性验证码）并在登录或敏感操作时自由选择；支持通行密钥（设备硬件 + 生物识别/PIN）免密一键登录，拒绝 TOTP 与 WebAuthn Challenge 重放 |
| 业务 REST API（`/api/v1/...`） | 按应用配置 API Key、OAuth 2.0（只读 Bearer）、设备令牌（受限追加/上传）或 HMAC-SHA256 签名（120 秒防重放窗口 + Nonce） |
| MCP 网关（`/mcp`） | 独立实例与工具白名单控制，OAuth 令牌自动过滤写入与执行类工具，所有调用记入审计日志 |
| GitHub Webhook | 使用每订阅独立密钥校验 `X-Hub-Signature-256` 原始正文签名与投递 UUID 去重 |

## 3. 进程与特权隔离

Observe 通过 systemd 单元将主平台与高权限/高风险操作解耦：

| 组件 | 运行身份与约束 | 职责边界 |
|---|---|---|
| `observe.service` | 专用低权限系统用户 `observe` | 采集、告警、日报与受限 SSH 探测 |
| `observe-v2.service` | 专用低权限用户 `observe-platform` + `NoNewPrivileges=true` | Web 平台、API、工作流与 MCP 网关，无法直接调用 `systemctl` 或执行任意代码 |
| `observe-svcctl.socket` | 组授权 Unix Socket（`root:observe-svcctl`，`0660`） | 由 [svcctl.py](../../helpers/svcctl/svcctl.py) 严格限定本机服务启停，内置核心服务防停用保护名单 |
| `observe-numeric.socket` | 组授权 Unix Socket（`root:observe-work`，`0660`） | 由 [numeric.py](../../helpers/numeric/numeric.py) 在隔离环境中运行白名单数值计算 |
| `observe-runner.service` | `DynamicUser=true` + `LoadCredential` | 远端受管节点仅执行固定只读脚本 [inspect.sh](../../helpers/runner/inspect.sh) |

## 4. 凭据与 SSH 密钥管理

- **按用途彻底分钥**：监控采集、执行中心、NAS 对象存储各自使用独立的 Ed25519 SSH 密钥与 `known_hosts` 主机指纹文件，禁止混用。
- **目标机强制命令（Forced Command）**：新增 SSH 监控设备与受限 NAS 存储均在目标机 `authorized_keys` 中绑定固定命令，禁止交互式 Shell 登录。
- **systemd `LoadCredential` 注入**：可选凭据统一保存在 `/etc/observe/credentials/`（目录 `0700`，文件 `0600`），由 systemd 按需只读挂载给目标服务，避免凭据暴露在环境变量或命令行参数中。

## 5. 数据备份与敏感信息提示

- 平台数据库（`platform.db`、`business.db`、`events.db`、`execution.db`）与采集器数据库（`metrics.db`）包含访问密钥摘要、Webhook 签名密钥或业务数据，备份时须采用 SQLite 在线备份并加密存放于受限存储。
- 切勿将 `.env`、`/var/lib/observe/password`、`/etc/observe/credentials/*` 或含真实密钥的日志提交到版本控制或公开工单中。
