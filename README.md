# Observe

轻量、可自托管的个人基础设施监控与综合运维平台。由 **Collector 采集告警引擎** 与 **Platform 综合运维平台** 组成，默认支持单机最小化安装，按需扩展 SSH 设备采集、服务控制、远端受管节点、对象存储与 MCP 工具网关。

## 核心特性

- **多机监控与告警**：内置本机采集与受限 SSH 远端采集（Linux / OpenWrt），支持 CPU、内存、磁盘/SMART/ZFS/Btrfs 存储健康、网络速率、链路质量、动态域名探测及 SMTP 邮件告警与日报。
- **统一首页与偏好设置**：聚合健康总览、待办异常、自定义快捷方式、多视图切换、深色/浅色主题及配置导入导出。
- **最小权限服务管理**：平台进程以 `DynamicUser` 低权限运行，通过组授权 Unix Socket（`observe-svcctl.socket`）安全管理本机 systemd 服务与 Docker 容器，并内置核心服务防误停保护。
- **API、可视化数据表与文件存储**：支持 API Key、OAuth 2.0、设备令牌、HMAC 签名与临时链接认证；提供自定义只读接口、可视化业务表及本地/NAS/S3 文件存储。
- **事件中心、执行中心与工作流**：支持 GitHub Webhook 验签订阅、HTTPS 心跳上报、受限只读巡检任务（本机 / SSH / 远端 Agent）以及支持人工审批、条件分支与幂等触发的可视化工作流。
- **MCP 工具网关**：内置无状态 Streamable HTTP MCP 网关（JSON-RPC 2.0），支持按应用粒度的工具白名单、限流与调用审计。
- **AI 智能配置**：支持 OpenAI 兼容（Chat Completions & Responses API）、DeepSeek 与 Xiaomi MiMo 预设适配，在 9 大配置场景中通过自然语言生成可视化可勾选配置草稿，支持展开模型推理过程、多模型配置管理、红/绿连接测试与双模式定时巡检告警。
- **一键幂等部署与回滚**：提供 `deploy/install.sh`，支持单机最小化/标准/自定义组件安装、版本化升级、健康检查失败自动恢复及一键回滚。

## 界面预览

| 统一首页 | 运行总览 |
|---|---|
| ![Observe 统一首页](docs/assets/home.png) | ![Observe 运行总览](docs/assets/monitor.png) |

## 架构简图

```mermaid
flowchart LR
  User["浏览器 / MCP 客户端"] -->|HTTPS / SSH 隧道| Proxy["Nginx / 外部反代 / 本机回环"]
  Proxy -->|127.0.0.1:13020| Platform["Platform 平台后端\n(Vue 3 + Flask/Gunicorn)"]
  Platform -->|127.0.0.1:13010/13011| Collector["Collector 采集告警引擎\n(metrics.db)"]
  Platform -->|Unix Socket| Svcctl["svcctl 服务控制助手"]
  Platform -->|Unix Socket| Numeric["numeric 沙箱计算助手"]
  Collector -->|受限 SSH| Nodes["Linux / OpenWrt 设备"]
  Runner["远端 Agent (可选)"] -->|HTTPS 轮询| Platform
```

## 系统要求

- **操作系统**：使用 `systemd` 与 `apt` 的 Debian / Ubuntu（已在 Ubuntu 26.04 LTS 完成从零部署与升级验收）
- **运行环境**：Python 3.11+、Git、可联网访问 `apt` / PyPI / npm
- **默认资源**：单机最小或标准安装仅需 1 核 1 GB 内存即可流畅运行

## 快速部署

在目标 Linux 服务器上克隆仓库并执行安装脚本：

```bash
git clone https://github.com/787x/Observe.git observe
cd observe

# 1. 可选：先执行只读预检（不安装依赖、不修改系统）
sudo bash deploy/install.sh --check --non-interactive

# 2. 准备配置文件（默认仅监听本机回环，适合先通过 SSH 隧道验收）
cp .env.example .env
chmod 600 .env
# 按需编辑 .env 后执行安装
sudo bash deploy/install.sh --config .env --non-interactive
```

仅需本机采集与平台界面时，可使用最小化安装：

```bash
sudo bash deploy/install.sh --minimal --non-interactive
```

首次安装会自动生成随机管理员密码，在可信终端读取：

```bash
sudo cat /var/lib/observe/password
```

通过 SSH 隧道在本地浏览器打开 `http://127.0.0.1:13020`：

```bash
ssh -N -L 13020:127.0.0.1:13020 <user>@<server>
```

### 升级与回滚

```bash
git pull --ff-only
sudo bash deploy/install.sh --upgrade --check
sudo bash deploy/install.sh --upgrade

# 如需回退到上一可用版本
sudo bash deploy/install.sh --rollback --check
sudo bash deploy/install.sh --rollback
```

更多安装选项（公网域名/IP、Let's Encrypt 自动证书、外部反向代理、组件增装）详见 [安装、升级与恢复手册](docs/deployment/deployment.md)。

## 安全模型

- **默认不暴露公网**：首次安装默认仅监听 `127.0.0.1`，公网入口必须显式配置 `OBSERVE_PUBLIC_ORIGIN` 与反向代理标头。
- **公网二次验证**：公网管理入口默认强制二次验证（建议先经本机入口绑定 TOTP 并设为公网验证方式，或配置 SMTP 邮件凭据）。
- **权限最小化**：平台以独立低权限账户运行，特权服务控制与数值计算分别通过独立 Unix Socket 与沙箱单元隔离；SSH 采集与执行均使用独立 Ed25519 密钥与强制命令。

## 目录结构

```text
observe/
├── collector/        # V1 采集、告警与日报引擎
├── platform/
│   ├── backend/      # V2 综合运维平台后端 (Flask / Gunicorn)
│   └── frontend/     # V2 前端应用 (Vue 3 + Vite)
├── helpers/          # svcctl / numeric / runner / nas-store 独立助手
├── deploy/           # 幂等安装脚本、systemd 单元与 Nginx 模板
├── tests/            # 单元测试 (tests/unit) 与参数化冒烟测试 (tests/smoke)
├── docs/             # 安装、配置与各功能模块文档
├── observe_config.py # 统一配置加载模块
└── .env.example      # 全量环境变量示例
```

## 文档导航

- [文档总索引](docs/README.md)
- **安装与运维**：[安装、升级与恢复](docs/deployment/deployment.md) · [应用配置](docs/deployment/configuration.md) · [运维手册](docs/deployment/operations.md)
- **功能指南**：[SSH 设备管理](docs/guides/devices.md) · [开关机与告警静默](docs/guides/power-schedule.md) · [接口与业务数据](docs/guides/api-storage.md) · [事件、通知和心跳](docs/guides/events.md) · [执行中心](docs/guides/execution-center.md) · [工作流手册](docs/guides/workflows.md) · [MCP 工具平台](docs/guides/mcp.md) · [AI 智能配置](docs/guides/ai-assist.md)
- **架构与测试**：[安全模型与权限边界](docs/architecture/security.md) · [本地开发与测试指南](docs/architecture/testing.md)

## 本地开发与测试

```bash
# 运行单元测试
python3 -m pytest tests/unit -q

# 构建前端
cd platform/frontend && npm ci && npm run build
```
