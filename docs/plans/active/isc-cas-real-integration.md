# 重庆内网真实 ISC-SSO（CAS 3.0）对接与 JIT 注册工程执行单

- 状态：`active（待进内网核实后决定是否启动开发）`
- 负责人：待进内网承接工程师 / 平台底座团队（按 [微型执行单约定](../README.md) 维护）
- 目标：进入内网完成 4 项现场核实后，依据本单自包含协议情报直接实现重庆真实 `ISC_SSO`（Apereo CAS 3.0）单点登录、档案强制脱敏、JIT 自动注册与组织/准入闭环，最终核销 [README.md](../../../README.md) `U1` 与 [release-acceptance.md](../../reviews/release-acceptance.md) `R01`/`R12`。
- 非目标：不引入任何垂直业务场景逻辑或专属文案；严禁复活 [ADR 0006](../../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) 已退役黑名单（如口令凭据保险箱与业务系统代填）；不再投入已实测否决的「挂靠既有平台反代当宿主」（方案 C）；不以 `mock-isc` 替代真内网验收结论。
- 前置结论：**重庆内网 `http://cas.cq.sgcc.com.cn/isc_sso` 实测为 Apereo CAS 3.0（非仓内现行假定之 OAuth2 变种）**，`p3/serviceValidate` 返回的 `<cas:user>` 为 URL 编码 JSON 用户档案（含 `passWord` 必须第一时间脱敏），且 `service` 白名单为逐条前缀注册制；进内网先核实是否可注册 CAS `service` 白名单，以拍板走 **路线 A（标准 CAS 3.0 单点跳登）** 或过渡期 **路线 B（CAS `fm1` 账号密码表单直连 + RSA 上行加密）**。

---

## 一、背景与现状纠偏

1. **仓内现行实现与真实内网不匹配**：仓内 [isc_auth.py](../../../deploy/hub/isc_auth.py)（`IscAuthenticator`）、[jupyterhub_config.py](../../../deploy/hub/jupyterhub_config.py)（L88–L124）及联调容器 [mock-isc/app.py](../../../deploy/mock-isc/app.py) 当前均按通用手册假设实现 **OAuth2 变种三步**（`/isc_sso/oauth2.0/authorize` → `accessToken` → `profile`）。但 2026-11-24 重庆内网实测确认，真实 `cas.cq.sgcc.com.cn/isc_sso` 部署为 **Apereo CAS 3.0**（开放 `/isc_sso/login`、`/isc_sso/p3/serviceValidate`、`/isc_sso/serviceValidate`、`/isc_sso/logout`、账号密码 `fm1` 表单直投流及 `/isc_sso/v1/tickets` CAS REST），直接切现有 OAuth2 配置进内网无法登录。
2. **可复用的既有底座能力**（改造时直接复用，不另起炉灶）：
   - **名录与四级组织落表**：[foundation.py](../../../deploy/platform/app/foundation.py) 中的 `IscSyncStore`（`isc_users`、`isc_bizorgs`、`isc_user_orgs`）、`directory_snapshot()` 与 [main.py](../../../deploy/platform/app/main.py) 的 `seen_users` 表；
   - **组织同步落点**：[foundation_http.py](../../../deploy/platform/app/foundation_http.py) 与 [isc_soap.py](../../../deploy/platform/app/isc_soap.py) 已支持 WSDL SOAP 1.1（`POST /api/idp/isc/soap`）及 JSON 批量导入（`POST /api/idp/sync`）；
   - **双层准入与熔断拦截**：`PlatformAccessStore`（`scoped` 组织子树 `org_ids` + 特批个人白名单 `usernames` / `all` 全员；`platform-admin` 保底放行）、`UserStatusStore`（`platform_disabled_users`）及 `/api/idp/user_groups/{username}` Fail-Closed 校验，确保未获准入账号在 Hub 与 Platform 双层返回 `403` 且零容器唤醒；
   - **多标签与跨账号保护**：[isc_auth.py](../../../deploy/hub/isc_auth.py) 既有的 `_normalize_next_url_for_user()`、换号仅清 `dsh-platform-session`（严禁误删进行中 `dsh-platform-oauth`）及 `403` 中文受限页渲染均应延续至新 CAS 认证器。

---

## 二、内网实测 ISC-SSO 真实协议情报（进内网即查即用）

> 以下端点、加密参数、返回结构与风控行为均于 2026-11-24 在重庆电力内网真实调用验证，脱离原始资料包即可据此直接编写探针与生产代码。

### 2.1 核心地址、网络边界与白名单机制

