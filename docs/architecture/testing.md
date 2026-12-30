# 本地开发与测试指南

[文档总索引](../README.md) · [应用配置](../deployment/configuration.md) · [安全模型](security.md)

## 1. 开发环境准备

在仓库根目录准备 Python 虚拟环境与前端依赖：

```bash
# Python 依赖（采集器 + 平台后端 + pytest）
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r collector/requirements.txt -r platform/backend/requirements.txt pytest

# 前端依赖
cd platform/frontend
npm ci
```

## 2. 前端构建与开发

`platform/frontend/classic.mjs` 会在构建阶段读取 `collector/index.html` 与 `node_modules/tweetnacl/nacl-fast.min.js`，无需额外手工准备外部离线包。

```bash
cd platform/frontend

# 生产构建（产物输出至 platform/frontend/dist/）
npm run build

# 本地开发服务器
npm run dev
```

## 3. 单元测试（`tests/unit/`）

单元测试完全不依赖线上服务器或真实外部网络，可直接运行：

```bash
python3 -m pytest tests/unit -q
```

### Linux 专属部署与模板校验

`tests/unit/test_install.py` 会验证安装模式、重复初始化、旧版保护、自动签发失败降级、升级/回滚机制，并在 Linux 上调用 `systemd-analyze verify` 与 `nginx -t` 校验单元和代理模板：

```bash
python3 -B tests/unit/test_install.py -v
```

> 在 Windows 上运行 `pytest tests/unit` 时，Linux 专属检查会自动标记为 `skipped`，属预期行为。

## 4. 冒烟测试（`tests/smoke/`）

冒烟测试面向已运行的隔离测试实例，所有目标地址与凭据均通过环境变量注入（详见 [smoke_config.py](../../tests/smoke/smoke_config.py)）。**严禁指向生产环境运行**，部分脚本会创建并清理临时项目、设备或重启测试节点 Agent。

### 单机最小验收（无需公网域名或 NAS）

通过 SSH 隧道将测试机 `127.0.0.1:13020` 转发到本地后，设置管理员密码即可运行：

```bash
export OBSERVE_SMOKE_PASSWORD="<test-admin-password>"

# 1. 核心 API 与登录登出冒烟
python3 tests/smoke/smoke_local.py

# 2. Playwright 浏览器端到端冒烟（导航、设备、主题切换、项目隔离/吊销）
python3 tests/smoke/smoke.py
```

### 专项冒烟脚本一览

| 脚本 | 覆盖范围 | 额外前提 |
|---|---|---|
| `smoke_local.py` | 首页、监控、服务、执行、工作流、MCP 基础接口与登录登出 | 仅需本机入口与密码 |
| `smoke.py` | 移动端视口登录、设备列表、主题切换、项目隔离与吊销 | 需本机入口与 Playwright |
| `smoke_auth.py` | 公私网认证隔离与二次验证 | 需配置公网入口与邮件/TOTP |
| `smoke_api.py` / `smoke_business.py` | 自定义接口、数据表与文件存储 | 需对应存储后端 |
| `smoke_events.py` / `smoke_flows.py` / `smoke_mcp.py` | Webhook、工作流与 MCP 双客户端调用 | 需隔离测试环境 |
| `smoke_execution.py` | 本机/SSH/远端 Agent 联合巡检 | 需配置隔离测试节点 |

## 5. 提交前自检清单

```bash
# 1. 单元测试通过
python3 -m pytest tests/unit -q

# 2. 前端干净构建通过
(cd platform/frontend && npm ci && npm run build)

# 3. 确认未误纳入 .env、本地数据库或私有配置
git status -s
```

## 6. 持续集成（GitHub Actions）

仓库在 `.github/` 下配置了分层自动检查与依赖更新：

| 文件 | 触发时机 | 覆盖内容 |
|---|---|---|
| `.github/workflows/ci.yml` | Push (`main`) / PR / 手动 | 前端 `vue-tsc` 类型检查 + 干净构建与产物校验、Python 3.11~3.13 单元测试（含 Linux `systemd-analyze` / `nginx -t` / 回滚事务校验，0 skipped）、Python 编译/Ruff（含显式后端全局白名单）、Shell POSIX 语法/ShellCheck、LF 换行符、JSON 与 `.env.example` 一致性校验、文档站内死链检查 |
| `.github/workflows/security.yml` | Push (`main`) / PR / 每周定时 / 手动 | Gitleaks 密钥防泄漏扫描、CodeQL（Python + JS/TS）、Bandit 安全扫描（阻断 High 及相对 `.bandit-baseline.json` 新增的 Medium+ 问题）、`pip-audit` 与 `npm audit` 依赖漏洞审计 |
| `.github/workflows/e2e-install.yml` | Push (`main`) / PR / 每周定时 / 手动 | Ubuntu 虚拟机真机从零 `--check` 与标准安装（含 `collector` / `platform` / `svcctl` / `numeric` / `history`）、`smoke_local.py` 与 Playwright `smoke.py` 全路由零 JS 报错冒烟、以及 `--upgrade` 升级与 `--rollback` 回滚验收 |
| `.github/dependabot.yml` | 每周定时 | 自动检查 `collector`、`platform/backend`、`platform/frontend` 与 `github-actions` 依赖更新 |
