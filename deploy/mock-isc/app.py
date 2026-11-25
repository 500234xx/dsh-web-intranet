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
import html
import json
import os
import secrets
import time
import urllib.parse

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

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
            # 纯管理员账号（平台管理员 + 督办场景管理员，不默认兼业务角色）
            "USER_ID": "u-dengjl4430", "LOGIN_NAME": "dengjl4430", "REAL_NAME": "邓家林",
            "USER_STATUS": "1", "BIZORG_ID": ["o12", "o2"], "BASE_ORG_ID": "o12",
            "POSITION_CODE": "P1001", "POSITION_NAME": "平台系统管理员",
            "DUTY": "管理员", "EMPLOY_NO": "SG4430", "EMAIL": "dengjl4430@cqxt.sgcc.local",
            "password": "wsad8246",
        },
        {
            # 信息通信分公司主要负责人（兼职多组织示例 0..n）
            "USER_ID": "u-zhangwg", "LOGIN_NAME": "zhangwg", "REAL_NAME": "张伟国",
            "USER_STATUS": "1", "BIZORG_ID": ["o1", "o2"], "BASE_ORG_ID": "o1",
            "POSITION_CODE": "P1002", "POSITION_NAME": "信息通信分公司总经理",
            "DUTY": "总经理", "EMPLOY_NO": "CQ10001", "EMAIL": "zhangwg@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            # 综合管理部督办专责（发起立项/AI导入/月报管控）
            "USER_ID": "u-lim", "LOGIN_NAME": "lim", "REAL_NAME": "李明",
            "USER_STATUS": "1", "BIZORG_ID": "o2", "BASE_ORG_ID": "o2",
            "POSITION_CODE": "P1003", "POSITION_NAME": "综合管理部督办专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10002", "EMAIL": "lim@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-daic", "LOGIN_NAME": "daic", "REAL_NAME": "戴川",
            "USER_STATUS": "1", "BIZORG_ID": "o2", "BASE_ORG_ID": "o2",
            "POSITION_CODE": "P1004", "POSITION_NAME": "综合管理部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10003", "EMAIL": "daic@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-liuy", "LOGIN_NAME": "liuy", "REAL_NAME": "刘雅静",
            "USER_STATUS": "1", "BIZORG_ID": "o3", "BASE_ORG_ID": "o3",
            "POSITION_CODE": "P1005", "POSITION_NAME": "技术发展部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10004", "EMAIL": "liuy@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-maj", "LOGIN_NAME": "maj", "REAL_NAME": "马骏",
            "USER_STATUS": "1", "BIZORG_ID": "o3", "BASE_ORG_ID": "o3",
            "POSITION_CODE": "P1006", "POSITION_NAME": "技术发展部计划专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10005", "EMAIL": "maj@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-zhaop", "LOGIN_NAME": "zhaop", "REAL_NAME": "赵鹏",
            "USER_STATUS": "1", "BIZORG_ID": "o4", "BASE_ORG_ID": "o4",
            "POSITION_CODE": "P1007", "POSITION_NAME": "安全监察部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10006", "EMAIL": "zhaop@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-xielj", "LOGIN_NAME": "xielj", "REAL_NAME": "谢丽君",
            "USER_STATUS": "1", "BIZORG_ID": "o5", "BASE_ORG_ID": "o5",
            "POSITION_CODE": "P1008", "POSITION_NAME": "党委党建部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10007", "EMAIL": "xielj@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-dengll", "LOGIN_NAME": "dengll", "REAL_NAME": "邓玲玲",
            "USER_STATUS": "1", "BIZORG_ID": "o5", "BASE_ORG_ID": "o5",
            "POSITION_CODE": "P1009", "POSITION_NAME": "党委党建部专责",
            "DUTY": "专责", "EMPLOY_NO": "CQ10008", "EMAIL": "dengll@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-chenmh", "LOGIN_NAME": "chenmh", "REAL_NAME": "陈明辉",
            "USER_STATUS": "1", "BIZORG_ID": "o6", "BASE_ORG_ID": "o6",
            "POSITION_CODE": "P1010", "POSITION_NAME": "财务资产部主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10009", "EMAIL": "chenmh@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-xuf", "LOGIN_NAME": "xuf", "REAL_NAME": "徐帆",
            "USER_STATUS": "1", "BIZORG_ID": "o6", "BASE_ORG_ID": "o6",
            "POSITION_CODE": "P1011", "POSITION_NAME": "财务预算主管",
            "DUTY": "主管", "EMPLOY_NO": "CQ10010", "EMAIL": "xuf@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-zhout", "LOGIN_NAME": "zhout", "REAL_NAME": "周涛",
            "USER_STATUS": "1", "BIZORG_ID": "o7", "BASE_ORG_ID": "o7",
            "POSITION_CODE": "P1012", "POSITION_NAME": "调控中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10011", "EMAIL": "zhout@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-pengyz", "LOGIN_NAME": "pengyz", "REAL_NAME": "彭远志",
            "USER_STATUS": "1", "BIZORG_ID": "o8", "BASE_ORG_ID": "o8",
            "POSITION_CODE": "P1013", "POSITION_NAME": "数字业务服务中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10012", "EMAIL": "pengyz@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-wangss", "LOGIN_NAME": "wangss", "REAL_NAME": "王思思",
            "USER_STATUS": "1", "BIZORG_ID": "o9", "BASE_ORG_ID": "o9",
            "POSITION_CODE": "P1014", "POSITION_NAME": "数字平台架构中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10013", "EMAIL": "wangss@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-zhengj", "LOGIN_NAME": "zhengj", "REAL_NAME": "郑建国",
            "USER_STATUS": "1", "BIZORG_ID": "o12", "BASE_ORG_ID": "o12",
            "POSITION_CODE": "P1015", "POSITION_NAME": "信息运维班班长",
            "DUTY": "班长", "EMPLOY_NO": "CQ10014", "EMAIL": "zhengj@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-liumc", "LOGIN_NAME": "liumc", "REAL_NAME": "刘明川",
            "USER_STATUS": "1", "BIZORG_ID": "o10", "BASE_ORG_ID": "o10",
            "POSITION_CODE": "P1016", "POSITION_NAME": "数据资产运营中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10015", "EMAIL": "liumc@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-wux", "LOGIN_NAME": "wux", "REAL_NAME": "吴霞",
            "USER_STATUS": "1", "BIZORG_ID": "o11", "BASE_ORG_ID": "o11",
            "POSITION_CODE": "P1017", "POSITION_NAME": "通信建设运维中心主任",
            "DUTY": "主任", "EMPLOY_NO": "CQ10016", "EMAIL": "wux@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-huy", "LOGIN_NAME": "huy", "REAL_NAME": "胡晓燕",
            "USER_STATUS": "1", "BIZORG_ID": "o13", "BASE_ORG_ID": "o13",
            "POSITION_CODE": "P1018", "POSITION_NAME": "通信运维一班班长",
            "DUTY": "班长", "EMPLOY_NO": "CQ10017", "EMAIL": "huy@cqxt.sgcc.local",
            "password": "Demo@2026",
        },
        # --- 星河供电公司人员 ---
        {
            "USER_ID": "u-linf", "LOGIN_NAME": "linf", "REAL_NAME": "林峰",
            "USER_STATUS": "1", "BIZORG_ID": "o21", "BASE_ORG_ID": "o21",
            "POSITION_CODE": "P2001", "POSITION_NAME": "综合管理部主任",
            "DUTY": "主任", "EMPLOY_NO": "XH20001", "EMAIL": "linf@xh.sgcc.local",
            "password": "Demo@2026",
        },
        {
            "USER_ID": "u-zhoum", "LOGIN_NAME": "zhoum", "REAL_NAME": "周敏",
            "USER_STATUS": "1", "BIZORG_ID": "o22", "BASE_ORG_ID": "o22",
            "POSITION_CODE": "P2002", "POSITION_NAME": "运检主管",
            "DUTY": "主管", "EMPLOY_NO": "XH20002", "EMAIL": "zhoum@xh.sgcc.local",
            "password": "Demo@2026",
        },
    ],
}

