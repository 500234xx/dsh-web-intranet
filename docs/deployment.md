# 部署 dsh-web-intranet

一条命令在一台干净的 Linux + Docker 机器上启动整套系统。

## 步骤

```bash
cd deploy
cp dsh-web.env.example dsh-web.env
# 编辑 dsh-web.env：对外地址 DSH_PUBLIC_ORIGIN、管理员账号密码等
docker compose build   # 构建 hub 镜像和实例镜像
docker compose up -d   # 启动 hub（唯一对外服务）
```

浏览器打开 `DSH_PUBLIC_ORIGIN`（默认 `http://127.0.0.1:8000`）即登录页。

## 组成部分

| 部分 | 位置 | 作用 |
|---|---|---|
| hub 容器 | `deploy/hub/` | JupyterHub：登录、会话、把 `/user/<用户名>/` 的请求（含 WebSocket）转给该用户的实例 |
| 实例容器 | `deploy/instance/` | 每用户一个容器，跑 DSH `0.2.2-rc.2`，由 DockerSpawner 创建 |
| 部署配置 | `deploy/dsh-web.env` | 对外地址、管理员账号、实例资源上限 |
| 数据 | 两个 docker 卷 | `hub-data`（hub 的用户库和日志）+ 每用户 `dsh-web-<用户名>`（DSH 数据和文件） |

浏览器只访问 hub 的端口；实例在 `dsh-web-internal` 内部网络上，没有对外路由，只能访问 hub。

## 地址形状

- 平台页面：`/hub/...`（登录、登出）
- 用户的 DSH：`/user/<用户名>/`
- 未登录访问任何地址都会回到登录页；用户甲的地址只有甲自己能访问（实例里的代理按 hub 会话校验用户名）。

## 配置项（dsh-web.env）

| 变量 | 说明 |
|---|---|
| `DSH_PUBLIC_ORIGIN` | 浏览器访问平台的完整地址（`http(s)://主机:端口`，不带路径）。实例用它计算 DSH 的 `--public-url` 和 `--trusted-host` |
| `DSH_PUBLIC_PORT` | compose 对外发布的端口 |
| `DSH_ADMIN_USER` / `DSH_ADMIN_PASSWORD` | 第一个管理员账号，hub 首次启动时创建 |
| `DSH_INSTANCE_IMAGE` | 实例镜像名，`docker compose build` 产出 |
| `DSH_INSTANCE_CPU_LIMIT` / `DSH_INSTANCE_MEM_LIMIT` | 每实例的 CPU 核数上限和内存上限 |

## 日志

登录记录和实例启停记录写在持久卷的 `/srv/jupyterhub/logs/hub.log`（hub-data 卷），hub 容器重建后仍可查。DSH 侧日志在实例容器内 `/tmp/dsh.log`（容器存活期间可查）。

## 换成门户登录

"验证用户身份"是独立的一层：`deploy/hub/intranet_auth.py` 的
`IntranetAuthenticator`（目前是本地用户名+密码）。

对接门户时：

1. 换 `deploy/hub/jupyterhub_config.py` 里的 `c.JupyterHub.authenticator_class`
   为门户对应的 Authenticator（OAuth、LDAP 等都有现成实现）。
2. 保证新认证返回的**用户名与原来一致**：每用户数据卷按用户名命名
   （`dsh-web-<用户名>`），用户名不变则所有数据不用迁移。
3. `IntranetAuthenticator._bootstrap_admin` 建初始管理员的逻辑可删掉或保留。

除认证层外不需要改其他代码。

## 管理员管账号

当前版本：管理员登录后进 `/hub/authorize`（NativeAuthenticator 自带页面）
可以给已存在的账号授权/停权、在 `/hub/change-password/<用户名>` 重置密码。
新建账号的页面在任务单 A4 实现。

## 已知边界

- 空闲回收（关掉浏览器后按时长停实例、任务在跑时不停）由任务单 A5 实现，
  本版实例不自动停止。
- 实例意外停止后页面自动恢复在 A6。
- 模型转发（密钥留在平台一侧）在 A2：当前实例里没有模型密钥，
  对话框暂时不可用，界面可正常打开。