- **核心端点**：统一认证中心 `http://cas.cq.sgcc.com.cn/isc_sso`；内网门户 `http://portalnew.cq.sgcc.com.cn`（带门户 `JSESSIONID` 调 `GET /up/apps/rest/commonApp/listAllByCategory?pageNo=1&pageSize=500&category=appCenter&isUserHave=true` 可读取应用中心 28 条磁贴原样入口 URL）。
- **CAS `service` 白名单机制（粒度实测结论）**：服务端实行**逐条前缀/正则注册制，非通配域、非网段放行**。已注册条目的子路径全部放行（实测已注册的 `tbbb.../report_main` 下任意子路径均可出票）；凡未注册域名、同注册域的虚构子域、同网段其他 IP、`localhost` 或外域，在出票与 `serviceValidate` 阶段一律返回 **HTTP 500「未认证授权的服务」**。
- **已实测 6 个模式 1（DIRECT-OK，服务端 CAS 校验回调型）系统样例**（可作标准接入参照，或作路线 B 中 `DSH_ISC_VERIFY_SERVICE` 备选）：

| 系统名称 | 已验证白名单 `service` / 回调入口 | 实测现象 |
| --- | --- | --- |
| 填报式报表 | `http://tbbb.cq.sgcc.com.cn:80/report_main` | 冷访问 `302` → `isc_sso/login?service=`；前缀子路径放行 |
| 我的工单 | `http://gdzx.cq.sgcc.com.cn/up/order-center/myOrder/index.jsp` | 同上，回调即收业务 `SESSION`/`JSESSIONID` |
| 数字化能力开放平台 | `http://open.cq.sgcc.com.cn/cloud_platform_operation/...` | 回调收 `SESSION` + `userTokenCookie` |
| 业务授权 | `http://isc.cq.sgcc.com.cn/isc_mp_auth/isc_flow_auth/jsp/flowOrderSet.jsp` | 模式 1 服务端校验直达 |
| 智能一体化调度运行支撑平台 | `http://i6000v2.cq.sgcc.com.cn/i6000-portal/` | 模式 1 服务端校验直达 |
| 流程平台 2.0（lcpt） | `http://25.64.122.24/flow-orange-web/index` | 门户入口 `/lcpt-web-api/index` 冷访问 `302` 到此 `service` |

  > 补充：人工智能平台（llm，SPA 跳转型）有效 `service` 为 `http://25.64.72.153:19000/pi6000-ua-web/api/daptValidate?target=http://25.64.72.153:19000`；集团联邦系统（xcoa/aioa 等走 `/isc_sso/federation?sso=http://iscsso.sgcc.com.cn/isc_sso`）属 `FED-STOP` 强认证链路，不适用且禁止试密；门户内置模块（通讯录/待办/公告 `/up/apps/...`）依赖门户 `JSESSIONID`。
- **方案 C（挂靠既有平台反代/借壳当宿主）已实测否决，严禁再投入**：2026-11-24 使用 `<SYS_ADMIN账号>` 实测人工智能平台与 lcpt 确认——`portalConfig/V1/*` 仅为宣传外链装修不透传身份、`app/v1` 应用注册接口对 `<SYS_ADMIN账号>` 仍 `403`、目标网关路由写死不支持任意反代挂载，且 CAS 白名单逐条前缀校验无法把 ST 送到本平台域名。

### 2.2 标准 CAS 3.0 三步协议（路线 A 依据）

1. **发起登录**：未登录请求 `302` 跳转 `GET http://cas.cq.sgcc.com.cn/isc_sso/login?service=<urlencode(callback_url)>`（如 `<DSH_PUBLIC_ORIGIN>/hub/cas_callback`）。用户在 CAS 认证通过后，浏览器种下 `TGC` Cookie（JWT 形态 TGT，**`domain=cas.cq.sgcc.com.cn`、`path=/isc_sso`**；复用跨系统会话时必须完整保留 `domain`/`path`）。
2. **回调收票**：CAS `302` 回调 `<callback_url>?ticket=ST-...`（`ST` 一次性有效，消费或超时即作废）。
3. **服务端验票**：Hub 后端直连 `GET http://cas.cq.sgcc.com.cn/isc_sso/p3/serviceValidate?ticket=<ST>&service=<与步骤1逐字符完全一致的callback_url>&format=XML`（`/isc_sso/serviceValidate` 同样开放）。
   - 成功 XML：`<cas:serviceResponse><cas:authenticationSuccess><cas:user>...</cas:user></cas:authenticationSuccess></cas:serviceResponse>`；
   - 失败 XML：`<cas:authenticationFailure code="...">原因</cas:authenticationFailure>`。
4. **`<cas:user>` 档案结构与强制脱敏铁律**：
   - 实测 `<cas:user>` **不是裸域账号，而是 URL 编码（`urllib.parse.unquote`）的 JSON 对象**。
   - 已知实测字段：`iscAdCode`（域账号，映射为平台 `username`；兜底 `iscUserSourceId`）、`name`（中文姓名）、`iscUserId`（ISC 主键）、`baseOrgId`（基准组织 ID）、`provinceId`（重庆 `500000`）、`logintime`、`ip`，以及**受保护敏感字段 `passWord`**（口令摘要）。
   - **【强制脱敏铁律】**：XML 提取并解码 JSON 后，**必须在同一解析函数内第一时间剔除所有键名含 `password` 或 `pwd`（不区分大小写）的字段**，严禁写入 `auth_state`、透传给平台接口、落库 `isc_users.raw` 或打印进任何日志与异常信息：

