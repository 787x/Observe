# Observe 安装、升级与恢复

适用于使用 systemd 和 apt 的 Debian / Ubuntu，建议 Python 3.11 或更高。需要联网访问 apt、PyPI、npm，安装器从当前仓库构建，请使用可信的源码版本。先在独立测试机验证。原 ecs 归档和旧版线上实例需独立迁移。

## 首次安装

从仓库根目录执行。安装器需要 root 权限创建服务账户、安装依赖、写入系统配置和启用服务。检查模式不安装软件，不启动服务。

```bash
sudo bash deploy/install.sh --check --non-interactive
sudo bash deploy/install.sh
```

首次没有 .env 且连接终端时进入向导。已有 .env 时读取它。自动化可用以下流程。

```bash
cp .env.example .env
chmod 600 .env
# 编辑 .env 后执行
sudo bash deploy/install.sh --config .env --non-interactive
```

仅需本机采集和平台，可执行 `sudo bash deploy/install.sh --minimal --non-interactive`。首次安装默认生成随机管理员密码，使用 `sudo cat /var/lib/observe/password` 在可信终端读取。配置了自定义数据目录时改用相应路径。

远程服务器默认只监听本机。在客户端执行 `ssh -N -L 13020:127.0.0.1:13020 user@server`，再打开 http://127.0.0.1:13020 。端口须与 OBSERVE_PLATFORM_PORT 一致。

## 组件

| OBSERVE_PROFILE | 组件 |
|---|---|
| minimal | collector、platform |
| standard（默认） | 最小模式加 history、numeric、svcctl 和 Nginx 支持 |
| custom | OBSERVE_COMPONENTS 指定的逗号分隔组件，自动补足依赖 |

选择本机或外部代理模式时不安装或接管系统 Nginx。选择内置私网或公网入口会补齐平台和 Nginx。平台需要采集器，history 需要采集器，numeric 和 svcctl 需要平台。安装器自动创建 observe、observe-platform 账户及相应辅助组。标准模式包含服务控制能力，需要限制管理入口访问。

```bash
sudo bash deploy/install.sh --component numeric --component svcctl
```

重复执行会保留已有组件。只安装远端代理时，在目标机器上预置仅 root 可读的 /etc/observe/credentials/token，设置 OBSERVE_AGENT_ENDPOINT 为 HTTPS 轮询地址，执行 `sudo bash deploy/install.sh --component runner`。注册和令牌签发在管理平台完成。

可选凭据放在 /etc/observe/credentials 下，目录权限 0700，文件权限 0600。平台按存在情况加载 mail、pulse、hb-local、run-hosts、run-节点ID、nas-key 和 nas-hosts。新增凭据后重跑安装器。NAS 受限脚本在 NAS 主机上单独配置。详见[应用配置](configuration.md)。

## 网络入口

| OBSERVE_ACCESS | 参数和行为 |
|---|---|
| local | 默认仅本机，建议用 SSH 隧道 |
| private | OBSERVE_PRIVATE_ORIGIN 填本机已分配的私网或 Tailscale IPv4 地址，如 http://10.0.0.8:3020 。明文 HTTP 只能用于可信网络 |
| ip | OBSERVE_PUBLIC_ORIGIN 填 https:// 加公网 IPv4 |
| domain | OBSERVE_PUBLIC_ORIGIN 填 https://panel.example.org ，需先完成 DNS 解析 |
| external | 填写外部 HTTPS Origin，使用已有代理，允许非标准端口 |

Origin 不含路径、查询参数或末尾斜杠。公网管理默认要求邮件验证，首次请先经本机入口绑定 TOTP 并设为公网验证方式，或配置 mail 凭据。请保留本机恢复通道。

内置入口使用 /etc/nginx/conf.d/observe.conf。确认系统 nginx.conf 包含该目录。安装器检查已有同名站点和已托管文件的手工改动。使用已有站点时优先选择 external。在外部代理的 HTTPS 站点内配置以下规则，端口按实际值替换。必须覆盖来自客户端的网关标头。

```nginx
location / {
    client_max_body_size 8m;
    proxy_pass http://127.0.0.1:13020;
    proxy_set_header Host $http_host;
    proxy_set_header X-Observe-Gateway external;
    proxy_set_header X-Observe-Source "";
    proxy_set_header X-Observe-Proof "";
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
}
```

### 证书

