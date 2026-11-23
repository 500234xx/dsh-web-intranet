# 预装插件与工具箱插件包结构

实例内的插件分两层来源，职责严格分离：

1. **系统必须件（预装通道，`DSH_PLUGINS`）**：镜像 `/opt/dsh-plugins/` 下的 5 个平台骨架插件（`dsh-web-nav`、`dsh-web-market`、`dsh-web-browser-sidebar`、`dsh-web-entry-menu`、`dsh-web-default-model`），由 `start.sh` 调用 `preinstall-plugins.sh` 在实例启动时固定装入 `web` profile，不出现在工具箱目录、用户不可卸载。
2. **可选与业务插件（工具箱通道，ADR 0001）**：业务场景插件（如督办 `dsh-web-supervision`）与内网化官方可选件一律打包为 `.tgz` 经运营管理台上架进目录；用户在「工具箱」整页点击安装/卸载改写个人声明，插件类优先即时热装并同步写入 `$DSH_HOME/.market-fulfilled`，实例下次启动时由 `fulfill-plugins.sh` 在 `dsh web` 启动前完成幂等安装与撤声明卸载（技能与 MCP 则在 `dsh-web-market/host.js` 启动时秒级履约）。

## 插件包结构（以 `deploy/instance/plugins/dsh-web-sample` 脚手架为例）

```
dsh-web-sample/
  package.json        # dsh.bundle.patch + dsh.client + dsh.kind 清单
  cordis.patch.yml    # bundle 补丁：把 host.js insert 进插件树
  host.js             # 宿主侧：name / inject / apply(ctx)
  lib/client.js       # 浏览器侧（可选）：window.__ModuleLoader__.load 工厂包裹
  locale/zh.json      # 多语言词条（可选）
```

开发要点：

- `cordis.patch.yml` 挂自身宿主模块用 `- insert: [{id: <插件id>, name: ./host.js}]`。
- `host.js` 必须显式在 `inject` 中声明依赖的服务（如 `connection`、`mcpManager`），需登录的后端接口统一通过 `ctx.connection.fetch.register` 注册在 `/api/` 下。
- 浏览器端 `lib/client.js` 必须采用 `window.__ModuleLoader__.load({ id: '<包名>', factory: (require) => { ... return module.exports; } })` 包装（combo 服务原样拼接字节，裸 CJS 在浏览器会抛 `require is not defined`）。
- 工具箱三类包通过 `package.json` 的 `dsh.kind` 标识（`"plugin"` / `"skill"` / `"mcp"`，缺省按 `"plugin"` 处理）：技能包根含 `SKILL.md`，MCP 包声明 `dsh.mcp` 连接规格（可用 `${JUPYTERHUB_API_TOKEN}` 占位实例令牌）。