```python
m = re.search(r"<cas:user>\s*([^<]+?)\s*</cas:user>", xml_body)
raw = urllib.parse.unquote(m.group(1))
prof = json.loads(raw)  # 若非 JSON 降级为 {"iscAdCode": raw}
clean_prof = {k: v for k, v in prof.items() if "password" not in k.lower() and "pwd" not in k.lower()}
username = str(clean_prof.get("iscAdCode") or clean_prof.get("iscUserSourceId") or "").strip()
```

5. **单点登出**：Hub 登出重定向至 `GET http://cas.cq.sgcc.com.cn/isc_sso/logout?service=<urlencode(DSH_PUBLIC_ORIGIN/hub/login)>`（进内网 T1 实测确认 `service` 与 `redirect_uri` 哪个参数执行回跳）。

### 2.3 无白名单纯 API 验密通道（路线 B 依据，仅过渡用）

#### A. 实测通道：CAS `fm1` 账号密码表单直连 + `aostaritEncrypt` 上行加密（纯标准库，生产采用）

> **2026-12-02 真机实测订正（推翻早期 OAuth2 手册情报）**：真实 `cas.cq.sgcc.com.cn/isc_sso` 登录页是**标准 Apereo CAS 3.0 `fm1` 单表单直投**，**没有** `preLoginValidate/check`、`preLogin/check` 两步 JSON 预检（早期"五步流"系按 OAuth2 通用手册误判，已废弃清零）。登录页内联 `var options = { encryptKey:"<modulusHex>#010001", smPass:false, isIE8:true };`，口令按 `isIE8` 走 **Dave-Shapiro RSA 分支**上行，账号 `username` 明文 URL 编码。

- **上行加密规范（前端 `aostaritEncrypt.string.encrypt(value, force)`）**：
  - `smPass=false`（实测本 ISC）→ **只有 `password` 字段以 `force=true` 强制加密**；`username` 保持 `encodeURIComponent(user)` 明文。
  - `isIE8=true`（实测本 ISC）→ **RSA 分支**（[`rsa_isc.py`](../../../deploy/hub/rsa_isc.py)，与生产 `RsaUtils.js` 逐字节对拍通过）：`password = RsaUtils.encryptedString( md5(pwd)_hex + Random8 + pwd )`；`encryptKey` 以 `#` 切分，前段为 modulus、后段为 exponent（缺省 `010001`）。
  - `isIE8=false`（回退）→ 国密 SM2 分支 `encrypt_isc_field`。国密与 Random8 常数保留供回退与离线自测：
    - `sm3(b"abc") == "66c7f0f462eeedd9d1f2d46bdc10e4e24167c4875cf2f7a2297da02b8f4ba8e0"`；`sm3(b"abcd"*16) == "debe9ff92275b8a138604889c18e5a4d6fdb70e5387e5765293dcba39c0c5732"`；**尾填充必为 `0x80` 绝非 `0x81`**。
    - SM2 `sm2p256v1`/`C1C3C2`/ASN.1 DER 小写 hex；`encrypt_field(v,pub)=SM2_DER_HEX(SM3(v).lower()+Random8+v)`；Random8 字符集 `ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678`（48 字符去易混），`os.urandom` 取 8 位。
  - **防重放三元组**：`requestTime = str(int(time.time()*1000))`、`nonce = uuid4().hex`（32 小写 hex）、**`sign = SM3(requestTime + "," + nonce)` 小写 hex**。
  - **请求头与解码**：`POST /isc_sso/login` 带同域 `Origin` 与 `Referer`；响应处理 `Content-Encoding: gzip` 并按 `utf-8 → gb18030` 降级解码。
- **3 步闭环报文**（每次登录新建独立内存 `CookieJar`，验票完成即销毁，不落盘 `TGC`）：

| 步骤 | 请求 | 关键载荷与提取逻辑 |
| --- | --- | --- |
| 1 | `GET /isc_sso/login?service=<urlencode(verify_service)>` | 正则提取 `name="appId" value`、`name="execution" value`（默认 `e1s1`）、`name="captchaPattern" value`、`id="apAuthMode" value`（默认 `ACCOUNT_PASSWORD`）与内联 `options` 的 `encryptKey:"([0-9a-f]{120,600}(?:#[0-9a-f]{2,16})?)"`/`smPass`/`isIE8`；若 HTML 含 `id="picture_code"` 或非零 `id="captcha_popup"` **立即中止禁重试** |
| 2 | `POST <步骤1带service的login URL>`（`application/x-www-form-urlencoded`，禁自动跟随 302） | 表单：`appId`、`authMode`、`username=<encodeURIComponent(user)>`（仅 `smPass` 真时加密）、`password=<aostaritEncrypt(pwd, force=true)>`（实测 RSA：`md5(pwd)+Random8+pwd` 走 `RsaUtils`）、`captchaPattern`、`execution`、`_eventId=submit`、`messageCode=""`、`requestTime`、`nonce`、`sign`。成功 = `HTTP 302` 且 `Location` 含 `ticket=ST-...`；非 302 即扫风控码/验证码后中止零重试 |
| 3 | `GET /isc_sso/p3/serviceValidate?ticket=<ST>&service=<verify_service>&format=XML` | 用步骤 2 的 `ST` 与同一 `verify_service` 换 `<cas:user>` 并**立即脱敏**；平台 `username` 主键 = 档案 `iscAdCode`（兜底 `iscUserSourceId`）；**注意 `iscAdCode` 可能不等于登录输入账号** |