- auto 要求设置 OBSERVE_ACME_EMAIL，并同意 Let's Encrypt 服务条款。确保公网 HTTP 80 可供 ACME 验证，HTTPS 443 可达。安装器使用隔离的 Certbot 环境和 webroot，公网 IP 按 [Let's Encrypt 的 Certbot 说明](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)使用短期证书。observe-renew.timer 每六小时检查续期，成功后检查并重载 Nginx，失败触发告警。
- 首次自动签发失败时仅保留本机访问，退出码为 2。修复原因后重跑安装器，保存的配置仍保留目标公网地址。已有实例升级时签发失败会在切换前终止。
- existing 使用 OBSERVE_TLS_CERT_PATH 和 OBSERVE_TLS_KEY_PATH 指向绝对路径。安装器检查有效期、名称和密钥匹配，证书链与续期由管理员负责。
- external 由外部代理负责证书和续期，安装器不发布额外站点。

## 升级和回滚

```bash
git pull --ff-only
sudo bash deploy/install.sh --upgrade --check
sudo bash deploy/install.sh --upgrade
sudo bash deploy/install.sh --rollback --check
sudo bash deploy/install.sh --rollback
```

升级前可执行 `sudo bash deploy/install.sh --upgrade --compat-check`（等同于 --check）。核对[个人模式与单项授权](configuration.md)后再升级。新快照额外记录主密钥指纹，恢复前核对文件格式及指纹。旧快照无指纹时只检查对应版本需要的密钥是否存在及格式。指纹无法替代密钥，也不能证明数据库内容与凭据匹配。

升级默认读取 /etc/observe/observe.env。需要变更时可编辑该文件或显式传入 --config。其余环境文件、systemd 单元和站点由安装器生成。数据目录位于 /var/lib/observe 和 /var/lib/observe-v2。允许独立的 /var/lib/observe-* 实目录，不支持升级时原地改路径。

新版本先在 /opt/observe/releases 下准备独立的 Python 环境和前端产物。切换期间服务短暂停止，完整复制数据目录和凭据到 /opt/observe/backups，版本目录中的 managed 保存已生效的配置与单元。健康检查覆盖启用的单元、采集器认证数据接口、心跳接口及平台首页。检查失败时恢复升级前的数据和版本。

保留三份快照及其引用的代码版本，优先保留比当前版本旧的快照。连续回滚逐次向前查找更早的版本。回滚前的安全快照标记为 forward-only，不参与下一次自动选择。**恢复会覆盖备份时间之后的数据库写入**，确认提示前请另存需要保留的数据。无人值守回滚须显式传入 --yes。回滚会一并恢复托管配置和凭据目录。外部证书、系统软件包、NAS 对象及外部服务不会随本机版本切换回退。请将重要备份另存到独立存储。

## 验证与排障

```bash
systemctl status observe.service observe-v2.service
journalctl -u observe -u observe-v2 -n 100 --no-pager
systemctl list-timers 'observe-*'
sudo nginx -t
python3 -B tests/unit/test_install.py -v
```

仅在启用相应组件时运行对应检查。发现非托管目录、服务、配置或端口冲突时，先核对归属，保留原文件。不要通过删除原数据或伪造安装标记绕过检测。异常断电、磁盘故障或备份损坏需要人工恢复，先保存 current 指向、备份目录及服务日志。

第四阶段在干净 Linux 环境验证真实安装、重复升级、管理员登录、远端节点、证书续期和故障恢复。

### 数据库与凭据迁移

- 安装器使用 /run/observe-install.lock 串行化写操作。切换前停止服务并保存数据目录（含 SQLite 日志文件）、凭据和托管配置。恢复时先在各目录所在文件系统暂存，全部准备好再逐个替换。恢复中断时保留快照和诊断目录。新增组件的失败目录以 .failed-版本号隔离，手动回滚移除的组件数据以 .retired-快照号隔离。
- 启动时将既有 S3 配置与应用 HMAC 密钥迁移为带版本的认证密文。主密钥位于 /etc/observe/credentials/store-key，由 systemd 传给平台。请将主密钥与数据库配套备份，限制快照访问权限。丢失密钥时请恢复匹配的凭据，不能用新密钥解密旧数据。旧快照可能仍含明文。回退旧程序必须同时恢复旧数据库和凭据。
- 在线备份使用 SQLite 备份接口。仅复制正在使用的主数据库文件可能遗漏 WAL 中已提交的记录。NAS 和 S3 中的副本不在本地备份内。删除已撤销的应用会立即使其文件过期，后台重试删除远端副本。
- Python 应用依赖版本固定在 deploy/python-constraints.txt，证书工具依赖见 deploy/acme-requirements.txt。前端在临时目录使用非特权账户构建。域名入口默认只监听 IPv4，显式设置 OBSERVE_PUBLIC_IPV6=1 才同时监听 IPv6。启用前请检查防火墙和 DNS。内置 HTTPS 入口发送有效期 180 天的 HSTS 响应头。
