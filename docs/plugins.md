# 预装插件机制

实例镜像在 `/opt/dsh-plugins/` 下带插件目录；**预装哪些由部署配置
`DSH_PLUGINS` 名单决定**（`.env`，空格分隔的目录名）。`deploy/instance/
start.sh` 启动时调用 `deploy/instance/preinstall-plugins.sh`，按名单把
每项 `dsh plugin --profile web add -w file://<dir>` 装进实例的 `web`
profile（profile 是 pnpm workspace，`-w` 是写入 workspace 根所必需；
脚本独立成文件便于 e2e 直接调用验证）。安装记录写在
`$DSH_HOME/.deploy-plugins`：

- profile 在持久卷上，重复启动幂等，不重复安装；
- 从 `DSH_PLUGINS` 名单移除某插件后，下次启动按记录 `dsh plugin
  remove` 卸载；`DSH_PLUGINS=`（显式置空）表示不预装并卸载全部
  ——默认值只在未设置时生效，空名单不会回退成样例默认；
- 名单项必须等于 `/opt/dsh-plugins/` 下的目录名，也等于插件包名
  （diff 重装按 `node_modules/<包名>` 找安装副本；scoped 包未支持）；
- 名单里的插件在镜像中找不到对应目录时打印告警并跳过；
- `dsh plugin add` 失败只记日志、实例照常启动（该实例静默少这个
  插件）——失败不进实例健康状态，验收/排障时看实例启动日志的
  `[dsh-web]` 行确认安装结果；
- `dsh plugin add` 会把包名登记进 `dsh.profile.bundles`，包的
  `dsh.bundle.patch` 指向的补丁文件随之生效。

## 插件包结构（以 `deploy/instance/plugins/dsh-web-sample` 为准）

```
dsh-web-sample/
  package.json        # dsh.bundle.patch + dsh.client 清单
  cordis.patch.yml    # bundle 补丁：把 host.js insert 进插件树
  host.js             # 宿主侧：name/inject/apply(ctx)
  lib/client.js       # 浏览器侧（可选）：__ModuleLoader__.load 工厂包裹
```

要点：

- `cordis.patch.yml` 挂自己用 `- insert: [{id: <插件id>, name: ./host.js}]`，
  `name` 相对包目录解析；改别人配置用 `- id: <目标id>` + 覆盖字段。
- host.js 的 `inject` 声明需要的服务（如 `connection`、`webServer`），
  不声明就停在 pending 永远不 apply。
- 需登录的后端路由用 `ctx.connection.fetch.register`（路径在 `/api` 下），
  未认证请求在 handler 前被拒，不要在 handler 里自己判 cookie。
- 浏览器侧贡献界面：`ctx.slots.register({name:'main',key:<id>},Panel)`
  注册主区面板，`ctx.slots.inject('sidebar.panellist', …)` 挂左栏入口，
  两者 id 相同即点开面板；文案走 `ctx.locale.register/bind`。
- `package.json` 的 `dsh.client.inject` 列 client.js 所需服务对应的包名，
  `exports` 必须有 `./client` 指向 client.js。
- client.js 必须是 `window.__ModuleLoader__.load({id:<包名>, factory:
  require=>{…; return module.exports}})` 工厂形式——combo 服务只原样
  拼接字节，不替插件补包装；原始 CJS 下发后浏览器执行即抛
  `require is not defined`，入口/面板不会出现。

## 新增一个预装插件

1. 在 `deploy/instance/plugins/<插件名>/` 按上面结构放代码（插件代码
   由 `deploy/instance/Dockerfile` COPY 进镜像，新代码要重建镜像，
   `docker compose up -d` 会自动构建）；
2. 把目录名加进 `.env` 的 `DSH_PLUGINS` 名单；
3. 名单在**实例下次启动**时生效（空闲回收后重新拉起或容器重建；
   运行中的实例不会重跑 start.sh；只改名单且目录已在镜像里时
   无需重建，只重建 hub 让新环境生效）；
4. 验证：实例 profile `package.json` 出现依赖、`__DSH_BOOT__` 入口图
   含插件 id（测试见 `tests/e2e/test_a8_plugins.py`）。