- **风控拦截码强制停手表（零重试红线）**：

| 返回码 / 现象 | 含义 | 强制动作 |
| --- | --- | --- |
| `L-100514` | 触发短信二次认证（SMS MFA） | **立即中止**并原样提示，禁止重试 |
| `L-100515` / `L-100516` | 实名状态拦截 / 要求绑定手机号 | **立即中止**并提示人工在门户处理，禁止重试 |
| `L-100517` | 登录 IP 不在单位允许网段 | **立即中止**并提示，禁止重试 |
| HTML 含 `id="picture_code"` / `captcha_popup` 或步骤 2 非 `302` | 人机验证码 / 口令错误 / 账号锁定 | **立即中止**并提示，连续重试有锁号风险 |

#### B. 备选通道：CAS REST `/isc_sso/v1/tickets`（仅探针/调试，不推荐生产）

1. `POST http://cas.cq.sgcc.com.cn/isc_sso/v1/tickets`（表单 `username=<明文>&password=<明文>`）→ `201 Created` + `Location: .../v1/tickets/TGT-...`；
2. `POST /isc_sso/v1/tickets/<TGT>`（表单 `service=<已注册白名单URL>`）→ `200`，响应正文为 `ST-...`；
3. 调 `p3/serviceValidate` 拿脱敏 `<cas:user>`。
- **生产不推荐原因**：实测该通道**仅收 HTTP 明文口令表单**（RSA/SM2 密文被拒报 `400 凭证有误`）**且明文过网**，绕过前端上行加密与风控预检；仅可用于进内网 T1 快速探针或应急排查，生产过渡期若走路线 B 必须使用上节 CAS `fm1` 表单直连（RSA 上行加密）流。

### 2.4 附带实测情报（供 `03-llm-gateway` 未来切内网模型池参考）

- 重庆内网人工智能平台开放了 **OpenAI 兼容推理入口**：`POST http://25.64.72.153:19000/lmp-cloud-ias-server/api/llm/chat/completions/V2`，入参为标准 `{model, messages, max_tokens, temperature}`，**明文 JSON 传输、不走该平台 SM2/SM4 业务加密**。
- 鉴权支持 `Authorization: <应用密钥>` 请求头或 `?accesscode=<应用密钥>` 查询参数（平台会话 Cookie `gw-ct` 不可用作密钥，会返 `401`）；模型清单实测 172 个，但应用密钥管理接口（`application/V1`）对 `<SYS_ADMIN账号>` 返回 `403`，后续对接 `03-llm-gateway` 时须向专职「应用管理」角色申请应用密钥并填入 `LLM_UPSTREAM_BASE_URL` / `LLM_UPSTREAM_API_KEY`。

---

## 三、进内网第一步：现场拍板与探针检查清单（开发前必须先确认）

进入内网后、写任何业务代码前，先按以下 4 问执行只读探针并形成书面拍板（凭据一律只经环境变量传入，严禁写入命令行参数或落盘文件）：

- **Q1｜CAS `service` 白名单可行性（决定路线 A 还是路线 B）**
  - **探针动作**：测试拟部署的正式回调地址是否已被白名单前缀覆盖，并同步核实 `/isc_sso/logout` 回跳参数：
    ```bash
    curl -sS -o /dev/null -w "HTTP %{http_code}\n" \
      "http://cas.cq.sgcc.com.cn/isc_sso/login?service=http%3A%2F%2F<正式域名或IP>%2Fhub%2Fcas_callback"
    ```
    返回 `200`（登录页）= 已在白名单前缀内；返回 `500`（未认证授权的服务）= 需向 ISC 运维申请注册。
  - **拍板出口**：可直接入白名单 → 仅实施 **路线 A（`cas_sso`）**；白名单审批周期长需先上线试运行 → 双模落地，先用 **路线 B（`cas_direct`）** 过渡，批复后改 `.env` 零代码切路线 A。
