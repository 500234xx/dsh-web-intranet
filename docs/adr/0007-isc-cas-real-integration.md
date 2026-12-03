---
status: Accepted
date: 2026-12-02
supersedes: null
superseded_by: null
---

# ADR 0007：接入重庆真实 ISC-SSO（Apereo CAS 3.0）——账号密码 `fm1` 表单直连（RSA 上行）路线 B 落地

- 日期：2026-12-02
- 状态：已采纳（内网真机实测驱动，经维护者拍板：路线 B = 清退早期 OAuth2 手册假定的 SM2/SM3 五步预检流，源头直改为标准 CAS 3.0 `fm1` 账号密码表单直连 + `aostaritEncrypt` RSA 上行加密）

## 背景

仓内早期按通用 ISC 对接手册把真实统一身份实现假定为 **OAuth2 变种三步**（`/isc_sso/oauth2.0/authorize` → `accessToken` → `profile`）。2026-11 起进重庆内网实测 `http://cas.cq.sgcc.com.cn/isc_sso`，确认真实部署是 **Apereo CAS 3.0**，开放 `login` / `p3/serviceValidate` / `serviceValidate` / `logout` 与 `/isc_sso/v1/tickets` REST，OAuth2 配置进内网直接无法登录。

对接平台身份有两条路线：

- **路线 A（`cas_sso`，终态推荐）**：标准 CAS 3.0 浏览器跳转单点登，平台回调 `service` 须在 ISC 侧逐条前缀登记白名单；
- **路线 B（`cas_direct`，白名单批复前的过渡）**：Hub 页内收集本人域账号口令，平台后端在单次请求内存内代取 `ST` 再 `p3/serviceValidate` 验票，借用一个**已入白名单**的 `DSH_ISC_VERIFY_SERVICE`。

对路线 B 的账密上行方式，2026-11 的早期情报（照抄 OAuth2 手册）给出「`preLoginValidate/check` → `preLogin/check` → `login` 五步 + 前端 `sm_encrypt.js` 国密 SM2/SM3」的报文流。2026-12-02 抓取真实登录页与前端脚本后**证伪该情报**：

1. 真实登录页是**标准 CAS `fm1` 单表单直投**，根本没有 `preLoginValidate/check`、`preLogin/check` 两个 JSON 预检端点；
2. 登录页内联 `var options = { encryptKey:"<258 hex modulus>#010001", smPass:false, isIE8:true }; aostaritEncryptUtils.init(options)`；
3. 前端 `aostaritEncrypt.string.encrypt(v, force)` 仅当 `smPass==true || force` 才加密——故 **`username` 明文 `encodeURIComponent`、`password` 以 `force=true` 强制加密**；
4. `isIE8=true` → 加密走 **Dave-Shapiro `RsaUtils`**：密文 = `encryptedString( md5(pwd) + Random8 + pwd )`，`#` 前为 modulus、后为 exponent；国密 SM2 只是 `isIE8=false` 的回退分支；
5. 防重放三元组 `sign = SM3(requestTime + "," + nonce)`；
6. `p3/serviceValidate` 的 `<cas:user>` 是 URL 编码 JSON，实测字段无口令，但结构含 `iscAdCode` 等；且 **`iscAdCode` 可能不等于登录输入账号**（实测登录名与 `iscAdCode` 不同）。

实测用真实账号走「GET login → RSA 加密口令 → POST login（禁跟 302）→ 取 `ticket` → `p3/serviceValidate`」全链路：`POST` 返 `302` 携 `ticket`、验票返 `200`，未触发滑块/短信/风控。

## 决定

1. **路线 B 生产实现直接改为标准 CAS 3.0 `fm1` 账号密码表单直连 + `aostaritEncrypt` RSA 上行**（[`deploy/hub/isc_cas.py`](../../deploy/hub/isc_cas.py) `authenticate_cas_direct`）：
   - 单 `POST /isc_sso/login`（`application/x-www-form-urlencoded`，禁自动跟随 302）：字段 `appId`、`authMode`、`username`、`password`、`captchaPattern`、`execution`、`_eventId=submit`、`messageCode=""`、`requestTime`、`nonce`、`sign`；从 `Location` 取 `ST` 后立即 `p3/serviceValidate` 验票。
   - **彻底清零旧五步流**：删除 `preLoginValidate/check`、`preLogin/check` 调用与 `_check_prelogin_json`，联调容器 `mock-isc` 同步删除对应端点，禁止保留任何双轨兜底。
2. **新增 [`deploy/hub/rsa_isc.py`](../../deploy/hub/rsa_isc.py)**：纯 Python 标准库复刻 `RsaUtils.encryptedString`（16-bit 小端拼块、无 PKCS#1 填充、按 `chunkSize=2*biHighIndex(n)` 分块 `pow(block,e,n)`、每 digit 4 位小写 hex），`encrypt_isc_password = encryptedString(md5(pwd)+Random8+pwd)`。
   - **字节级背书**：用现场抓取的真实 `RsaUtils.js` 对多组输入交叉对拍，Python 与 JS 输出逐字节全等（256 hex），并已固化进单测。
   - 红线：payload 必须全落 `[0,255]`（口令/MD5/随机串均 ASCII），越界即拒绝，避免与 JS `charCodeAt` 的 UTF-16 语义分叉。