_data = json.loads(os.environ.get("ISC_MOCK_DATA") or "null") or SEED
USERS = {u["LOGIN_NAME"]: u for u in _data["users"]}
ORGS = _data["orgs"]

TICKETS = {}
TOKENS = {}  # token -> {"user": login, "at": ts, "ip": ip}

app = FastAPI()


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


@app.middleware("http")
async def _admin_gate(request: Request, call_next):
    key = os.environ.get("DSH_MOCK_ISC_ADMIN_KEY", "")
    if key and request.url.path.startswith("/admin"):
        ok = (
            request.cookies.get("mock_isc_admin") == key
            or request.query_params.get("key", "") == key
        )
        if not ok:
            return HTMLResponse(
                "<h3>管理页已上锁（公网试用期间）</h3>"
                "<p>需要维护名录请联系管理员，或在链接后加 ?key=钥匙。</p>",
                status_code=403,
            )
        resp = await call_next(request)
        if (
            request.query_params.get("key", "") == key
            and request.cookies.get("mock_isc_admin") != key
        ):
            resp.set_cookie("mock_isc_admin", key, httponly=True)
        return resp
    return await call_next(request)


LOGIN_PAGE = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>统一权限平台登录 · 信通千问</title><style>
*{box-sizing:border-box}
body{font:13.5px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0;
background:#F7F8FA;color:#182220}
.card{background:#FFFFFF;border:1px solid #E5EBE9;border-radius:12px;
box-shadow:0 2px 10px rgba(17,27,25,.04);padding:34px 36px;width:380px;max-width:calc(100vw - 32px)}
.logo{display:flex;align-items:center;gap:9px;margin-bottom:4px}
.mark{width:26px;height:26px;border-radius:6px;background:#006B5B;color:#fff;
display:flex;align-items:center;justify-content:center;font-weight:600;font-size:11.5px;letter-spacing:.3px}
h1{font-size:17px;font-weight:600;margin:0;color:#111B19}
p{color:#687673;font-size:12.5px;margin:4px 0 20px}
label{display:block;font-size:12px;color:#52615E;margin:12px 0 5px;font-weight:500}
input{width:100%;height:36px;padding:6px 11px;border:1px solid #D5DFDC;border-radius:7px;font:inherit;font-size:13px;background:#fff;color:#182220;transition:border-color .12s,box-shadow .12s}
input:focus{outline:none;border-color:#006B5B;box-shadow:0 0 0 2.5px rgba(0,107,91,.11)}
button{width:100%;height:36px;margin-top:16px;background:#006B5B;color:#fff;font-weight:500;
border:0;border-radius:7px;font:inherit;font-size:13.5px;cursor:pointer;transition:background .12s}
button:hover{background:#005447}
.err{color:#C43228;font-size:12.5px;min-height:18px;margin-top:8px}
.tag{display:inline-block;background:#EEF6F4;color:#006B5B;border:1px solid #CFE4DF;
border-radius:5px;font-size:11px;font-weight:500;padding:1px 6px;margin-left:6px;vertical-align:middle}
</style></head><body><div class="card">
<div class="logo"><div class="mark">ISC</div><h1>统一权限认证<span class="tag">联调环境</span></h1></div>
<p>信通千问 · ISC_SSO OAuth2.0 单点身份登录</p>
<form method="post" action="/isc_sso/oauth2.0/authorize">
<input type="hidden" name="client_id" value="__CID__">
<input type="hidden" name="redirect_uri" value="__URI__">
<input type="hidden" name="state" value="__STATE__">
<label>登录账号</label>
<input name="login_name" placeholder="例如 dengjl4430 / zhangwg / lim / huy" autofocus required>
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
    if not user or user.get("password") != password:
        return _page(client_id, redirect_uri, state, "账号或口令错误")
    if _is_inactive(user):
        return _page(client_id, redirect_uri, state, "账号已停用")
    ip = request.client.host if request.client else "127.0.0.1"
    ticket = _issue_ticket(login_name, redirect_uri, ip)
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(
        f"{redirect_uri}{sep}ticket={ticket}&state={urllib.parse.quote(state, safe='')}",
        status_code=302,
    )


@app.post("/isc_sso/oauth2.0/accessToken")
async def access_token(request: Request):
    form = await request.form()
    ticket = form.get("code", "")
    if form.get("client_id") != CLIENT_ID:
        return JSONResponse({"error": "invalid_client"}, status_code=401)
    provided_secret = form.get("client_secret")
    if CLIENT_SECRET and provided_secret is not None and provided_secret != "" and provided_secret != CLIENT_SECRET:
        return JSONResponse({"error": "invalid_secret"}, status_code=401)
    t = TICKETS.pop(ticket, None)
    if not t or time.time() - t["at"] > 600:
        return JSONResponse({"error": "invalid_ticket"}, status_code=400)
    token = "at-" + secrets.token_hex(24)
    TOKENS[token] = {
        "user": t["user"],
        "at": int(time.time() * 1000),
        "ip": t.get("ip", "127.0.0.1"),
    }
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
    # 完整对齐国网 OAuth2 手册全部 9 个返回字段
    return {
        "iscUserId": user["USER_ID"],
        "scop": "0",
        "provinceId": PROVINCE_ID,
        "iscUserSourceId": user["LOGIN_NAME"],
        "iscAdCode": user["LOGIN_NAME"],
        "logintime": str(info.get("at", int(time.time() * 1000))) if isinstance(info, dict) else str(int(time.time() * 1000)),
        "name": user.get("REAL_NAME", ""),
        "ip": info.get("ip", "127.0.0.1") if isinstance(info, dict) else "127.0.0.1",
        "baseOrgId": user.get("BASE_ORG_ID") or _primary_org(user),
    }


@app.get("/isc_sso/logout", response_class=HTMLResponse)
async def logout(redirect_uri: str = "", iscUserId: str = ""):
    if iscUserId:
        for tok, info in list(TOKENS.items()):
            login = info["user"] if isinstance(info, dict) else info
            u = USERS.get(login)
            if u and u.get("USER_ID") == iscUserId:
                TOKENS.pop(tok, None)
    if redirect_uri and (redirect_uri.startswith("/") or redirect_uri.startswith(("http://127.0.0.1", "http://localhost"))):
        return RedirectResponse(redirect_uri)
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
            # 手册用户扩展属性 BASE_ORG_ID 经 <EXTENDS> 传递
            if u.get("BASE_ORG_ID"):
                fields.append(
                    "<EXTENDS><KEY>BASE_ORG_ID</KEY>"
                    f"<VALUE>{_xml_esc(u['BASE_ORG_ID'])}</VALUE></EXTENDS>"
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


@app.on_event("startup")
async def _startup():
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
<input name="password" type="text" placeholder="口令" style="width:110px" value="Demo@2026">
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
    login_name: str = Form(""),
    real_name: str = Form(""),
    employ_no: str = Form(""),
    position_name: str = Form(""),
    duty: str = Form(""),
    bizorg_id: str = Form(""),
    extra_bizorg_id: str = Form(""),
    password: str = Form(""),
):
    user = USERS.get(login_name) or {
        "USER_ID": "u-" + secrets.token_hex(4),
        "LOGIN_NAME": login_name,
    }
    orgs_val = [x for x in (bizorg_id, extra_bizorg_id) if x]
    if len(orgs_val) == 1:
        orgs_field = orgs_val[0]
    elif len(orgs_val) > 1:
        orgs_field = list(dict.fromkeys(orgs_val))
    else:
        orgs_field = ""
    user.update({
        "REAL_NAME": real_name,
        "USER_STATUS": user.get("USER_STATUS") or "1",
        "BIZORG_ID": orgs_field,
        "BASE_ORG_ID": bizorg_id,
        "EMPLOY_NO": employ_no,
        "POSITION_NAME": position_name,
        "DUTY": duty,
        "password": password or "Demo@2026",
    })
    USERS[login_name] = user
    await _push(
        "syncUser",
        [
            {k: v for k, v in user.items() if k != "password"}
            | {"UPDATE_DATE": _now(), "IS_DELETED": "0"}
        ],
    )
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


@app.get("/healthz")
async def healthz():
    return {"ok": True, "users": len(USERS), "orgs": len(ORGS)}