- **Q2｜实跑一次脱敏验票，补齐 `<cas:user>` 完整字段名全集**
  - **探针动作**：用测试账号通过已注册 `service`（如 `http://tbbb.cq.sgcc.com.cn:80/report_main`）跑一次 `p3/serviceValidate?format=XML`，在内存中**先过滤掉所有含 `password`/`pwd` 的键再打印键名集合与脱敏样例**。
  - **拍板出口**：核清是否返回工号（如 `employNo`）、部门名/组织编码、手机号、邮箱、岗位/职务等扩展键，锁定 JIT 落库 `isc_users` 字段映射（保证 `/api/whoami` 账户卡与 `/api/idp/directory` 不缺字段）。
- **Q3｜组织树与人员全量名录的权威来源**
  - **核查动作**：`<cas:user>` 仅携带单节点 `baseOrgId`，无法凭空拼出 `/ops` 所需的四级组织树。依次确认：① ISC 运维能否开通向本平台 `POST /api/idp/isc/soap` 的定时/增量 SOAP 推送；② 能否从 HR/ISC 导出标准四级组织与人员表，经 `POST /api/idp/sync` 批量导入；③ 门户内置通讯录（`/up/apps/...`）是否提供可授权的只读同步接口。
  - **拍板出口**：三选一锁定 T7 实现方式，确保 `/api/idp/directory` 四级路径与多公司边界完整。
  - **2026-12-02 实测收敛**：① SOAP 推送不通（见 T1 留痕）；③ 门户通讯录已完成逆向并复现接口（见 [ADR 0007](../../adr/0007-isc-cas-real-integration.md) 附注增补：普通账号服务端按数据权限裁剪、只见本单位子树，全司树拿不到），故 **T7 锁定 ② HR/ISC 标准四级表静态导入**；③ 仅留作未来获批全量只读授权账号后的自动同步候选。
- **Q4｜首次 ISC 登录 JIT 自动注册后的默认准入策略与 `baseOrgId` 衔接**
  - **核查动作**：核实 `<cas:user>.baseOrgId` 与 Q3 组织树 `BIZORG_ID`（或 `BASE_ORG_CODE`）的主键对应关系；明确新用户首次通过 ISC 认证且 `isc_users` 无记录时的放行策略：
    - **推荐（`scoped` 最小暴露）**：先 JIT 落入 `isc_users` + `seen_users`，再走既有 `PlatformAccessStore.check_access()`——若 `baseOrgId` 命中已勾选 `org_ids` 子树则放行，未命中则返回双层 `403` 零唤醒，管理员可在 `/ops` 成员列表中直接看见该账号并一键加白/授权；
    - **试点放开（`all`）**：设置 `DSH_DEFAULT_ACCESS_MODE=all`，凡通过真 ISC 认证且未被 `/ops` 停用的员工直接放行。
  - **拍板出口**：确定上线初始 `DSH_DEFAULT_ACCESS_MODE`、真实单位 `DSH_DEFAULT_ACCESS_ORGS`（替换联调占位 `o1`/`waibuce`）与首批 `DSH_PLATFORM_ADMINS`。

---

## 四、双模技术方案架构与 `.env` 切换契约

### 4.1 路线 A vs 路线 B 架构对比

| 维度 | 路线 A：`cas_sso`（标准 CAS 3.0·推荐终态） | 路线 B：`cas_direct`（CAS 表单直连 + RSA 上行·仅过渡） |
| --- | --- | --- |
| CAS 白名单要求 | **必须**注册 `<DSH_PUBLIC_ORIGIN>/hub/cas_callback` | 无需注册本域名，复用任一已注册 `DSH_ISC_VERIFY_SERVICE` |
| 浏览器体验 | 标准 302 单点跳转；内网门户已登录则无感免密 | 在 Hub 登录页输入 ISC 域账号与密码，无跨站免密 |
| 口令安全面 | **平台后端零接触口令**，网安合规最优 | 后端内存瞬时代理 SM2 加密提交，须立 ADR 约束红线 |
| 验证码/MFA 兼容 | 原生由 CAS 网页自行承接，100% 兼容 | 触发 `L-100514`..`L-100517` 或 `picture_code` 必须报错停手 |
| 切换成本 | 终态无需再切 | 白名单批复后仅改 `.env` 两个变量即无痛切至路线 A |

### 4.2 统一认证与 JIT 准入闭环契约

```text
路线 A (/hub/cas_callback?ticket=ST) ─┐
                                      ├─▶ p3/serviceValidate ─▶ scrub_cas_profile(去 passWord/pwd)
路线 B (Hub 表单 → RSA 口令加密 fm1 直投出 ST) ─┘            │
                                                    ▼ (DSH_ISC_JIT_PROVISION=1)
                                          POST /api/idp/jit_upsert (服务令牌)
                                                    │ 幂等写 isc_users(update_date="") + seen_users
                                                    ▼
                                          GET /api/idp/user_groups/{username} (Fail-Closed)
                                            ├─ enabled=false 或 platform_allowed=false ─▶ 403 中文受限页（零容器唤醒）
                                            └─ 通过 ─▶ 清旧 dsh-platform-session + 建 Hub 会话 + 审计 login
```