3. **`sm_crypto.py` 收敛为回退与防重放用途**：保留 `sm3_hex`（防重放 `sign` 与国密分支共用）、`encrypt_isc_field`（仅 `isIE8=false` 回退）；防重放统一 `sign = SM3(requestTime + "," + nonce)`，由 `isc_cas` 与 `mock-isc` 共用同一实现。
4. **平台 `username` 主键 = `<cas:user>` 档案 `iscAdCode`**（兜底 `iscUserSourceId`），JIT 建档 / 准入判定 / 审计一律锚定 `iscAdCode`，绝不以登录输入框账号回填。
5. **不可逾越的安全红线（路线 A/B 共用，回归单测锁死）**：
   - `<cas:user>` 解码 JSON 后在同一函数内第一时间递归剔除键名含 `password`/`pwd`（不区分大小写）者，严禁进 `auth_state`、平台接口、`isc_users.raw`、日志或异常文本；
   - 平台数据库与 API **零业务口令留存**；口令仅在单次登录栈帧内存瞬时存在，`CookieJar` 用后即焚、不落 `TGC`、不访问第三方业务回调；
   - 命中 `L-100514`..`L-100517`、`picture_code`/`captcha_popup` 或登录非 302 时**立即抛错零重试**，并叠加「按 user+ip 失败达阈值」防锁号限流；
   - 未获准入账号双层 `403` 零容器唤醒；`DSH_ISC_VERIFY_SERVICE` 必须是已入白名单地址。

## 后果

- 正面：路线 B 与真实内网逐字节对齐，可在 `service` 白名单批复前先行上线试运行；批复后仅改 `.env` 的 `DSH_ISC_MODE=cas_direct → cas_sso` 即零代码切路线 A。`rsa_isc.py` 零第三方依赖，适配纯离线镜像。
- 代价：路线 B 由平台后端代持口令瞬时登录，安全敏感面高于路线 A，故定位为**过渡**，白名单落地后应尽快切路线 A 并择机退役 `cas_direct` 与 OAuth2 遗留分支。

## 如实声明的未验证边界

- ADR 记录的实现已进生产代码并过仓内 `ruff` 与 CAS 相关单元测试（`tests/unit/test_isc_cas_auth.py` 全绿，含 RSA 对拍、SM2/SM3 向量、五步改表单直连后的端到端 mock 回归、脱敏与风控即停）；
- **尚未在真实 Hub 起栈做端到端 UI 登录验收（T9）**：本环境无 Docker，`verify.py fast` 的 `compose-config` 与依赖容器的用例无法在此机验证；离线机需 `./dshctl.sh up` 后对照 `release-acceptance.md` 实机核销；
- RSA 与真实 `RsaUtils.js` 的字节级一致为**现场抓取脚本一次性对拍**结论（真实 `encryptKey` 模数随登录页动态下发，本 ADR 未固化任何真实模数或账号）。

## 附注增补（2026-12-02）：门户内置通讯录组织树逆向探针（Q3/T7 组织来源拍板证据）

路线 B 验票通过后，对「组织来源选项③：门户内置通讯录」做了一次独立只读逆向探针（人工登录门户、复用浏览器会话、纯只读、不下人员敏感列）：

1. **接口签名（已复现）**：展开节点 `POST http://portalnew.cq.sgcc.com.cn/up//apps/rest/address/getTreeNode?_=<ts>`（`application/x-www-form-urlencoded`，body `id=<父节点id>`；不带 `id` 返回公司根 `506SCQDL 国网重庆市电力公司`；URL 中的 `//` 为前端 `$.path` 拼接原样），必带请求头 `X-Requested-With: XMLHttpRequest`；人员分页为 `GET .../queryUserByOrgid?orgId=&pageNo=&pageSize=`，手机/邮箱等敏感列走逐人 `extendInfo`。
2. **两个实测陷阱**：① 返回的 `pId` 是显示码前缀（如 `506DXTGS`）而非本次展开父节点的 `id`，重建树必须锚定「BFS 展开来源」，信 `pId` 会断链成孤儿；② 同一请求存在**间歇性 `400 无效的请求！`抖动**，须做 ≥3 次指数退避重试后才能把持续 400 判定为真权限边界。
3. **数据权限结论（关键）**：普通域账号的通讯录可见范围由**服务端按数据权限裁剪**——实测普通账号可见集仅「信通公司 + 项目厂商」子树共 21 个单位（深至班组 5 级），公司根下其余全司单位根本不返回，7 个越界枝一律 400。即：**全司四级组织树在普通账号权限下拿不到，属数据授权边界而非技术绕过问题**。
4. **对决定的影响**：当前落地采用 **「信通门户自动同步 + 其他单位手动维护/静态导入共存」** 策略——已实现 [`deploy/platform/app/portal_org_sync.py`](../../deploy/platform/app/portal_org_sync.py)、`/ops` 后台「同步门户组织架构」「手动维护组织/成员」入口及 [`tools/sync_portal_org.py`](../../tools/sync_portal_org.py)，按上述 BFS 父节点锚定与 400 指数退避重试逻辑只读拉取信通分公司组织树与基础人员（默认过滤项目厂商、零敏感列 `extendInfo`），按 ID 幂等写入 `isc_bizorgs`/`isc_users` 绝不覆盖手动维护或 `tools/import_org_roster.py` 导入的其他单位数据；待未来获批全司只读授权账号或 HR 权威导出表时可无缝扩至全司。
5. **如实声明**：本附注为一次性人工实测结论；未留存任何个人敏感数据，会话 Cookie 用后即弃、页内暂存已清理；文中出现的少量组织节点 ID 仅为结构说明，不进入平台数据。

