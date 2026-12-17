# 离线能力与服务预装目录（通用标准投放机制）

本目录为「渝电小信」底座通用的**离线预装投放点**（`.gitignore` 仅保留本说明文件，严禁向底座仓库提交垂直业务包或现场密钥）。

将任意符合底座开放标准的业务应用、技能包、MCP 连接器、数字员工定义或内网服务配置按下方子目录放入后，执行 `bash install.sh`（自动识别）或随时运行 `cd deploy && ./dshctl.sh preload <预装目录>` 即可一键幂等装载；**全部装载结果均为 `/ops` 中可编辑、可授权、可卸载的普通配置，绝不写死在源码中**。

## 目录结构约定（全部按需可选）

```text
preload/
├── apps/        # 标准原生 .tgz 全栈业务应用或工作台插件（自动过 8 项预检并部署隔离容器）
├── skills/      # 标准 agentskills.io 技能包（.zip 或 .md，自动按名称幂等更新）
├── mcps/        # 标准 MCP 连接器 JSON（支持单服务对象或 mcpServers 多服务映射）
├── presets/     # 标准数字员工 JSON（可关联上述技能与连接器）
└── services/    # 模型池、HTTP 组件服务与能力槽绑定 JSON（密钥一律使用 ${ENV_VAR} 占位符）
```

## 常用命令

```bash
# 1. 仅预检待装载项（零写入）
cd deploy && ./dshctl.sh preload /path/to/preload --dry-run

# 2. 正式幂等装载（默认新建能力为 assigned 定向授权，不暴露给未授权员工；已有项保留原授权）
UPSTREAM_API_TOKEN="<现场令牌>" ./dshctl.sh preload /path/to/preload
```