- **JIT 落库防冲刷规则（关键避坑）**：[foundation.py](../../../deploy/platform/app/foundation.py) 的 `IscSyncStore._stale()` 以 `update_date` 比较新旧。`POST /api/idp/jit_upsert` 新建 `isc_users` 行时**必须将 `update_date` 置为空串 `""`**（确保后续权威 SOAP/JSON `syncUser` 携带真实时间戳时永远覆盖成功）；若库中已存在该 `login_name` 记录，则**只补空缺基础字段（`real_name`、`base_org_id`）并更新 `seen_users`**，严禁覆写已同步的岗位、工号、手机号与兼职多组织 `isc_user_orgs`。

### 4.3 `.env` 切换契约（保持 `DSH_IDP=isc`，避免破坏平台既有逻辑）

仓内 [main.py](../../../deploy/platform/app/main.py)、[identity.py](../../../deploy/platform/app/identity.py)、[foundation_http.py](../../../deploy/platform/app/foundation_http.py) 与 [foundation.py](../../../deploy/platform/app/foundation.py) 多处以 `DSH_IDP == "isc"` 判定启用 ISC 模式。因此**保持 `DSH_IDP=isc` 不变**，通过 `DSH_ISC_MODE` 细分协议，并在 [04-core/compose.yml](../../../deploy/stacks/04-core/compose.yml) 中透传给 `hub` 与 `platform`：

```dotenv
# 统一身份开关（保持 isc 不变，兼容 platform 侧全部名录/准入/健康探针判断）
DSH_IDP=isc
# 认证协议模式：cas_sso（标准 CAS 3.0，生产首选）| cas_direct（CAS 表单直连 + RSA 上行·过渡）
DSH_ISC_MODE=cas_sso
# CAS 服务根地址（不含 /isc_sso 后缀；后端直连与浏览器跳转地址一致时 PUBLIC 可留空）
DSH_ISC_BASE=http://cas.cq.sgcc.com.cn
DSH_ISC_PUBLIC_BASE=http://cas.cq.sgcc.com.cn
# 仅 cas_direct 模式必填：用于后端出票+p3/serviceValidate 的已注册白名单 service
# DSH_ISC_VERIFY_SERVICE=http://portalnew.cq.sgcc.com.cn/up/pweb/desktop/index
# 首次 ISC 验票通过自动 JIT 写入 isc_users + seen_users（1=开启，0=关闭）
DSH_ISC_JIT_PROVISION=1
# 首批管理员域账号与真实组织准入默认值（上线前替换联调 o1/waibuce）
DSH_PLATFORM_ADMINS=<首批管理员ISC域账号>
DSH_DEFAULT_ACCESS_MODE=scoped
DSH_DEFAULT_ACCESS_ORGS=<真实单位BIZORG_ID>
```

> 遵循工程铁律「源头直改禁补丁」：进内网确认全网无 OAuth2 通道后，应在 `docs/adr/0007-...` 中明确退役仓内既有 `/isc_sso/oauth2.0/*` 假定实现，避免长期维护双轨死代码。

### 4.4 仓内受影响文件清单

- **认证与配置**：[deploy/hub/isc_auth.py](../../../deploy/hub/isc_auth.py)（新增 `IscCasAuthenticator` / `CasLoginHandler` / `CasCallbackHandler`、公共脱敏与 JIT 调用函数，条件新增 `IscCasDirectAuthenticator`）、`deploy/hub/isc_cas.py`（CAS 3.0 协议与路线 B 表单直连核心）、`deploy/hub/rsa_isc.py`（路线 B 口令上行 `RsaUtils` Dave-Shapiro RSA 纯标准库等价）、`deploy/hub/sm_crypto.py`（防重放 SM3 与 `isIE8=false` 国密 SM2 回退）、[deploy/hub/jupyterhub_config.py](../../../deploy/hub/jupyterhub_config.py)（按 `DSH_ISC_MODE` 路由与登出配置）、[deploy/stacks/04-core/compose.yml](../../../deploy/stacks/04-core/compose.yml)、[deploy/.env.example](../../../deploy/.env.example)。
- **平台 JIT 与探活**：[deploy/platform/app/foundation.py](../../../deploy/platform/app/foundation.py)（`IscSyncStore.upsert_jit_user()` 及新增 `isc_jit_upsert` 审计动作）、[deploy/platform/app/foundation_http.py](../../../deploy/platform/app/foundation_http.py)（新增受 `DSH_PLATFORM_API_TOKEN` 保护的 `POST /api/idp/jit_upsert`，联动写入 `isc_users` + `seen_users`）、[deploy/platform/app/main.py](../../../deploy/platform/app/main.py)（校准 `isc` 健康探针请求 `/isc_sso/login`，防根路径 `404`/`403` 误报红灯）。
- **联调仿真与测试**：[deploy/mock-isc/app.py](../../../deploy/mock-isc/app.py)（升级为高保真 CAS 3.0 模拟器）、[tests/unit/test_isc_auth_multitab.py](../../../tests/unit/test_isc_auth_multitab.py) 及新增 `tests/unit/test_isc_cas_auth.py`。
- **唯一事实文档**：新增 `docs/adr/0007-isc-cas-real-integration.md`，同步更新 [docs/specs/platform.md](../../specs/platform.md)、[docs/deployment.md](../../deployment.md)、[README.md](../../../README.md) 与 [docs/reviews/release-acceptance.md](../../reviews/release-acceptance.md)。