## 附注增补（2026-12-03）：正式路线 A 拍板收敛为重庆官方 `ISC_SSO OAuth2.0`（`DSH_ISC_MODE=oauth2`）

2026-12-03 获取国网重庆《ISC_SSO OAuth2 认证集成指导》并与 ISC 运维确认：**新应用正规单点接入须向 ISC 申请应用 `CLIENT_ID`（`isc_application.CLIENT_ID`）并登记回调 `redirect_uri`，走 OAuth2 授权回跳流程**。据此对路线 A 做源头正规化改造（`cas_direct` 仍保留作为获批 `CLIENT_ID` 前的临时过渡，`cas_sso` 退为 CAS 3.0 兼容模式）：

1. **严格对齐官方协议细节**（[`deploy/hub/isc_auth.py`](../../deploy/hub/isc_auth.py) `IscAuthenticator` + [`deploy/hub/templates/oauth_fragment_callback.html`](../../deploy/hub/templates/oauth_fragment_callback.html)）：
   - 发起授权 `/isc_sso/oauth2.0/authorize`：**固定 `response_type=token`**（`DSH_ISC_OAUTH_RESPONSE_TYPE=token`）、传干净 URL-safe 随机 `state`（无 base64 `=` 填充）、关闭 PKCE、不发多余 `scope`；
   - 回调 `/hub/oauth_callback` 同时承接 **3 种实网形态**：① 简化模式隐式 `#access_token=...&state=...`（`GET` 渲染 `Cache-Control: no-store` 青衡桥接页读取 `window.location.hash`、清理地址栏历史并经 JupyterHub `_xsrf` 自动 `POST` 回传）；② `?ticket=ST-...&state=...` / `?code=...&state=...` 换票流；③ `?access_token=...&state=...` 直查；显式 `?error=`/`#error=` 渲染 400 错误页防止死循环重定向；
   - 换票 `/isc_sso/oauth2.0/accessToken`：`follow_redirects=False`、`auto` 模式 `POST` 遇 `405` 自动回退 `GET`（可配 `DSH_ISC_OAUTH_TOKEN_METHOD`），`parse_isc_oauth_token_response()` 统一兼容 **302 `Location` `#access_token=...` 片段、200 JSON、200 表单纯文本**三种回包，缺省 `token_type` 补齐 `"bearer"`；
   - 查人 `/isc_sso/oauth2.0/profile?access_token=...`：兼容重庆真机平铺 JSON（含 `iscAdCode`/`iscUserSourceId`/`username`/`iscUserId`/`id`/`name`/`baseOrgId`/`state`/`logintime`）与嵌套 `attributes`，**第一时间走 `scrub_cas_profile()` 剔除任何 `password`/`pwd` 键**，接入 `POST /api/idp/jit_upsert`（`DSH_ISC_JIT_PROVISION=1`）与 Fail-Closed `/api/idp/user_groups/{username}`，并覆写 `get_user_groups()` 修复 `oauthenticator 17.5.0` 开启 `manage_groups=True` 时未配 `auth_state_groups_key` 导致清空 `platform-admin` 角色组的缺陷；
   - 单点注销 `IscLogoutHandler`：在 `default_handle_logout()` 清理会话前提取当前用户 `iscUserId`，同步清理 `dsh-platform-session` 与 OAuth state Cookie，回跳 `{ISC_PUBLIC}/isc_sso/logout?iscUserId=<uid>&redirect_uri=<urlencode(PUBLIC_ORIGIN/hub/login)>`（亦支持通过 `DSH_ISC_OAUTH_LOGOUT_URL` 切换外网 `sgid-sso` `?service=`）。
2. **ISC 侧申请与切换清单**：已同步落入 [`docs/deployment.md`](../deployment.md) 第七节及 [`deploy/.env.example`](../../deploy/.env.example)，并新增只读探测命令 `python tools/isc_probe.py oauth2` 供拿到 `CLIENT_ID` 后现场核验。
3. **如实声明的未验证边界**：本次 OAuth2 正式路线 A 改造已在仓内通过全套协议解析、隐式片段桥接、三种 `accessToken` 回包、真机字段档案脱敏/JIT/准入 403/动态 `iscUserId` 注销单元测试与 `mock-isc` 校验；因正式应用 `CLIENT_ID` 尚待向重庆 ISC 运维申请批复，真实内网端到端 OAuth2 浏览器跳登与注销待批复后现场实机验收。
