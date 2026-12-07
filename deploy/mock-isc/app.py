"""模拟 ISC 统一权限平台：按国网手册实现 OAuth2 三步 + SOAP/JSON 同步推送。

只用于开发联调（DSH_IDP=isc 时顶替真 ISC），验证整条链路：
  1. OAuth2 三步：authorize → ticket → accessToken → profile（含手册全部 9 字段）
  2. 同步推送：按手册 WSDL 实体语义（BIZORG_CATLOG 1=单位 / 2=部门、BIZORG_CODE、
     SHORT_NAME、SORT_NO、POSITION_CODE、DUTY、EMPLOY_NO、多组织 BIZORG_ID 0..n）
     推送至 platform /api/idp/sync（并支持管理台一键测试 /api/idp/isc/soap）。
  3. 双公司树：清源供电公司 + 星河供电公司（含同名「办公室」与兼职跨组织人员），
     充分验证多公司隔离与组织层级。
"""

import asyncio
from contextlib import asynccontextmanager
import html
import json
import os
import secrets
import time
import urllib.parse

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

CLIENT_ID = os.environ.get("ISC_MOCK_CLIENT_ID", "dsh-web")
CLIENT_SECRET = os.environ.get("ISC_MOCK_CLIENT_SECRET", "dsh-web-secret")
PLATFORM_URL = os.environ.get(
    "DSH_PLATFORM_INTERNAL_URL", "http://platform:8000"
).rstrip("/")
PLATFORM_TOKEN = os.environ.get("DSH_PLATFORM_API_TOKEN", "")
PROVINCE_ID = os.environ.get("ISC_MOCK_PROVINCE_ID", "500000")

# 按国网 ISC 手册语义建模：
# BIZORG_CATLOG: "1"=单位, "2"=部门; BIZORG_TYPE 为自由文本（如 省公司 / 直属单位 / 部门 / 中心 / 班组）
SEED = {
    "orgs": [
        # --- 顶层：省电力公司（四级组织树：省公司 → 直属单位/市公司 → 10个部门/中心 → 班组）---
        {
            "BIZORG_ID": "o0", "BIZORG_CODE": "SG50", "BIZORG_NAME": "国网重庆市电力公司",
            "SHORT_NAME": "重庆电力", "BIZORG_CATLOG": "1", "BIZORG_TYPE": "省公司",
            "PARENT_BIZORG_ID": "", "SORT_NO": "1", "BASE_ORG_CODE": "BASE-SG50",
            "BIZORG_DESC": "国网重庆市电力公司本部",
        },
        # --- 单位一：信息通信分公司（直属单位，含真实 10 个部门/中心 + 下属班组）---
        {
            "BIZORG_ID": "o1", "BIZORG_CODE": "CQ5001-XT", "BIZORG_NAME": "信息通信分公司",
            "SHORT_NAME": "信通公司", "BIZORG_CATLOG": "1", "BIZORG_TYPE": "直属单位",
            "PARENT_BIZORG_ID": "o0", "SORT_NO": "10", "BASE_ORG_CODE": "BASE-CQ5001-XT",
            "BIZORG_DESC": "国网重庆市电力公司信息通信分公司",
        },
        {
            "BIZORG_ID": "o2", "BIZORG_CODE": "", "BIZORG_NAME": "综合管理部",
            "SHORT_NAME": "综合部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "101", "BASE_ORG_CODE": "BASE-XT-01",
            "BIZORG_DESC": "综合管理、办公室与督查督办牵头部门",
        },
        {
            "BIZORG_ID": "o3", "BIZORG_CODE": "", "BIZORG_NAME": "技术发展部",
            "SHORT_NAME": "技发部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "102", "BASE_ORG_CODE": "BASE-XT-02",
            "BIZORG_DESC": "科技规划、项目储备与信息化发展管理",
        },
        {
            "BIZORG_ID": "o4", "BIZORG_CODE": "", "BIZORG_NAME": "安全监察部",
            "SHORT_NAME": "安监部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "103", "BASE_ORG_CODE": "BASE-XT-03",
            "BIZORG_DESC": "安全生产监督、网络信息安全与应急演练",
        },
        {
            "BIZORG_ID": "o5", "BIZORG_CODE": "", "BIZORG_NAME": "党委党建部",
            "SHORT_NAME": "党建部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "104", "BASE_ORG_CODE": "BASE-XT-04",
            "BIZORG_DESC": "党建引领、组织建设与企业文化宣传",
        },
        {
            "BIZORG_ID": "o6", "BIZORG_CODE": "", "BIZORG_NAME": "财务资产部",
            "SHORT_NAME": "财务部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "105", "BASE_ORG_CODE": "BASE-XT-05",
            "BIZORG_DESC": "全面预算、成本管控与资产管理",
        },
        {
            "BIZORG_ID": "o7", "BIZORG_CODE": "", "BIZORG_NAME": "调控中心",
            "SHORT_NAME": "调控中心", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "业务中心",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "106", "BASE_ORG_CODE": "BASE-XT-06",
            "BIZORG_DESC": "信通调度运行监视与全链路值班保障",
        },
        {
            "BIZORG_ID": "o8", "BIZORG_CODE": "", "BIZORG_NAME": "数字业务服务中心",
            "SHORT_NAME": "数服中心", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "业务中心",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "107", "BASE_ORG_CODE": "BASE-XT-07",
            "BIZORG_DESC": "企业级业务应用运维与数字化服务支撑",
        },
        {
            "BIZORG_ID": "o9", "BIZORG_CODE": "", "BIZORG_NAME": "数字平台架构中心",
            "SHORT_NAME": "平台中心", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "业务中心",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "108", "BASE_ORG_CODE": "BASE-XT-08",
            "BIZORG_DESC": "云平台、AI 算力底座与基础设施架构运维",
        },
        {
            "BIZORG_ID": "o10", "BIZORG_CODE": "", "BIZORG_NAME": "数据资产运营中心",
            "SHORT_NAME": "数据中心", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "业务中心",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "109", "BASE_ORG_CODE": "BASE-XT-09",
            "BIZORG_DESC": "数据中台治理、数据资产运营与智能分析",
        },
        {
            "BIZORG_ID": "o11", "BIZORG_CODE": "", "BIZORG_NAME": "通信建设运维中心",
            "SHORT_NAME": "通信中心", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "业务中心",
            "PARENT_BIZORG_ID": "o1", "SORT_NO": "110", "BASE_ORG_CODE": "BASE-XT-10",
            "BIZORG_DESC": "骨干通信网建设、光缆与机房电源运维",
        },
        # --- 第四级：中心下属班组（验证多级路径分组与班组级灵活接入）---
        {
            "BIZORG_ID": "o12", "BIZORG_CODE": "", "BIZORG_NAME": "信息运维班",
            "SHORT_NAME": "信运班", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "班组",
            "PARENT_BIZORG_ID": "o9", "SORT_NO": "1081", "BASE_ORG_CODE": "BASE-XT-08-1",
            "BIZORG_DESC": "云平台与智能体基础设施运维班组",
        },
        {
            "BIZORG_ID": "o13", "BIZORG_CODE": "", "BIZORG_NAME": "通信运维一班",
            "SHORT_NAME": "通运一班", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "班组",
            "PARENT_BIZORG_ID": "o11", "SORT_NO": "1101", "BASE_ORG_CODE": "BASE-XT-10-1",
            "BIZORG_DESC": "凤凰座机房与骨干传输运维班组",
        },
        # --- 单位二：星河供电公司（验证多公司隔离 + 同名「综合管理部」）---
        {
            "BIZORG_ID": "o20", "BIZORG_CODE": "CQ5002", "BIZORG_NAME": "星河供电公司",
            "SHORT_NAME": "星河公司", "BIZORG_CATLOG": "1", "BIZORG_TYPE": "市公司",
            "PARENT_BIZORG_ID": "o0", "SORT_NO": "20", "BASE_ORG_CODE": "BASE-CQ5002",
            "BIZORG_DESC": "兄弟地市供电公司（用于多单位接入隔离联调）",
        },
        {
            "BIZORG_ID": "o21", "BIZORG_CODE": "", "BIZORG_NAME": "综合管理部",
            "SHORT_NAME": "星河综合部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o20", "SORT_NO": "201", "BASE_ORG_CODE": "BASE-CQ5002-01",
            "BIZORG_DESC": "星河公司综合管理部",
        },
        {
            "BIZORG_ID": "o22", "BIZORG_CODE": "", "BIZORG_NAME": "运行检修部",
            "SHORT_NAME": "运检部", "BIZORG_CATLOG": "2", "BIZORG_TYPE": "职能部门",
            "PARENT_BIZORG_ID": "o20", "SORT_NO": "202", "BASE_ORG_CODE": "BASE-CQ5002-02",
            "BIZORG_DESC": "设备运行与检修管理",
        },
    ],
    "users": [
        {
            # 1. 信息通信分公司主要领导
            "USER_ID": "u-heyingchun", "LOGIN_NAME": "heyingchun", "REAL_NAME": "何迎春",
            "USER_STATUS": "1", "BIZORG_ID": ["o1", "o2"], "BASE_ORG_ID": "o1",
            "POSITION_CODE": "P1001", "POSITION_NAME": "信息通信分公司总经理",
            "DUTY": "总经理", "EMPLOY_NO": "CQ10001", "EMAIL": "heyingchun@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 2. 信息通信分公司分管领导（一）
            "USER_ID": "u-hechuang", "LOGIN_NAME": "hechuang", "REAL_NAME": "何闯",
            "USER_STATUS": "1", "BIZORG_ID": "o1", "BASE_ORG_ID": "o1",
            "POSITION_CODE": "P1002", "POSITION_NAME": "信息通信分公司副总经理",
            "DUTY": "副总经理", "EMPLOY_NO": "CQ10002", "EMAIL": "hechuang@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 3. 信息通信分公司分管领导（二）
            "USER_ID": "u-huangzhengjie", "LOGIN_NAME": "huangzhengjie", "REAL_NAME": "黄正杰",
            "USER_STATUS": "1", "BIZORG_ID": "o1", "BASE_ORG_ID": "o1",
            "POSITION_CODE": "P1003", "POSITION_NAME": "信息通信分公司副总经理",
            "DUTY": "副总经理", "EMPLOY_NO": "CQ10003", "EMAIL": "huangzhengjie@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 4. 平台管理员 + 督办场景管理员
            "USER_ID": "u-dengjunlin", "LOGIN_NAME": "dengjunlin", "REAL_NAME": "邓钧霖",
            "USER_STATUS": "1", "BIZORG_ID": ["o9", "o2"], "BASE_ORG_ID": "o9",
            "POSITION_CODE": "P1004", "POSITION_NAME": "智能体平台系统管理员",
            "DUTY": "系统管理员", "EMPLOY_NO": "CQ10004", "EMAIL": "dengjunlin@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 5. 信通督办专责 + 督办场景管理员
            "USER_ID": "u-yikedeng", "LOGIN_NAME": "yikedeng", "REAL_NAME": "易剋燈",
            "USER_STATUS": "1", "BIZORG_ID": "o2", "BASE_ORG_ID": "o2",
            "POSITION_CODE": "P1005", "POSITION_NAME": "综合管理部督办专责",
            "DUTY": "督办专责", "EMPLOY_NO": "CQ10005", "EMAIL": "yikedeng@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 6. 技术发展部负责人
            "USER_ID": "u-lidehui", "LOGIN_NAME": "lidehui", "REAL_NAME": "李德辉",
            "USER_STATUS": "1", "BIZORG_ID": "o3", "BASE_ORG_ID": "o3",
            "POSITION_CODE": "P1006", "POSITION_NAME": "技术发展部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10006", "EMAIL": "lidehui@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 7. 技术发展部具体执行人（纯一线单视图视角）
            "USER_ID": "u-liwenxin", "LOGIN_NAME": "liwenxin", "REAL_NAME": "李文鑫",
            "USER_STATUS": "1", "BIZORG_ID": "o3", "BASE_ORG_ID": "o3",
            "POSITION_CODE": "P1007", "POSITION_NAME": "技术发展部专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10007", "EMAIL": "liwenxin@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 8. 通信建设运维中心负责人
            "USER_ID": "u-liyou", "LOGIN_NAME": "liyou", "REAL_NAME": "李由",
            "USER_STATUS": "1", "BIZORG_ID": "o11", "BASE_ORG_ID": "o11",
            "POSITION_CODE": "P1008", "POSITION_NAME": "通信建设运维中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10008", "EMAIL": "liyou@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 9. 数字平台架构中心负责人 & 跨部门任务监管主任
            "USER_ID": "u-shenzhenghua", "LOGIN_NAME": "shenzhenghua", "REAL_NAME": "沈正华",
            "USER_STATUS": "1", "BIZORG_ID": ["o9", "o3"], "BASE_ORG_ID": "o9",
            "POSITION_CODE": "P1009", "POSITION_NAME": "数字平台架构中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10009", "EMAIL": "shenzhenghua@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 10. 数字平台架构中心专责（平台测试正式成员）
            "USER_ID": "u-chengxiao", "LOGIN_NAME": "chengxiao", "REAL_NAME": "程晓",
            "USER_STATUS": "1", "BIZORG_ID": "o9", "BASE_ORG_ID": "o9",
            "POSITION_CODE": "P1014", "POSITION_NAME": "数字平台架构中心专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10014", "EMAIL": "chengxiao@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 11. 数字平台架构中心专责（平台测试正式成员）
            "USER_ID": "u-wangzhaohui", "LOGIN_NAME": "wangzhaohui", "REAL_NAME": "王昭辉",
            "USER_STATUS": "1", "BIZORG_ID": "o9", "BASE_ORG_ID": "o9",
            "POSITION_CODE": "P1015", "POSITION_NAME": "数字平台架构中心专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10015", "EMAIL": "wangzhaohui@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 12. 非信通公司人员（外单位特批白名单测试小号）
            "USER_ID": "u-waibuce", "LOGIN_NAME": "waibuce", "REAL_NAME": "张外",
            "USER_STATUS": "1", "BIZORG_ID": "o21", "BASE_ORG_ID": "o21",
            "POSITION_CODE": "P2001", "POSITION_NAME": "星河供电公司综合管理部专责",
            "DUTY": "专责", "EMPLOY_NO": "XH20001", "EMAIL": "waibuce@xh.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            # 13. 星河供电公司运行检修部普通员工（未纳入 o1 与特批白名单，验证 ISC 登录成功但 Hub 403 中文受限拦截）
            "USER_ID": "u-zhoumin", "LOGIN_NAME": "zhoumin", "REAL_NAME": "周敏",
            "USER_STATUS": "1", "BIZORG_ID": "o22", "BASE_ORG_ID": "o22",
            "POSITION_CODE": "P2002", "POSITION_NAME": "星河供电公司运行检修部专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ20002", "EMAIL": "zhoumin@xh.sgcc.local",
            "password": "Cqep.1234",
        },
        # --- 支撑跨部门多主协办、先完免催、单支线退回与 AI 质检边界测试的补充执行角色 ---
        {
            "USER_ID": "u-zhouhang", "LOGIN_NAME": "zhouhang", "REAL_NAME": "周航",
            "USER_STATUS": "1", "BIZORG_ID": "o13", "BASE_ORG_ID": "o13",
            "POSITION_CODE": "P1010", "POSITION_NAME": "通信运维一班专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10010", "EMAIL": "zhouhang@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            "USER_ID": "u-chenyu", "LOGIN_NAME": "chenyu", "REAL_NAME": "陈宇",
            "USER_STATUS": "1", "BIZORG_ID": "o4", "BASE_ORG_ID": "o4",
            "POSITION_CODE": "P1011", "POSITION_NAME": "安全监察部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10011", "EMAIL": "chenyu@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            "USER_ID": "u-wangrui", "LOGIN_NAME": "wangrui", "REAL_NAME": "王睿",
            "USER_STATUS": "1", "BIZORG_ID": "o4", "BASE_ORG_ID": "o4",
            "POSITION_CODE": "P1012", "POSITION_NAME": "安全监察部网络安全专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10012", "EMAIL": "wangrui@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            "USER_ID": "u-linjing", "LOGIN_NAME": "linjing", "REAL_NAME": "林静",
            "USER_STATUS": "1", "BIZORG_ID": "o12", "BASE_ORG_ID": "o12",
            "POSITION_CODE": "P1013", "POSITION_NAME": "信息运维班云平台专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10013", "EMAIL": "linjing@cqxt.sgcc.local",
            "password": "Cqep.1234",
        },
        {
            "USER_ID": "u-zhengyuanbing", "LOGIN_NAME": "zhengyuanbing", "REAL_NAME": "郑元兵",
            "USER_STATUS": "1", "BIZORG_ID": "o1", "BASE_ORG_ID": "o1",
            "POSITION_NAME": "主任", "DUTY": "主任",
            "COMPANY_NAME": "重庆公司", "DEPT_NAME": "数字化部",
            "password": "Cqep.1234",
        },
    ],
}