### 4.5 架构与网安底线（启用路线 B 时强制生效）

若因白名单审批延迟而启用路线 B（`cas_direct`），必须同步在 `docs/adr/0007-...` 中立约并接受代码审查：
1. **内存瞬时验密、零落盘**：密码仅存于单次请求局部变量，严禁写入数据库、`auth_state`、Cookie、磁盘文件，验票完成即丢弃 `TGC`；
2. **全链路日志零泄露**：异常堆栈、HTTP 调试日志与审计 `detail`（沿用 `_DENY` + `scrub_secrets`）严禁出现口令、SM2 密文、原始未脱敏 XML 或 `TGC`；
3. **风控零重试与防锁号**：命中 `L-100514`..`L-100517`、`id="picture_code"` 或非 `302` 响应立即中止，叠加单账号/IP 短窗限流；
4. **传输保护与边界隔离**：对外入口建议经内网网关启用 HTTPS；本通道仅用于平台自身登录代理，绝不复活口令凭据保险箱或代填任意第三方业务系统。

---

## 五、开发 TODO 任务拆解（稳定 ID `T1`–`T10`，永不重排）

| ID | 任务 | 状态 | 负责模块 / 交付物 |
| --- | --- | --- | --- |
| T1 | **进内网信息探针**：验证 CAS `service` 白名单可行性；脱敏实跑 `p3/serviceValidate` 补齐 `<cas:user>` 全字段字典；确认 SOAP/通讯录/静态导入组织来源；核实 `/isc_sso/logout` 回跳参数与探活 URL | DONE（内网实测留痕：组织名录改门户静态导入，SOAP 推送不通） | 内网只读探针记录（严禁含真实口令/未脱敏 XML） |
| T2 | **拍板落档**：锁定路线 A/B/双模、JIT 默认准入策略与组织同步源；定版 ADR 并更新行为规格主页 | DONE（[ADR 0007](../../adr/0007-isc-cas-real-integration.md) 已定版 Accepted，[platform.md](../../specs/platform.md) 已同步） | [0007-isc-cas-real-integration.md](../../adr/0007-isc-cas-real-integration.md)、[docs/specs/platform.md](../../specs/platform.md) |
| T3 | **平台侧 JIT 自动注册接口**：新增受 `DSH_PLATFORM_API_TOKEN` 保护的 `POST /api/idp/jit_upsert`，幂等写入 `isc_users`（新行 `update_date=""` 不堵后续同步、已有行不冲刷丰富字段）+ `seen_users`，强制剥离 `password`/`pwd` 键并写审计 | DONE（待内网联调） | [foundation.py](../../../deploy/platform/app/foundation.py)、[foundation_http.py](../../../deploy/platform/app/foundation_http.py)、[main.py](../../../deploy/platform/app/main.py) |
| T4 | **Hub 侧 `IscCasAuthenticator`（路线 A）**：实现 `/isc_sso/login` 跳转、`/hub/cas_callback` 回调、`p3/serviceValidate` XML+URL 解码 JSON 验票、强制脱敏、调 JIT + `/api/idp/user_groups` 双层准入、`/isc_sso/logout` 登出、多标签防串号与换号清 Cookie | DONE（待内网联调） | [isc_cas.py](../../../deploy/hub/isc_cas.py)、[isc_auth.py](../../../deploy/hub/isc_auth.py)、[jupyterhub_config.py](../../../deploy/hub/jupyterhub_config.py)、[04-core/compose.yml](../../../deploy/stacks/04-core/compose.yml) |
| T5 | **【条件任务·仅无白名单走路线 B】`cas_direct` 直连登录**：实现纯标准库 CAS 3.0 `fm1` 账号密码表单直连（口令按前端 `aostaritEncrypt` 走 RSA 上行、防重放 SM3 三元组、`isIE8=false` 回退 SM2），`L-1005xx`/验证码透传即停、零口令落盘、日志脱敏与限流 | DONE（生产落地，内网 RSA 通道已实测取票） | [rsa_isc.py](../../../deploy/hub/rsa_isc.py)、[sm_crypto.py](../../../deploy/hub/sm_crypto.py)、[isc_cas.py](../../../deploy/hub/isc_cas.py)、[isc_auth.py](../../../deploy/hub/isc_auth.py)、[cas_login.html](../../../deploy/hub/templates/cas_login.html) |
| T6 | **`mock-isc` 协议保真升级**：补齐 CAS 3.0 `/isc_sso/login`、`/isc_sso/p3/serviceValidate`（返回同构 URL 编码 JSON `<cas:user>` 含待脱敏测试 `passWord`）、未注册 `service` 返 500 模拟及可选 `/isc_sso/v1/tickets` | DONE | [deploy/mock-isc/app.py](../../../deploy/mock-isc/app.py) |
| T7 | **组织树与名录补齐落地**：当前落地「信通分公司门户通讯录一键同步（`/ops` + `tools/sync_portal_org.py`，严格锚定 BFS 父节点与 400 重试、默认过滤项目厂商、零 `extendInfo` 敏感列）+ 非信通单位 `/ops` 手动维护 / `tools/import_org_roster.py` 静态导入共存」 | DONE（待内网联调灌数） | [portal_org_sync.py](../../../deploy/platform/app/portal_org_sync.py)、[sync_portal_org.py](../../../tools/sync_portal_org.py)、[import_org_roster.py](../../../tools/import_org_roster.py)、[users.js](../../../deploy/platform/app/ops_ui/panels/users.js) |
| T8 | **单元测试与安全红线回归**：覆盖 `p3/serviceValidate` 解析、`passWord` 必脱敏、未注册 500 报错、未获准入双层 403 零唤醒、JIT 幂等不覆写；若做 T5 覆盖 SM3 `0x80` 向量、SM2 加解密自测与 `L-1005xx` 即停 | DONE | [test_isc_auth_multitab.py](../../../tests/unit/test_isc_auth_multitab.py)、[test_isc_cas_auth.py](../../../tests/unit/test_isc_cas_auth.py) |
| T9 | **内网真机端到端验收**：对照 [release-acceptance.md](../../reviews/release-acceptance.md) `R01`/`R12` 完成真 ISC 实机登录、退出、准入 403 零唤醒、换号、多标签留痕，并核销 [README.md](../../../README.md) `U1` | TODO | [release-acceptance.md](../../reviews/release-acceptance.md)、[README.md](../../../README.md) |
| T10 | **收尾归档**：更新割接部署手册与 `.env.example`，跑通 `python tools/verify.py fast --strict` 全绿，将本单归档至 `docs/plans/archive/<YYYY-MM-DD>-isc-cas-real-integration.md` | TODO | [docs/deployment.md](../../deployment.md)、[deploy/.env.example](../../../deploy/.env.example)、`docs/plans/archive/` |

---

## 六、局部决策日志 & Done Criteria

### 局部决策日志

- `2026-11-24`：确认重庆内网 `cas.cq.sgcc.com.cn/isc_sso` 实为 Apereo CAS 3.0，且白名单为逐条前缀注册制；否决「挂靠 llm/lcpt 等既有平台反代当宿主」（方案 C） — 理由：经 `<SYS_ADMIN账号>` 实测，门户配置仅外链装修、网关路由写死、应用注册 403 且 CAS 白名单拒跨域名回调。
- `2026-12-01`：建立本执行单并约定保持 `DSH_IDP=isc` 不变、通过 `DSH_ISC_MODE` 区分 `cas_sso` / `cas_direct` — 理由：平台侧多处服务探活、名录投影与准入判断直接锚定 `DSH_IDP == "isc"`，细分子模式可将改动面收敛在 Hub 认证层并支持路线 B 向路线 A 零代码切换。
- `2026-12-01`：暂不提前写死代码，待进内网完成 T1 探针并书面落档 T2 后再开工 — 理由：遵循「先对齐、先落档、后编码」工程铁律，避免未核实白名单与 `<cas:user>` 全字段前盲写返工。
- `2026-12-06`：确认 [ADR 0007](../../adr/0007-isc-cas-real-integration.md) 已定版 `Accepted` 且正式门户登录已走查通过，将 `T2` 标为 `DONE`，仅保留真实内网全链路注销/换号/403 与 SOAP 同步验收项 `T9`–`T10`。

### Done Criteria（完成标准）

- [x] T1 四项进内网核实均已有真实输出留痕，T2 决策已落入 [0007-isc-cas-real-integration.md](../../adr/0007-isc-cas-real-integration.md) 与 [docs/specs/platform.md](../../specs/platform.md)
- [ ] `python tools/verify.py fast` 0 FAILED，且 `python tools/repo-check.py --strict` 返回 `0 error(s), 0 warning(s)`（PR 附原始输出）
- [ ] 安全红线全部通过测试验证：`passWord` 100% 脱敏零落盘零日志、未获准入账号双层 `403` 且零容器唤醒、若启用路线 B 则风控码零重试且口令零持久留存
- [ ] 真内网完成 [release-acceptance.md](../../reviews/release-acceptance.md) `R01`/`R12` 实机验收并留痕，[README.md](../../../README.md) `U1` 已按实核销（未接真内网前须如实声明未验证边界）
- [ ] 相关唯一事实文档（[docs/specs/platform.md](../../specs/platform.md)、[docs/deployment.md](../../deployment.md)、[deploy/.env.example](../../../deploy/.env.example)）同步更新完毕，且本计划单已移入 `docs/plans/archive/`