_data = json.loads(os.environ.get("ISC_MOCK_DATA") or "null") or SEED
USERS = {u["LOGIN_NAME"]: u for u in _data["users"]}
ORGS = _data["orgs"]

TICKETS = {}
TOKENS = {}  # token -> {"user": login, "at": ts, "ip": ip}

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    await _startup()
    yield


app = FastAPI(lifespan=_lifespan)


def _esc(val) -> str:
    return html.escape(str(val or ""), quote=True)


def _is_inactive(user: dict) -> bool:
    if user.get("IS_DELETED") == "1":
        return True
    st = str(user.get("USER_STATUS") or "1").strip().lower()
    return st in ("0", "2", "disabled", "inactive", "停用", "冻结")


def _primary_org(user: dict) -> str:
    val = user.get("BIZORG_ID")
    if isinstance(val, list):
        return str(val[0]) if val else ""
    return str(val or "").split(",")[0].strip()


def _effective_admin_key() -> str:
    return (
        os.environ.get("DSH_MOCK_ISC_ADMIN_KEY", "").strip()
        or os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
    )


def _extract_auth_header_secret(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith(("bearer ", "token ")):
        parts = auth.split(None, 1)
        if len(parts) == 2:
            return parts[1].strip()
    return ""


@app.middleware("http")
async def _admin_gate(request: Request, call_next):
    path = request.url.path
    if path == "/admin" or path.startswith("/admin/") or path.startswith("/admin"):
        expected = _effective_admin_key()
        accept = (request.headers.get("accept") or "").lower()
        wants_json = "application/json" in accept and "text/html" not in accept
        if not expected:
            resp = (
                JSONResponse(
                    {"error": "模拟 ISC 管理接口已上锁（未配置管理密钥，Fail-Closed）"},
                    status_code=403,
                )
                if wants_json
                else HTMLResponse(
                    "<h3>管理页已锁定（Fail-Closed）</h3>"
                    "<p>未配置 DSH_MOCK_ISC_ADMIN_KEY 或 DSH_PLATFORM_API_TOKEN，禁止访问管理接口。</p>",
                    status_code=403,
                )
            )
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["X-Frame-Options"] = "SAMEORIGIN"
            return resp

        hdr_key = (request.headers.get("x-admin-key") or "").strip()
        auth_key = _extract_auth_header_secret(request)
        cookie_key = (request.cookies.get("mock_isc_admin") or "").strip()
        query_key = (request.query_params.get("key") or "").strip()
        form_key = ""
        header_or_query_ok = any(
            cand and secrets.compare_digest(cand, expected)
            for cand in (hdr_key, auth_key, query_key)
        )
        cookie_ok = bool(cookie_key and secrets.compare_digest(cookie_key, expected))
        if (
            not header_or_query_ok
            and not cookie_ok
            and request.method in ("POST", "PUT", "PATCH", "DELETE")
            and "application/x-www-form-urlencoded"
            in (request.headers.get("content-type") or "").lower()
        ):
            raw_body = await request.body()
            if len(raw_body) <= 65536:
                parsed_form = urllib.parse.parse_qs(raw_body.decode("utf-8", errors="ignore"))
                form_key = (
                    (parsed_form.get("admin_key") or parsed_form.get("key") or [""])[0]
                ).strip()

        form_ok = bool(form_key and secrets.compare_digest(form_key, expected))
        if not (header_or_query_ok or cookie_ok or form_ok):
            resp = (
                JSONResponse({"error": "forbidden: invalid or missing admin key"}, status_code=403)
                if wants_json
                else HTMLResponse(
                    "<h3>管理页已上锁</h3>"
                    "<p>需要维护名录请携带有效管理密钥访问。</p>",
                    status_code=403,
                )
            )
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["X-Frame-Options"] = "SAMEORIGIN"
            return resp

        if (
            cookie_ok
            and not (header_or_query_ok or form_ok)
            and request.method in ("POST", "PUT", "PATCH", "DELETE")
        ):
            sec_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            origin_hdr = (request.headers.get("origin") or "").strip().lower()
            req_origin = f"{request.url.scheme}://{request.headers.get('host') or request.url.netloc}".lower()
            if (sec_site and sec_site not in ("same-origin", "none")) or (
                origin_hdr and origin_hdr.rstrip("/") != req_origin.rstrip("/")
            ):
                resp = JSONResponse({"error": "跨源管理写请求已被拦截"}, status_code=403)
                resp.headers["X-Content-Type-Options"] = "nosniff"
                resp.headers["X-Frame-Options"] = "SAMEORIGIN"
                return resp

        resp = await call_next(request)
        if query_key and secrets.compare_digest(query_key, expected) and not cookie_ok:
            is_https = (os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().lower().startswith("https://")
            resp.set_cookie(
                "mock_isc_admin",
                expected,
                httponly=True,
                samesite="lax",
                secure=is_https,
            )
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return resp

    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


PRODUCT_NAME = (os.environ.get("DSH_PRODUCT_NAME") or "").strip() or "渝电小信"

BRAND_LOGO_URI = (
    "data:image/svg+xml;base64,"
    "PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA5NiA5NiIgZmlsbD0ibm9uZSI+"
    "CiAgPGRlZnM+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9Inl4LWJnIiB4MT0iOCIgeTE9IjYiIHgyPSI4OCIgeTI9IjkwIiBn"
    "cmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwRUE4"
    "OEQiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMDZCNUIiLz4KICAgICAgPHN0b3Agb2Zmc2V0"
    "PSIxMDAlIiBzdG9wLWNvbG9yPSIjMDAzRDMzIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGxpbmVhckdyYWRpZW50"
    "IGlkPSJ5eC1yaW0iIHgxPSIxMiIgeTE9IjYiIHgyPSI4NCIgeTI9IjkwIiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVz"
    "ZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNCMEZGRjAiIHN0b3Atb3BhY2l0eT0iMC40OCIvPgog"
    "ICAgICA8c3RvcCBvZmZzZXQ9IjUyJSIgc3RvcC1jb2xvcj0iI0ZGRkZGRiIgc3RvcC1vcGFjaXR5PSIwLjEwIi8+CiAgICAg"
    "IDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMjgyMSIgc3RvcC1vcGFjaXR5PSIwLjM1Ii8+CiAgICA8L2xp"
    "bmVhckdyYWRpZW50PgogICAgPGxpbmVhckdyYWRpZW50IGlkPSJ5eC1wcmlzbSIgeDE9IjI2IiB5MT0iMTgiIHgyPSI3MCIg"
    "eTI9Ijc4IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29s"
    "b3I9IiM4REZDRTYiIHN0b3Atb3BhY2l0eT0iMC4yNiIvPgogICAgICA8c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9"
    "IiMwMEI4OUMiIHN0b3Atb3BhY2l0eT0iMC4wNiIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVu"
    "dCBpZD0ieXgtd2F2ZSIgeDE9IjE4IiB5MT0iNDgiIHgyPSI3OCIgeTI9IjQ4IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VP"
    "blVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNEN0ZGRjYiLz4KICAgICAgPHN0b3Agb2Zmc2V0"
    "PSI0OCUiIHN0b3AtY29sb3I9IiNGRkZGRkYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjOUJG"
    "OEU0Ii8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8cmVjdCB4PSI0IiB5PSI0IiB3aWR0aD0iODgiIGhl"
    "aWdodD0iODgiIHJ4PSIyMiIgZmlsbD0idXJsKCN5eC1iZykiLz4KICA8cmVjdCB4PSI0Ljc1IiB5PSI0Ljc1IiB3aWR0aD0i"
    "ODYuNSIgaGVpZ2h0PSI4Ni41IiByeD0iMjEuMjUiIHN0cm9rZT0idXJsKCN5eC1yaW0pIiBzdHJva2Utd2lkdGg9IjEuNSIv"
    "PgogIDxwb2x5Z29uIHBvaW50cz0iNDgsMTUgNzYsMzEuNSA3Niw2NC41IDQ4LDgxIDIwLDY0LjUgMjAsMzEuNSIgZmlsbD0i"
    "dXJsKCN5eC1wcmlzbSkiIHN0cm9rZT0iIzlDRjlFNiIgc3Ryb2tlLW9wYWNpdHk9IjAuMzQiIHN0cm9rZS13aWR0aD0iMS42"
    "IiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+CiAgPGNpcmNsZSBjeD0iNDgiIGN5PSI0OCIgcj0iMjIiIHN0cm9rZT0iIzhF"
    "RjdFMiIgc3Ryb2tlLW9wYWNpdHk9IjAuMjIiIHN0cm9rZS13aWR0aD0iMS41Ii8+CiAgPHBhdGggZD0iTTE5IDUxSDMxLjVM"
    "NDEuNSAyN0w1My41IDY4TDYzIDQyTDY4LjUgNDhINzciIHN0cm9rZT0idXJsKCN5eC13YXZlKSIgc3Ryb2tlLXdpZHRoPSI2"
    "LjIiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIgc3Ryb2tlLWxpbmVqb2luPSJyb3VuZCIvPgogIDxjaXJjbGUgY3g9IjE5IiBj"
    "eT0iNTEiIHI9IjQuMiIgZmlsbD0iI0ZGRkZGRiIvPgogIDxjaXJjbGUgY3g9IjQxLjUiIGN5PSIyNyIgcj0iMy42IiBmaWxs"
    "PSIjQjhGRkYwIi8+CiAgPGNpcmNsZSBjeD0iNzciIGN5PSI0OCIgcj0iNSIgZmlsbD0iI0ZGRkZGRiIvPgogIDxjaXJjbGUg"
    "Y3g9Ijc3IiBjeT0iNDgiIHI9IjguNSIgc3Ryb2tlPSIjOUVGQkU3IiBzdHJva2Utb3BhY2l0eT0iMC40NiIgc3Ryb2tlLXdp"
    "ZHRoPSIxLjgiLz4KPC9zdmc+"
)

LOGIN_PAGE = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>统一权限平台登录 · {html.escape(PRODUCT_NAME)}</title>
<link rel="icon" type="image/svg+xml" href="{BRAND_LOGO_URI}">
<style>
*{{box-sizing:border-box}}
body{{font:13.5px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0;
background:radial-gradient(120% 80% at 50% 0%,rgba(14,168,141,.08) 0%,rgba(247,249,248,0) 65%),#F7F9F8;color:#182220}}
.card{{background:rgba(255,255,255,.94);backdrop-filter:blur(14px);border:1px solid #E3ECE9;border-radius:16px;
box-shadow:0 12px 36px rgba(0,78,66,.08),inset 0 1px 0 rgba(255,255,255,.9);padding:36px 36px 32px;width:396px;max-width:calc(100vw - 32px)}}
.logo{{display:flex;align-items:center;gap:12px;margin-bottom:22px;padding-bottom:16px;border-bottom:1px solid #EDF2F0}}
.mark-logo{{width:38px;height:38px;display:block;flex-shrink:0;object-fit:contain}}
.brand-txt{{display:flex;flex-direction:column;gap:2px}}
h1{{font-size:18px;line-height:22px;font-weight:650;letter-spacing:.015em;margin:0;color:#111B19}}
.sub{{color:#647370;font-size:12px;line-height:16px;margin:0}}
label{{display:block;font-size:12px;color:#52615E;margin:12px 0 5px;font-weight:500}}
input{{width:100%;height:38px;padding:6px 11px;border:1px solid #D5DFDC;border-radius:8px;font:inherit;font-size:13px;background:#fff;color:#182220;transition:border-color .15s,box-shadow .15s}}
input:focus{{outline:none;border-color:#006B5B;box-shadow:0 0 0 3px rgba(0,107,91,.14)}}
button{{width:100%;height:40px;margin-top:16px;background:linear-gradient(180deg,#067D6B 0%,#006B5B 100%);color:#fff;font-weight:600;
border:0;border-radius:9px;font:inherit;font-size:13.5px;cursor:pointer;box-shadow:0 4px 12px rgba(0,107,91,.22);transition:transform .12s,box-shadow .15s}}
button:hover{{transform:translateY(-1px);box-shadow:0 6px 16px rgba(0,107,91,.28)}}
.err{{color:#C43228;font-size:12.5px;min-height:18px;margin-top:8px}}
</style></head><body><div class="card">
<div class="logo"><img class="mark-logo" src="{BRAND_LOGO_URI}" width="38" height="38" alt="{html.escape(PRODUCT_NAME)}"><div class="brand-txt"><h1>{html.escape(PRODUCT_NAME)}</h1><p class="sub">统一权限认证 · ISC_SSO 单点登录</p></div></div>
<form method="post" action="/isc_sso/oauth2.0/authorize">
<input type="hidden" name="client_id" value="__CID__">
<input type="hidden" name="redirect_uri" value="__URI__">
<input type="hidden" name="state" value="__STATE__">
<label>登录账号</label>
<input name="login_name" placeholder="请输入登录账号（姓名全拼）" autofocus required>
<label>登录口令</label>
<input name="password" type="password" placeholder="请输入登录口令" required>
<div class="err">__ERR__</div>
<button>登 录</button>
</form></div></body></html>"""


def _page(client_id="", redirect_uri="", state="", err=""):
    return (
        LOGIN_PAGE.replace("__CID__", _esc(client_id))
        .replace("__URI__", _esc(redirect_uri))
        .replace("__STATE__", _esc(state))
        .replace("__ERR__", _esc(err))
    )


def _issue_ticket(login_name: str, redirect_uri: str, ip: str = "") -> str:
    ticket = "ST-" + secrets.token_hex(16)
    TICKETS[ticket] = {
        "user": login_name,
        "redirect_uri": redirect_uri,
        "at": time.time(),
        "ip": ip,
    }
    return ticket


@app.get("/isc_sso/oauth2.0/authorize", response_class=HTMLResponse)
async def authorize_get(request: Request):
    q = request.query_params
    return _page(
        q.get("client_id", ""),
        q.get("redirect_uri", ""),
        q.get("state", ""),
    )


@app.post("/isc_sso/oauth2.0/authorize", response_class=HTMLResponse)
async def authorize_post(
    request: Request,
    login_name: str = Form(""),
    password: str = Form(""),
    client_id: str = Form(""),
    redirect_uri: str = Form(""),
    state: str = Form(""),
):
    user = USERS.get(login_name)
    if client_id != CLIENT_ID:
        return _page(client_id, redirect_uri, state, "client_id 未注册")
    if not user or not secrets.compare_digest(str(user.get("password") or ""), str(password or "")):
        return _page(client_id, redirect_uri, state, "账号或口令错误")
    if _is_inactive(user):
        return _page(client_id, redirect_uri, state, "账号已停用")
    ip = request.client.host if request.client else "127.0.0.1"
    oauth_flow = os.environ.get("ISC_MOCK_OAUTH_FLOW", "ticket").strip().lower()
    if oauth_flow == "implicit":
        token = "AT-" + secrets.token_hex(24)
        TOKENS[token] = {
            "user": login_name,
            "at": int(time.time() * 1000),
            "ip": ip,
        }
        frag = urllib.parse.urlencode(
            {
                "access_token": token,
                "state": state,
                "expires": "7200",
                "token_type": "bearer",
            }
        )
        return RedirectResponse(f"{redirect_uri}#{frag}", status_code=302)
    ticket = _issue_ticket(login_name, redirect_uri, ip)
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(
        f"{redirect_uri}{sep}ticket={ticket}&state={urllib.parse.quote(state, safe='')}",
        status_code=302,
    )


@app.api_route("/isc_sso/oauth2.0/accessToken", methods=["GET", "POST"])
@app.post("/oauth/token")
async def access_token(request: Request):
    if request.method == "GET":
        params = dict(request.query_params)
    else:
        form = await request.form()
        params = dict(form)
        for k, v in request.query_params.items():
            params.setdefault(k, v)
    ticket = str(params.get("code") or params.get("ticket") or "").strip()
    if str(params.get("client_id") or "").strip() != CLIENT_ID:
        return JSONResponse({"error": "invalid_client"}, status_code=401)
    provided_secret = params.get("client_secret")
    if (
        CLIENT_SECRET
        and provided_secret is not None
        and str(provided_secret) != ""
        and not secrets.compare_digest(str(provided_secret), str(CLIENT_SECRET))
    ):
        return JSONResponse({"error": "invalid_secret"}, status_code=401)
    t = TICKETS.pop(ticket, None)
    if not t or time.time() - t["at"] > 600:
        return JSONResponse({"error": "invalid_ticket"}, status_code=400)
    token = "AT-" + secrets.token_hex(24)
    TOKENS[token] = {
        "user": t["user"],
        "at": int(time.time() * 1000),
        "ip": t.get("ip", "127.0.0.1"),
    }
    resp_mode = os.environ.get("ISC_MOCK_TOKEN_FORMAT", "json").strip().lower()
    if resp_mode == "redirect":
        cb = str(params.get("redirect_uri") or t.get("redirect_uri") or "").strip()
        frag = urllib.parse.urlencode(
            {
                "access_token": token,
                "state": str(params.get("state") or ""),
                "expires": "7200",
                "token_type": "bearer",
            }
        )
        return RedirectResponse(f"{cb}#{frag}", status_code=302)
    if resp_mode == "form":
        return Response(
            content=f"access_token={token}&expires=7200&token_type=bearer",
            media_type="text/plain; charset=utf-8",
        )
    return {
        "access_token": token,
        "expires": 7200,
        "token_type": "bearer",
    }


@app.get("/isc_sso/oauth2.0/profile")
async def profile(access_token: str = ""):
    info = TOKENS.get(access_token)
    login = info["user"] if isinstance(info, dict) else info
    user = USERS.get(login) if login else None
    if not user or _is_inactive(user):
        return JSONResponse({"error": "invalid_token"}, status_code=401)
    # 完整对齐国网重庆 OAuth2 手册与真机实测全部字段
    ts = info.get("at", int(time.time() * 1000)) if isinstance(info, dict) else int(time.time() * 1000)
    return {
        "id": user["USER_ID"],
        "iscUserId": user["USER_ID"],
        "scop": "0",
        "state": 1,
        "provinceId": PROVINCE_ID,
        "username": user["LOGIN_NAME"],
        "iscUserSourceId": user["LOGIN_NAME"],
        "iscAdCode": user["LOGIN_NAME"],
        "logintime": ts,
        "name": user.get("REAL_NAME", ""),
        "ip": info.get("ip", "127.0.0.1") if isinstance(info, dict) else "127.0.0.1",
        "baseOrgId": user.get("BASE_ORG_ID") or _primary_org(user),
    }


def _is_safe_logout_target(raw_target: str, request: Request) -> bool:
    target = str(raw_target or "").strip()
    if not target or "\\" in target or "\r" in target or "\n" in target:
        return False
    parsed = urllib.parse.urlsplit(target)
    if "\\" in urllib.parse.unquote(parsed.path or ""):
        return False
    if target.startswith("/"):
        return not target.startswith("//") and not parsed.scheme and not parsed.netloc
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    host_lower = parsed.hostname.lower()
    if host_lower in ("127.0.0.1", "localhost"):
        return True
    allowed_origins: set[str] = set()
    req_host = (request.headers.get("host") or request.url.netloc or "").split(",")[0].strip().lower()
    req_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
    if req_host:
        allowed_origins.add(f"{req_proto}://{req_host}")
    for env_k in ("DSH_PUBLIC_ORIGIN", "DSH_ISC_PUBLIC_BASE", "DSH_ISC_BASE"):
        env_v = (os.environ.get(env_k) or "").strip()
        if env_v:
            ep = urllib.parse.urlsplit(env_v)
            if ep.scheme and ep.netloc:
                allowed_origins.add(f"{ep.scheme.lower()}://{ep.netloc.lower()}")
    target_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    return target_origin in allowed_origins


@app.get("/isc_sso/logout", response_class=HTMLResponse)
async def logout(
    request: Request,
    redirect_uri: str = "",
    service: str = "",
    iscUserId: str = "",
):
    if iscUserId:
        for tok, info in list(TOKENS.items()):
            login = info["user"] if isinstance(info, dict) else info
            u = USERS.get(login)
            if u and u.get("USER_ID") == iscUserId:
                TOKENS.pop(tok, None)
    target = (redirect_uri or service or "").strip()
    if target and _is_safe_logout_target(target, request):
        return RedirectResponse(target, status_code=302)
    return """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>已退出</title><style>
body{font:14px/1.6 system-ui,sans-serif;display:flex;justify-content:center;
align-items:center;min-height:100vh;margin:0;background:#f5f6f8}
.card{background:#fff;border:1px solid #e5e5e5;border-radius:10px;
padding:32px 36px;text-align:center}
a{color:#0e5a50}</style></head><body><div class="card">
<h1>已退出登录</h1>
<p><a href="javascript:history.back()">返回</a></p>
</div></body></html>"""


def _xml_esc(val) -> str:
    return (
        str(val or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _build_soap_envelope(op: str, records: list) -> bytes:
    """按 isc_services_v1.0.wsdl 构造真实国网 SOAP 1.1 同步推送报文。"""
    parts = []
    if op == "syncBizOrganization":
        for o in records:
            fields = []
            for k in (
                "BIZORG_ID", "BIZORG_CODE", "BIZORG_NAME", "SHORT_NAME",
                "BIZORG_TYPE", "PARENT_BIZORG_ID", "SORT_NO", "BASE_ORG_CODE",
                "BIZORG_DESC", "UPDATE_DATE", "IS_DELETED", "BIZORG_CATLOG",
            ):
                if k in o:
                    fields.append(f"<{k}>{_xml_esc(o[k])}</{k}>")
            parts.append("<OrgList>" + "".join(fields) + "</OrgList>")
    elif op == "syncUser":
        for u in records:
            fields = []
            for k in (
                "USER_ID", "LOGIN_NAME", "REAL_NAME", "USER_STATUS",
                "GENDER", "MOBILE", "EMAIL", "EMPLOY_NO",
                "POSITION_CODE", "POSITION_NAME", "JOB", "DUTY",
                "UPDATE_DATE", "IS_DELETED",
            ):
                if k in u:
                    fields.append(f"<{k}>{_xml_esc(u[k])}</{k}>")
            # 手册 BIZORG_ID 为 0..n 重复元素
            raw_orgs = u.get("BIZORG_ID")
            if isinstance(raw_orgs, list):
                org_list = [x for x in raw_orgs if x]
            else:
                org_list = [x.strip() for x in str(raw_orgs or "").split(",") if x.strip()]
            for oid in org_list:
                fields.append(f"<BIZORG_ID>{_xml_esc(oid)}</BIZORG_ID>")
            # 手册用户扩展属性 BASE_ORG_ID 及自定义单位/部门文本经 <EXTENDS> 传递
            for ext_k in ("BASE_ORG_ID", "COMPANY_NAME", "DEPT_NAME"):
                if u.get(ext_k):
                    fields.append(
                        f"<EXTENDS><KEY>{ext_k}</KEY>"
                        f"<VALUE>{_xml_esc(u[ext_k])}</VALUE></EXTENDS>"
                    )
            parts.append("<UserList>" + "".join(fields) + "</UserList>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"'
        ' xmlns:tns="http://www.sgcc.com/isc/service/">'
        "<soap:Body>"
        f"<tns:{op}>{''.join(parts)}</tns:{op}>"
        "</soap:Body>"
        "</soap:Envelope>"
    )
    return xml.encode("utf-8")


async def _push_sync():
    """启动后按真实国网 WSDL SOAP XML 推给平台 /api/idp/isc/soap。"""
    if not PLATFORM_TOKEN:
        return
    headers = {
        "Authorization": f"token {PLATFORM_TOKEN}",
        "Content-Type": "text/xml; charset=utf-8",
    }
    ud = time.strftime("%Y-%m-%d %H:%M:%S")
    payloads = [
        (
            "syncBizOrganization",
            [{**o, "UPDATE_DATE": ud, "IS_DELETED": "0"} for o in ORGS],
        ),
        (
            "syncUser",
            [
                {k: v for k, v in u.items() if k != "password"}
                | {"UPDATE_DATE": ud, "IS_DELETED": "0"}
                for u in USERS.values()
            ],
        ),
    ]
    async with httpx.AsyncClient(timeout=10) as cli:
        for _ in range(60):
            try:
                ok = True
                for op, recs in payloads:
                    r = await cli.post(
                        f"{PLATFORM_URL}/api/idp/isc/soap",
                        headers=headers,
                        content=_build_soap_envelope(op, recs),
                    )
                    ok = ok and r.status_code == 200 and "<result>0</result>" in r.text
                if ok:
                    print("[mock-isc] SOAP sync pushed", flush=True)
                    return
            except Exception:
                pass
            await asyncio.sleep(3)


async def _startup():
    sync_flag = os.environ.get("DSH_MOCK_ISC_SYNC_ON_START", "1").strip().lower()
    if sync_flag not in ("0", "false", "no", "off"):
        asyncio.create_task(_push_sync())


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


async def _push(op: str, records: list):
    """按真实国网 SOAP XML 推送至平台 /api/idp/isc/soap。"""
    if not PLATFORM_TOKEN:
        return
    try:
        async with httpx.AsyncClient(timeout=8) as cli:
            await cli.post(
                f"{PLATFORM_URL}/api/idp/isc/soap",
                headers={
                    "Authorization": f"token {PLATFORM_TOKEN}",
                    "Content-Type": "text/xml; charset=utf-8",
                },
                content=_build_soap_envelope(op, records),
            )
    except Exception:
        pass


ADMIN_CSS = """<style>
*{box-sizing:border-box}
body{font:13px/1.58 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;max-width:1240px;margin:24px auto;padding:0 24px 40px;background:#FFFFFF;color:#182220}
h1{font-size:19px;font-weight:600;margin:0 0 8px;color:#111B19}h2{font-size:14px;font-weight:600;margin:20px 0 8px;color:#14201E}
table{border-collapse:collapse;width:100%;margin:8px 0 18px;background:#fff;border:1px solid #E5EBE9;border-radius:10px;overflow:hidden}
td,th{border-bottom:1px solid #F0F4F3;padding:9px 13px;text-align:left;font-size:12.5px}
th{background:#FAFCFB;color:#586764;font-weight:600;font-size:12px;border-bottom:1px solid #E8EEEC}
input,select{font:inherit;height:31px;padding:4px 10px;margin:3px 6px 3px 0;border:1px solid #D5DFDC;border-radius:7px;background:#fff;font-size:12.5px}
input:focus,select:focus{outline:none;border-color:#006B5B;box-shadow:0 0 0 2px rgba(0,107,91,.11)}
button{font:inherit;height:31px;padding:0 13px;cursor:pointer;border:1px solid #006B5B;background:#006B5B;color:#fff;border-radius:7px;font-size:12.5px;font-weight:500}
button:hover{background:#005447}
.del{color:#C43228;border:1px solid #F4CECB;background:#fff;height:27px;padding:0 9px;font-size:12px}
.del:hover{background:#FDF1F0}
.mock-note{margin:8px 0 16px;padding:9px 13px;font-size:12.5px;color:#0E4E44;background:#EEF6F4;border:1px solid #CFE4DF;border-radius:8px}
.tag{display:inline-block;background:#EEF6F4;color:#006B5B;border:1px solid #CFE4DF;border-radius:5px;font-size:11.5px;font-weight:500;padding:1px 7px;margin-left:8px;vertical-align:middle}
.badge{display:inline-block;padding:1.5px 7px;border-radius:6px;font-size:11.5px;background:#EEF6F4;color:#006B5B;border:1px solid #CFE4DF}
.badge-unit{background:#F1F5F4;color:#31403D;border-color:#E5EBE9}
fieldset{border:1px solid #E5EBE9;border-radius:10px;margin-bottom:16px;padding:12px 16px;background:#FAFCFB}
legend{font-size:12.5px;color:#14201E;font-weight:600;padding:0 6px}
form{display:inline}
a{color:#006B5B;text-decoration:none}a:hover{text-decoration:underline}
.muted{color:#687673}
</style>"""


def _org_options(sel=""):
    return "".join(
        f'<option value="{_esc(o["BIZORG_ID"])}"'
        f'{" selected" if o["BIZORG_ID"] == sel else ""}>'
        f'[{ "单位" if o.get("BIZORG_CATLOG") == "1" else "部门" }] {_esc(o["BIZORG_NAME"])} ({_esc(o["BIZORG_ID"])})</option>'
        for o in ORGS
    )


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(q: str = "", edit: str = "", org_edit: str = ""):
    editing = USERS.get(edit) or {}
    org_editing = (
        next((o for o in ORGS if o["BIZORG_ID"] == org_edit), {})
        if org_edit
        else {}
    )
    ql = q.strip().lower()
    users = [
        u for u in USERS.values()
        if not ql or ql in (
            f"{u['LOGIN_NAME']}{u.get('REAL_NAME', '')}"
            f"{u.get('POSITION_NAME', '')}{u.get('DUTY', '')}{u.get('EMPLOY_NO', '')}"
        ).lower()
    ]

    def _org_label(raw_val):
        ids = raw_val if isinstance(raw_val, list) else [x.strip() for x in str(raw_val or "").split(",") if x.strip()]
        names = []
        for oid in ids:
            nm = next((o["BIZORG_NAME"] for o in ORGS if o["BIZORG_ID"] == oid), oid)
            names.append(nm)
        return "、".join(names) or "—"

    org_rows = "".join(
        f"<tr><td>{_esc(o['BIZORG_ID'])}</td>"
        f"<td><span class='badge {'badge-unit' if o.get('BIZORG_CATLOG') == '1' else ''}'>"
        f"{'1·单位' if o.get('BIZORG_CATLOG') == '1' else '2·部门'}</span></td>"
        f"<td>{_esc(o.get('BIZORG_CODE', '') or '—')}</td>"
        f"<td><b>{_esc(o['BIZORG_NAME'])}</b></td>"
        f"<td>{_esc(o.get('PARENT_BIZORG_ID', '') or '—')}</td>"
        f"<td>{_esc(o.get('BIZORG_TYPE', ''))}</td>"
        f"<td>{_esc(o.get('SORT_NO', '') or '—')}</td>"
        f'<td><a href="/admin?org_edit={urllib.parse.quote(o["BIZORG_ID"], safe="")}">编辑</a> '
        f'<form method="post" action="/admin/org/delete">'
        f'<input type="hidden" name="bizorg_id" value="{_esc(o["BIZORG_ID"])}">'
        f'<button class="del">删除</button></form></td></tr>'
        for o in ORGS
    )
    user_rows = "".join(
        f"<tr><td><b>{_esc(u['LOGIN_NAME'])}</b></td>"
        f"<td>{_esc(u.get('REAL_NAME', ''))}</td>"
        f"<td class='muted'>{_esc(u.get('EMPLOY_NO', '') or '—')}</td>"
        f"<td>{_esc(_org_label(u.get('BIZORG_ID', '')))}</td>"
        f"<td>{_esc(u.get('POSITION_NAME', ''))}</td>"
        f"<td>{_esc(u.get('DUTY', '') or '—')}</td>"
        f"<td>{'<span class=\"badge\" style=\"background:#fee2e2;color:#dc2626\">停用</span>' if _is_inactive(u) else '<span class=\"badge\">正常</span>'}</td>"
        f'<td><a href="/admin?edit={urllib.parse.quote(u["LOGIN_NAME"], safe="")}&q={urllib.parse.quote(q, safe="")}">编辑</a> '
        f'<form method="post" action="/admin/user/toggle">'
        f'<input type="hidden" name="login_name" value="{_esc(u["LOGIN_NAME"])}">'
        f'<button style="padding:3px 9px;font-size:12px;background:#fff;color:#0e5a50;margin:0 4px">'
        f'{"启用" if _is_inactive(u) else "停用"}</button></form>'
        f'<form method="post" action="/admin/user/delete">'
        f'<input type="hidden" name="user_id" value="{_esc(u["USER_ID"])}">'
        f'<button class="del">删除</button></form></td></tr>'
        for u in users
    )
    legend = "编辑用户" if editing else "新增用户"
    org_legend = "编辑组织" if org_editing else "新增组织"
    edit_org_val = _primary_org(editing) if editing else ""
    cat_val = org_editing.get("BIZORG_CATLOG", "2")
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>统一权限平台管理台（模拟）</title>{ADMIN_CSS}</head><body>
<h1>统一权限平台管理台<span class="tag">模拟 · 双公司多组织</span></h1>
<p class="mock-note">联调模拟环境：已按国网 ISC 手册对齐 <b>BIZORG_CATLOG（1=单位/2=部门）</b>、单位编号、工号/职务、多组织 0..n 与 OAuth 9 字段；正式部署由真实 ISC 接管，此入口届时下线。</p>

<fieldset><legend>{legend}</legend>
<form method="post" action="/admin/user/save">
<input name="login_name" placeholder="登录名" required value="{_esc(editing.get('LOGIN_NAME', ''))}"{' readonly' if editing else ''}>
<input name="real_name" placeholder="姓名" required value="{_esc(editing.get('REAL_NAME', ''))}">
<input name="employ_no" placeholder="工号" style="width:110px" value="{_esc(editing.get('EMPLOY_NO', ''))}">
<input name="position_name" placeholder="岗位名称" value="{_esc(editing.get('POSITION_NAME', ''))}">
<input name="duty" placeholder="职务" style="width:110px" value="{_esc(editing.get('DUTY', ''))}">
<select name="bizorg_id"><option value="">主所属组织</option>{_org_options(edit_org_val)}</select>
<select name="extra_bizorg_id"><option value="">兼职组织（可选，0..n）</option>{_org_options((editing.get("BIZORG_ID")[1] if isinstance(editing.get("BIZORG_ID"), list) and len(editing.get("BIZORG_ID")) > 1 else ""))}</select>
<input name="password" type="text" placeholder="口令" style="width:110px" value="Cqep.1234">
<button>保存并 SOAP 同步</button>{' <a href="/admin">取消编辑</a>' if editing else ''}</form>
</fieldset>

<h2>用户名录（{len(users)}）</h2>
<form method="get" action="/admin" style="display:block;margin:4px 0 8px">
<input name="q" placeholder="按登录名/姓名/岗位/职务/工号搜索" style="width:260px" value="{_esc(q)}">
<button>搜索</button>{' <a href="/admin">清除</a>' if q else ''}</form>
<table><tr><th>登录名</th><th>姓名</th><th>工号</th><th>所属组织</th><th>岗位</th><th>职务</th><th>状态</th><th>操作</th></tr>{user_rows}</table>

<fieldset><legend>{org_legend}</legend>
<form method="post" action="/admin/org/save">
{'<input type="hidden" name="bizorg_id" value="' + _esc(org_editing.get('BIZORG_ID', '')) + '">' if org_editing else ''}
<input name="bizorg_name" placeholder="组织名称" required value="{_esc(org_editing.get('BIZORG_NAME', ''))}">
<select name="bizorg_catlog">
<option value="1"{' selected' if cat_val == '1' else ''}>1 = 单位</option>
<option value="2"{' selected' if cat_val != '1' else ''}>2 = 部门</option>
</select>
<input name="bizorg_code" placeholder="单位编号（单位必填）" style="width:150px" value="{_esc(org_editing.get('BIZORG_CODE', ''))}">
<select name="parent_bizorg_id"><option value="">上级组织（空=顶层）</option>{_org_options(org_editing.get('PARENT_BIZORG_ID', ''))}</select>
<input name="bizorg_type" placeholder="组织类型（如 市公司/职能部门/班组）" value="{_esc(org_editing.get('BIZORG_TYPE', '职能部门'))}">
<input name="sort_no" placeholder="排序号" style="width:80px" value="{_esc(org_editing.get('SORT_NO', ''))}">
<button>保存并同步</button>{' <a href="/admin">取消编辑</a>' if org_editing else ''}</form>
</fieldset>

<h2>业务组织树（{len(ORGS)}）</h2>
<table><tr><th>BIZORG_ID</th><th>组织种类</th><th>单位编号</th><th>组织名称</th><th>上级</th><th>组织类型</th><th>排序号</th><th>操作</th></tr>{org_rows}</table>
</body></html>"""


@app.post("/admin/user/save", response_class=HTMLResponse)
async def admin_user_save(
    request: Request,
    login_name: str = Form(""),
    real_name: str = Form(""),
    employ_no: str = Form(""),
    position_name: str = Form(""),
    duty: str = Form(""),
    company_name: str = Form(""),
    dept_name: str = Form(""),
    bizorg_id: str = Form(""),
    extra_bizorg_id: str = Form(""),
    password: str = Form(""),
    user_id: str = Form(""),
):
    clean_login = login_name.strip()
    if not clean_login:
        return JSONResponse({"error": "login_name required"}, status_code=400)
    prev = USERS.get(clean_login)
    # 新建账号优先沿用平台目录已分配的 USER_ID，避免同一登录名在 isc_users 落两条不同 USER_ID 记录
    user = dict(prev) if prev else {
        "USER_ID": user_id.strip()[:100] or ("u-" + secrets.token_hex(4)),
        "LOGIN_NAME": clean_login,
    }
    orgs_val = [x for x in (bizorg_id.strip(), extra_bizorg_id.strip()) if x]
    if len(orgs_val) == 1:
        orgs_field = orgs_val[0]
        base_org_field = orgs_val[0]
    elif len(orgs_val) > 1:
        orgs_field = list(dict.fromkeys(orgs_val))
        base_org_field = orgs_val[0]
    elif prev is not None:
        orgs_field = prev.get("BIZORG_ID", "")
        base_org_field = prev.get("BASE_ORG_ID", "")
    else:
        orgs_field = ""
        base_org_field = ""
    effective_pwd = password if password else (str(prev.get("password") or "Cqep.1234") if prev else "Cqep.1234")
    user.update({
        "REAL_NAME": real_name.strip() or user.get("REAL_NAME", ""),
        "USER_STATUS": user.get("USER_STATUS") or "1",
        "BIZORG_ID": orgs_field,
        "BASE_ORG_ID": base_org_field,
        "EMPLOY_NO": employ_no.strip() if employ_no.strip() else user.get("EMPLOY_NO", ""),
        "POSITION_NAME": position_name.strip() if position_name.strip() else user.get("POSITION_NAME", ""),
        "DUTY": duty.strip() if duty.strip() else user.get("DUTY", ""),
        "password": effective_pwd,
    })
    if company_name.strip():
        user["COMPANY_NAME"] = company_name.strip()
    if dept_name.strip():
        user["DEPT_NAME"] = dept_name.strip()
    USERS[clean_login] = user
    await _push(
        "syncUser",
        [
            {k: v for k, v in user.items() if k != "password"}
            | {"UPDATE_DATE": _now(), "IS_DELETED": "0"}
        ],
    )
    accept = (request.headers.get("accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return JSONResponse({"ok": True, "login_name": clean_login, "user_id": user["USER_ID"]})
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/user/toggle", response_class=HTMLResponse)
async def admin_user_toggle(login_name: str = Form("")):
    """切换 USER_STATUS（1=正常 / 0=停用），按真实 ISC 语义推送 SOAP syncUser。"""
    u = USERS.get(login_name)
    if u:
        u["USER_STATUS"] = "1" if _is_inactive(u) else "0"
        await _push(
            "syncUser",
            [
                {k: v for k, v in u.items() if k != "password"}
                | {"UPDATE_DATE": _now(), "IS_DELETED": "0"}
            ],
        )
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/user/delete", response_class=HTMLResponse)
async def admin_user_delete(user_id: str = Form("")):
    for name, u in list(USERS.items()):
        if u["USER_ID"] == user_id:
            del USERS[name]
            await _push(
                "syncUser",
                [{
                    "USER_ID": user_id,
                    "LOGIN_NAME": name,
                    "UPDATE_DATE": _now(),
                    "IS_DELETED": "1",
                }],
            )
            break
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/org/save", response_class=HTMLResponse)
async def admin_org_save(
    bizorg_name: str = Form(""),
    bizorg_catlog: str = Form("2"),
    bizorg_code: str = Form(""),
    parent_bizorg_id: str = Form(""),
    bizorg_type: str = Form(""),
    sort_no: str = Form(""),
    bizorg_id: str = Form(""),
):
    org = next((o for o in ORGS if o["BIZORG_ID"] == bizorg_id), None)
    if org is None:
        org = {
            "BIZORG_ID": "o-" + secrets.token_hex(4),
            "PARENT_BIZORG_ID": parent_bizorg_id,
            "BIZORG_CATLOG": bizorg_catlog or "2",
            "BIZORG_TYPE": bizorg_type or "职能部门",
        }
        ORGS.append(org)
    org["BIZORG_NAME"] = bizorg_name
    org["BIZORG_CATLOG"] = bizorg_catlog or "2"
    org["BIZORG_CODE"] = bizorg_code
    org["PARENT_BIZORG_ID"] = parent_bizorg_id
    org["BIZORG_TYPE"] = bizorg_type or org.get("BIZORG_TYPE") or "职能部门"
    org["SORT_NO"] = sort_no
    await _push(
        "syncBizOrganization",
        [{**org, "UPDATE_DATE": _now(), "IS_DELETED": "0"}],
    )
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/org/delete", response_class=HTMLResponse)
async def admin_org_delete(bizorg_id: str = Form("")):
    for o in list(ORGS):
        if o["BIZORG_ID"] == bizorg_id:
            ORGS.remove(o)
            await _push(
                "syncBizOrganization",
                [{
                    "BIZORG_ID": bizorg_id,
                    "UPDATE_DATE": _now(),
                    "IS_DELETED": "1",
                }],
            )
            break
    return RedirectResponse("/admin", status_code=303)


BIZ_SESSIONS = {}  # sid -> {"user": login_name, "mode": "password"|"sso", "at": ts}
BIZ_COOKIE_NAME = "biz_demo_session"


def _biz_current_session(request: Request) -> tuple[dict | None, str]:
    sid = request.cookies.get(BIZ_COOKIE_NAME, "")
    info = BIZ_SESSIONS.get(sid)
    if not info or time.time() - info.get("at", 0) > 7200:
        if sid:
            BIZ_SESSIONS.pop(sid, None)
        return None, ""
    u = USERS.get(info.get("user", ""))
    if not u or _is_inactive(u):
        BIZ_SESSIONS.pop(sid, None)
        return None, ""
    return u, str(info.get("mode") or "password")


def _render_biz_login_page(err: str = "") -> str:
    err_block = f'<div class="err" role="alert">{_esc(err)}</div>' if err else '<div class="err"></div>'
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>信通设备运行巡检门户 · 业务系统登录</title><style>
*{{box-sizing:border-box}}
body{{font:13.5px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0;
background:#F4F6F8;color:#182220}}
.card{{background:#FFFFFF;border:1px solid #DDE5E2;border-radius:12px;
box-shadow:0 2px 10px rgba(17,27,25,.05);padding:32px 36px;width:400px;max-width:calc(100vw - 32px)}}
.badge{{display:inline-block;padding:2px 8px;border-radius:6px;background:#EEF6F4;color:#006B5B;
font-size:12px;font-weight:600;margin-bottom:8px}}
h1{{font-size:18px;font-weight:600;margin:0;color:#111B19}}
p{{color:#687673;font-size:12.5px;margin:4px 0 18px}}
label{{display:block;font-size:12.5px;color:#485754;margin:12px 0 5px;font-weight:500}}
input{{width:100%;height:36px;padding:6px 11px;border:1px solid #CFD9D6;border-radius:7px;font:inherit;font-size:13px;background:#fff;color:#182220}}
input:focus{{outline:none;border-color:#006B5B;box-shadow:0 0 0 2px rgba(0,107,91,.12)}}
button{{width:100%;height:36px;margin-top:16px;background:#006B5B;color:#fff;font-weight:500;
border:0;border-radius:7px;font:inherit;font-size:13.5px;cursor:pointer}}
.err{{color:#C43228;font-size:12.5px;min-height:18px;margin-top:8px}}
</style></head><body><main class="card">
<div class="badge">内网业务系统独立认证</div>
<h1>信通设备运行巡检门户</h1>
<p>请输入业务系统专属账号与口令登录查看巡检运行通报</p>
<form method="post" action="/biz-demo/login">
<label for="biz-username">登录账号</label>
<input id="biz-username" name="username" type="text" placeholder="请输入业务系统账号" autocomplete="username" required>
<label for="biz-password">登录密码</label>
<input id="biz-password" name="password" type="password" placeholder="请输入业务系统密码" autocomplete="current-password" required>
{err_block}
<button type="submit">登录系统</button>
</form></main></body></html>"""


@app.get("/biz-demo/login", response_class=HTMLResponse)
async def biz_demo_login_get():
    return _render_biz_login_page()


@app.post("/biz-demo/login", response_class=HTMLResponse)
async def biz_demo_login_post(
    username: str = Form(""),
    login_name: str = Form(""),
    password: str = Form(""),
):
    acct = (username or login_name or "").strip()
    user = USERS.get(acct)
    if not user or not secrets.compare_digest(str(user.get("password") or ""), str(password or "")):
        return _render_biz_login_page("账号或密码错误")
    if _is_inactive(user):
        return _render_biz_login_page("当前业务账号已停用")
    sid = secrets.token_hex(16)
    BIZ_SESSIONS[sid] = {"user": acct, "mode": "password", "at": time.time()}
    resp = RedirectResponse("/biz-demo/home", status_code=302)
    resp.set_cookie(BIZ_COOKIE_NAME, sid, max_age=7200, httponly=True, samesite="lax", path="/biz-demo")
    return resp


@app.get("/biz-demo/sso")
async def biz_demo_sso_entry(request: Request):
    user, mode = _biz_current_session(request)
    if user and mode == "sso" and request.query_params.get("reauth") != "1":
        return RedirectResponse("/biz-demo/home", status_code=302)
    origin = f"{request.url.scheme}://{request.url.netloc}"
    cb_url = f"{origin}/biz-demo/sso/callback"
    qs = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": cb_url,
            "state": "biz",
        }
    )
    return RedirectResponse(f"/isc_sso/oauth2.0/authorize?{qs}", status_code=302)


@app.get("/biz-demo/sso/callback")
async def biz_demo_sso_callback(ticket: str = "", code: str = "", state: str = ""):
    tk = (ticket or code or "").strip()
    info = TICKETS.pop(tk, None)
    if not info or time.time() - info.get("at", 0) > 600:
        return RedirectResponse("/biz-demo/sso?reauth=1", status_code=302)
    login = info.get("user", "")
    user = USERS.get(login)
    if not user or _is_inactive(user):
        return HTMLResponse("<h3>账号无效或已停用</h3>", status_code=403)
    sid = secrets.token_hex(16)
    BIZ_SESSIONS[sid] = {"user": login, "mode": "sso", "at": time.time()}
    resp = RedirectResponse("/biz-demo/home", status_code=302)
    resp.set_cookie(BIZ_COOKIE_NAME, sid, max_age=7200, httponly=True, samesite="lax", path="/biz-demo")
    return resp


@app.get("/biz-demo/home", response_class=HTMLResponse)
async def biz_demo_home(request: Request):
    user, mode = _biz_current_session(request)
    if not user:
        return RedirectResponse("/biz-demo/login", status_code=302)
    heading = (
        "单点登录成功 · 信通设备运行巡检门户"
        if mode == "sso"
        else "独立登录成功 · 信通设备运行巡检门户"
    )
    mode_label = "统一认证（ISC_SSO）单点登录" if mode == "sso" else "业务系统独立账号认证"
    real_name = _esc(user.get("REAL_NAME") or user["LOGIN_NAME"])
    login_name = _esc(user["LOGIN_NAME"])
    employ_no = _esc(user.get("EMPLOY_NO") or "未配置")
    pos_name = _esc(user.get("POSITION_NAME") or "专责")
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>{heading}</title><style>
*{{box-sizing:border-box}}
body{{font:14px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
max-width:920px;margin:28px auto;padding:0 24px 40px;background:#F7F9F8;color:#182220}}
header{{background:#FFFFFF;border:1px solid #DCE5E2;border-radius:12px;padding:20px 24px;margin-bottom:16px;
display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}}
h1{{font-size:19px;font-weight:600;margin:0 0 4px;color:#0E4E44}}
h2{{font-size:15.5px;font-weight:600;margin:0 0 10px;color:#111B19}}
.meta{{font-size:13px;color:#52615E}}
.panel{{background:#FFFFFF;border:1px solid #DCE5E2;border-radius:12px;padding:20px 24px;margin-bottom:16px}}
ul{{margin:8px 0 0;padding-left:20px}}
li{{margin-bottom:8px}}
a.logout{{color:#006B5B;text-decoration:none;font-size:13px;font-weight:500}}
</style></head><body>
<header>
  <div>
    <h1>{heading}</h1>
    <div class="meta">当前实名员工：{real_name}（账号：{login_name} · 工号：{employ_no} · 岗位：{pos_name}） · 认证方式：{mode_label}</div>
  </div>
  <a class="logout" href="/biz-demo/logout">退出业务门户</a>
</header>
<main>
  <section class="panel" aria-label="迎峰度冬通信光缆巡检运行通报">
    <h2>迎峰度冬通信光缆巡检运行通报</h2>
    <p>信通调度中心已完成本期骨干传输网、核心机房电源与应急通信通道例行巡检，整体运行平稳。</p>
    <ul>
      <li>【骨干光缆】500kV 渝北—长寿 OPGW 通信光缆双路由纤芯衰耗正常，通道可用率保持 99.98%。</li>
      <li>【核心机房】凤凰座数据中心 A/B 双路高频开关电源与蓄电池组切换试验合格，室温 22.4℃。</li>
      <li>【缺陷闭环】本周发现配网汇聚节点光模块轻微告警 2 处，已由通信运维一班现场更换消缺完毕。</li>
      <li>【值班保障】迎峰度冬二级保电时段实行 7×24 小时双岗联合值守，每日 16:00 前报送日巡检简报。</li>
    </ul>
  </section>
</main></body></html>"""


@app.get("/biz-demo/logout")
async def biz_demo_logout(request: Request):
    sid = request.cookies.get(BIZ_COOKIE_NAME, "")
    if sid:
        BIZ_SESSIONS.pop(sid, None)
    resp = RedirectResponse("/biz-demo/login", status_code=302)
    resp.delete_cookie(BIZ_COOKIE_NAME, path="/biz-demo")
    return resp


@app.get("/")
async def root_redirect():
    target = (os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().rstrip("/")
    return RedirectResponse(f"{target}/hub/login" if target else "/admin", status_code=302)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "users": len(USERS), "orgs": len(ORGS)}


# ============================================================================
# Apereo CAS 3.0 + 重庆 ISC SM2/SM3 高保真模拟端点（支撑 cas_sso 与 cas_direct 联调）
# ============================================================================

CAS_TICKETS: dict[str, dict] = {}
CAS_TGTS: dict[str, str] = {}
_MOCK_SM2_PRIV: int | None = None
_MOCK_SM2_PUB: str = ""


def _load_sm_crypto():
    """加载同仓 deploy/hub/sm_crypto.py（纯标准库，供本地与单测做真 SM2/SM3 验密）。"""
    import importlib.util
    from pathlib import Path

    for cand in (
        Path(__file__).resolve().parent / "sm_crypto.py",
        Path(__file__).resolve().parents[1] / "hub" / "sm_crypto.py",
    ):
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("_mock_isc_sm_crypto", cand)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    return None


_SM_CRYPTO = _load_sm_crypto()
if _SM_CRYPTO is not None:
    _MOCK_SM2_PRIV, _MOCK_SM2_PUB = _SM_CRYPTO.sm2_generate_keypair()


def _cas_service_allowed(service: str) -> bool:
    svc = str(service or "").strip()
    if not svc:
        return True
    raw_wl = (os.environ.get("ISC_MOCK_CAS_WHITELIST") or "").strip()
    if not raw_wl:
        return svc.startswith("http://") or svc.startswith("https://")
    prefixes = [p.strip() for p in raw_wl.split(",") if p.strip()]
    return any(svc.startswith(p) for p in prefixes)


def _cas_risk_code_for(username: str) -> str:
    raw = (os.environ.get("ISC_MOCK_RISK_USERS") or "").strip()
    if not raw:
        return ""
    try:
        mapping = json.loads(raw)
        if isinstance(mapping, dict):
            return str(mapping.get(username) or "").strip()
    except ValueError:
        pass
    return ""


def _unwrap_maybe_sm2(value: str) -> str:
    raw = str(value or "")
    if _SM_CRYPTO is not None and _MOCK_SM2_PRIV is not None and len(raw) >= 160:
        try:
            return _SM_CRYPTO.unwrap_isc_field(_MOCK_SM2_PRIV, raw)
        except Exception:
            pass
    return raw


def _issue_cas_ticket(login_name: str, service: str, ip: str = "127.0.0.1") -> str:
    ticket = "ST-" + secrets.token_hex(16)
    CAS_TICKETS[ticket] = {
        "user": login_name,
        "service": service,
        "at": time.time(),
        "ip": ip,
    }
    return ticket


def _cas_login_html(service: str, err: str = "", *, force_captcha: bool = False) -> str:
    svc_esc = _esc(service)
    err_esc = _esc(err)
    captcha_html = '<input id="picture_code" name="picture_code">' if force_captcha else ""
    # 与真实重庆 ISC 登录页 aostaritEncrypt options 同构；本 mock 用内建 SM2 密钥对可回读明文，
    # 故取国密分支（isIE8=false, smPass=true）。真实 RSA 分支（isIE8=true）由 rsa_isc 与 ADR 实测背书。
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>ISC CAS 3.0 模拟登录</title>
<script>var options = {{ encryptKey: "{_esc(_MOCK_SM2_PUB)}", smPass: true, isIE8: false }};</script>
</head><body>
<form method="post" action="/isc_sso/login?service={urllib.parse.quote(service, safe='')}">
  <input type="hidden" name="appId" value="mock-isc-cas-app">
  <input type="hidden" name="authMode" id="apAuthMode" value="ACCOUNT_PASSWORD">
  <input type="hidden" name="captchaPattern" value="embed">
  <input type="hidden" name="execution" value="e1s1">
  <input type="hidden" id="theRedirectUri" value="{svc_esc}">
  <input name="username" placeholder="ISC 域账号" required>
  <input name="password" type="password" placeholder="登录口令" required>
  {captcha_html}
  <div class="err">{err_esc}</div>
  <button type="submit">登 录</button>
</form></body></html>"""


@app.get("/isc_sso/login", response_class=HTMLResponse)
async def cas_login_get(service: str = "", captcha: str = ""):
    if service and not _cas_service_allowed(service):
        return HTMLResponse("未认证授权的服务", status_code=500)
    force_cap = captcha == "1" or os.environ.get("ISC_MOCK_FORCE_CAPTCHA") == "1"
    return HTMLResponse(_cas_login_html(service, force_captcha=force_cap), status_code=200)


@app.post("/isc_sso/login", response_class=HTMLResponse)
async def cas_login_post(request: Request, service: str = ""):
    if service and not _cas_service_allowed(service):
        return HTMLResponse("未认证授权的服务", status_code=500)
    form = await request.form()
    auth_mode = str(form.get("authMode") or "").strip()
    direct = auth_mode == "ACCOUNT_PASSWORD"
    if direct:
        if not request.headers.get("origin"):
            return HTMLResponse("Invalid CORS request", status_code=403)
        rt = str(form.get("requestTime") or "")
        nc = str(form.get("nonce") or "")
        sg = str(form.get("sign") or "")
        if _SM_CRYPTO is not None and not _SM_CRYPTO.verify_anti_replay(rt, nc, sg):
            return HTMLResponse(_cas_login_html(service, "防重放校验失败"), status_code=200)

    raw_user = str(form.get("username") or form.get("login_name") or "")
    if direct:
        raw_user = _unwrap_maybe_sm2(raw_user.strip())
    login_name = urllib.parse.unquote(raw_user).strip()
    raw_pwd = str(form.get("password") or "")
    plain_pwd = _unwrap_maybe_sm2(raw_pwd) if direct else raw_pwd

    if direct:
        risk = _cas_risk_code_for(login_name)
        if risk:
            return HTMLResponse(f"风控拦截 {risk}", status_code=200)

    user = USERS.get(login_name)
    if not user or not secrets.compare_digest(str(user.get("password") or ""), str(plain_pwd)):
        return HTMLResponse(_cas_login_html(service, "账号或口令错误"), status_code=200)
    if _is_inactive(user):
        return HTMLResponse(_cas_login_html(service, "账号已停用"), status_code=200)

    ip = request.client.host if request.client else "127.0.0.1"
    ticket = _issue_cas_ticket(login_name, service, ip)
    sep = "&" if "?" in service else "?"
    resp = RedirectResponse(f"{service}{sep}ticket={ticket}", status_code=302)
    resp.set_cookie("TGC", "TGT-mock-" + secrets.token_hex(8), path="/isc_sso", httponly=True)
    return resp


@app.get("/isc_sso/p3/serviceValidate")
@app.get("/isc_sso/serviceValidate")
async def cas_service_validate(ticket: str = "", service: str = "", format: str = "XML"):
    if service and not _cas_service_allowed(service):
        return Response("未认证授权的服务", status_code=500, media_type="text/plain; charset=utf-8")
    t = CAS_TICKETS.pop(ticket, None)
    if not t or time.time() - t["at"] > 300 or (service and t["service"] != service):
        xml = (
            '<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
            '<cas:authenticationFailure code="INVALID_TICKET">票据无效或与 service 不匹配</cas:authenticationFailure>'
            "</cas:serviceResponse>"
        )
        return Response(xml, media_type="application/xml; charset=utf-8", status_code=200)
    user = USERS.get(t["user"])
    if not user or _is_inactive(user):
        xml = (
            '<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
            '<cas:authenticationFailure code="ACCOUNT_DISABLED">账号已停用</cas:authenticationFailure>'
            "</cas:serviceResponse>"
        )
        return Response(xml, media_type="application/xml; charset=utf-8", status_code=200)
    # 仿真重庆真 ISC：<cas:user> 为 URL 编码 JSON 且包含待强制脱敏的 passWord 字段
    profile_obj = {
        "iscAdCode": user["LOGIN_NAME"],
        "iscUserSourceId": user["LOGIN_NAME"],
        "iscUserId": user["USER_ID"],
        "name": user.get("REAL_NAME", ""),
        "baseOrgId": user.get("BASE_ORG_ID") or _primary_org(user),
        "provinceId": PROVINCE_ID,
        "logintime": str(int(t["at"] * 1000)),
        "ip": t.get("ip", "127.0.0.1"),
        "employNo": user.get("EMPLOY_NO", ""),
        "email": user.get("EMAIL", ""),
        "passWord": "MOCK_SENSITIVE_DIGEST_MUST_BE_SCRUBBED",
    }
    encoded_prof = urllib.parse.quote(json.dumps(profile_obj, ensure_ascii=False), safe="")
    xml = (
        '<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
        "<cas:authenticationSuccess>"
        f"<cas:user>{encoded_prof}</cas:user>"
        "</cas:authenticationSuccess>"
        "</cas:serviceResponse>"
    )
    return Response(xml, media_type="application/xml; charset=utf-8", status_code=200)


@app.post("/isc_sso/v1/tickets")
async def cas_rest_create_tgt(request: Request):
    form = await request.form()
    uname = str(form.get("username") or "").strip()
    pwd = str(form.get("password") or "")
    user = USERS.get(uname)
    if not user or not secrets.compare_digest(str(user.get("password") or ""), pwd) or _is_inactive(user):
        return Response("凭证有误", status_code=400)
    tgt = "TGT-" + secrets.token_hex(12)
    CAS_TGTS[tgt] = uname
    return Response(
        content=tgt,
        status_code=201,
        headers={"Location": f"/isc_sso/v1/tickets/{tgt}"},
    )


@app.post("/isc_sso/v1/tickets/{tgt}")
async def cas_rest_issue_st(tgt: str, request: Request):
    uname = CAS_TGTS.get(tgt)
    if not uname:
        return Response("无效 TGT", status_code=404)
    form = await request.form()
    service = str(form.get("service") or "").strip()
    if service and not _cas_service_allowed(service):
        return Response("未认证授权的服务", status_code=500)
    st = _issue_cas_ticket(uname, service, request.client.host if request.client else "127.0.0.1")
    return Response(st, status_code=200, media_type="text/plain; charset=utf-8")
