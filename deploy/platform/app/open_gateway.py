"""统一开放公共能力网关（Open Capability Gateway，/api/open/v1/*）。

复用底座既有身份名录、模型网关、自动化唤醒与无状态公共服务容器池（doc-service / vision / speech），
向三类调用方（Web 个人容器、外部业务后端/脚本、员工本地 PC 智能体）同时提供：
  1. 标准 REST 接口：/api/open/v1/<service_id>/<action>
  2. 按能力域拆分的独立 Streamable-HTTP MCP：POST /api/open/v1/<service_id>/mcp
  3. 按需多域组合 Streamable-HTTP MCP：POST /api/open/v1/mcp?services=doc,idp
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hmac
import ipaddress
import json
import os
import re
import time
from collections.abc import Callable
from typing import Any
import urllib.parse

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
import httpx

from app.foundation import (
    AutomationKeyStore,
    ConfigStore,
    RoleStore,
    ServiceStore,
    directory_snapshot,
)

SERVICE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
FORBIDDEN_UPSTREAM_PORTS = {5432, 15432, 8081, 18081}
FORBIDDEN_UPSTREAM_HOSTS = {"hub", "platform-db", "litellm-db", "platform"}


async def dispatch_mcp_jsonrpc(
    request: Request,
    *,
    server_name: str,
    server_version: str = "2.0.0",
    tools: list[dict],
    call_handler: Callable[[str, dict], Any],
):
    """全仓共享 Streamable-HTTP MCP JSON-RPC 2.0 协议分发器（供 /mcp 与 /api/open/v1/*/mcp 共用）。"""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    method = str(body.get("method") or "")
    mid = body.get("id")

    def _result(res: Any) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "result": res}

    def _error(code: int, msg: str) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}

    if method == "initialize":
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        return _result(
            {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": server_name, "version": server_version},
            }
        )
    if method == "ping":
        return _result({})
    if method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "tools/list":
        return _result({"tools": tools})
    if method == "tools/call":
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        tool_name = str(params.get("name") or "").strip()
        raw_args = params.get("arguments")
        args = raw_args if isinstance(raw_args, dict) else {}
        known_names = {t["name"] for t in tools}
        if tool_name not in known_names:
            return _error(-32601, f"unknown tool: {tool_name}")
        try:
            outcome = call_handler(tool_name, args)
            if asyncio.iscoroutine(outcome):
                outcome = await outcome
        except Exception as exc:
            return _result(
                {
                    "content": [{"type": "text", "text": f"工具执行失败：{exc}"}],
                    "isError": True,
                }
            )
        return _result(outcome)
    return _error(-32601, f"method not found: {method}")


def validate_upstream_service_url(raw_url: str) -> str:
    """校验公共能力后端节点 URL，拦截宿主机回环、云元数据与核心控制面敏感端口防 SSRF。"""
    u_str = str(raw_url or "").strip().rstrip("/")
    if not u_str:
        raise ValueError("后端节点 URL 不能为空")
    parsed = urllib.parse.urlparse(u_str)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"非法的后端节点 URL：{raw_url}")
    host = parsed.hostname.strip().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if host in ("localhost", "0.0.0.0") or host in FORBIDDEN_UPSTREAM_HOSTS:
        raise ValueError(f"安全限制：禁止将平台控制面或本机回环作为公共能力上游（{host}）")
    if port in FORBIDDEN_UPSTREAM_PORTS:
        raise ValueError(f"安全限制：禁止指向受保护的内部管理或数据库端口（:{port}）")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"安全限制：禁止指向回环或链路本地元数据网段（{host}）")
    except ValueError as exc:
        if "安全限制" in str(exc):
            raise
    return u_str


class UpstreamNodePool:
    """无状态公共服务多节点池负载均衡器（least-inflight 最少在途请求优先 + 故障自动摘除转移）。"""

    def __init__(self, cooldown_sec: float = 15.0):
        self.cooldown_sec = cooldown_sec
        self._inflight: dict[str, int] = {}
        self._unhealthy_until: dict[str, float] = {}

    def order_candidates(self, urls: list[str]) -> list[str]:
        clean = [u.strip().rstrip("/") for u in urls if u and u.strip()]
        if not clean:
            return []
        now = time.monotonic()
        healthy = [u for u in clean if self._unhealthy_until.get(u, 0.0) <= now]
        degraded = [u for u in clean if self._unhealthy_until.get(u, 0.0) > now]
        healthy.sort(key=lambda u: self._inflight.get(u, 0))
        degraded.sort(key=lambda u: self._inflight.get(u, 0))
        return healthy + degraded

    def acquire(self, url: str) -> None:
        self._inflight[url] = self._inflight.get(url, 0) + 1

    def release(self, url: str, *, failed: bool = False) -> None:
        cur = self._inflight.get(url, 0)
        if cur <= 1:
            self._inflight.pop(url, None)
        else:
            self._inflight[url] = cur - 1
        if failed:
            self._unhealthy_until[url] = time.monotonic() + self.cooldown_sec
        else:
            self._unhealthy_until.pop(url, None)

    def inflight_of(self, url: str) -> int:
        return self._inflight.get(url.rstrip("/"), 0)


DOC_MCP_TOOLS: list[dict] = [
    {
        "name": "doc_convert",
        "description": "使用平台无状态公共文档服务将旧版 .doc/.xls/.ppt 或 Office/PDF 转换为 pdf/docx/xlsx/pptx 或逐页高清 PNG（png_pages）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "源文件名（含后缀，如 report.doc）"},
                "content_base64": {"type": "string", "description": "源文件字节的 Base64 编码"},
                "target_format": {
                    "type": "string",
                    "enum": ["pdf", "docx", "xlsx", "pptx", "png_pages"],
                    "description": "目标格式",
                },
                "dpi": {"type": "integer", "description": "png_pages 渲染分辨率（72~300，默认 150）"},
                "pages": {"type": "string", "description": "可选页码范围，如 '1-3'"},
            },
            "required": ["filename", "content_base64", "target_format"],
        },
    },
    {
        "name": "doc_extract",
        "description": "提取 .doc/.docx/.xls/.xlsx/.ppt/.pptx/.pdf/.csv/.html 文档的结构化 Markdown 正文、表格 JSON 与章节分块",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "源文件名（含后缀）"},
                "content_base64": {"type": "string", "description": "源文件字节的 Base64 编码"},
                "include_chunks": {"type": "boolean", "description": "是否同时返回分块数组"},
            },
            "required": ["filename", "content_base64"],
        },
    },
    {
        "name": "doc_archive_list",
        "description": "列出 .rar（含 RAR4/RAR5）、.7z 或 .zip 归档包内的文件成员清单",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "归档包文件名（如 archive.rar）"},
                "content_base64": {"type": "string", "description": "归档包 Base64 内容"},
            },
            "required": ["filename", "content_base64"],
        },
    },
    {
        "name": "doc_archive_extract",
        "description": "从 .rar / .7z / .zip 归档包中安全提取单个成员文件（返回 Base64）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "归档包文件名"},
                "content_base64": {"type": "string", "description": "归档包 Base64 内容"},
                "member": {"type": "string", "description": "待提取成员相对路径"},
            },
            "required": ["filename", "content_base64", "member"],
        },
    },
]

IDP_MCP_TOOLS: list[dict] = [
    {
        "name": "idp_list_orgs",
        "description": "查询平台同步的四级组织机构名录（支持关键词过滤）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "可选组织名称过滤词"},
            },
        },
    },
    {
        "name": "idp_search_users",
        "description": "按姓名、账号或所属组织查询实名成员名录",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "姓名、账号或部门关键词"},
                "limit": {"type": "integer", "description": "返回条数上限（默认 50，最大 200）"},
            },
        },
    },
]

LLM_MCP_TOOLS: list[dict] = [
    {
        "name": "llm_list_models",
        "description": "查询平台唯一逻辑模型网关（LiteLLM）当前生效的主备逻辑模型与接入端点",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

AUTOMATION_MCP_TOOLS: list[dict] = [
    {
        "name": "automation_trigger",
        "description": "按员工账号冷态唤醒个人工作台容器并投递自动化任务，或传 session_id 恢复已有自动化会话",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string", "description": "目标员工账号"},
                "prompt": {"type": "string", "description": "任务指令"},
                "preset_id": {"type": "string", "description": "可选数字员工标识"},
                "session_id": {"type": "string", "description": "可选恢复续跑会话 ID"},
                "wait": {"type": "boolean", "description": "是否同步等待执行结果"},
                "timeout_sec": {"type": "integer", "description": "超时秒数（15~600）"},
            },
            "required": ["username"],
        },
    },
]

VISION_MCP_TOOLS: list[dict] = [
    {
        "name": "vision_ocr",
        "description": "调用平台视觉 OCR 公共服务识别图片或扫描件文字（需配置后端 OCR 节点池）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
            },
            "required": ["filename", "content_base64"],
        },
    },
]

SPEECH_MCP_TOOLS: list[dict] = [
    {
        "name": "speech_asr",
        "description": "调用平台语音识别（ASR）公共服务将音频转写为文本（兼容 Faster-Whisper）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "language": {"type": "string"},
            },
            "required": ["filename", "content_base64"],
        },
    },
    {
        "name": "speech_tts",
        "description": "调用平台语音合成（TTS）公共服务将文本合成为音频（兼容 OpenedAI-Speech）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "待合成文本"},
                "voice": {"type": "string", "description": "音色标识"},
            },
            "required": ["input"],
        },
    },
]


def _parse_env_urls(var_name: str, default_val: str = "") -> list[str]:
    raw = os.environ.get(var_name)
    val = default_val if raw is None else raw
    return [u.strip().rstrip("/") for u in val.split(",") if u.strip()]


class OpenCapabilityRegistry:
    """统一开放公共能力目录与动态后端节点池注册中心。"""

    CONFIG_KEY = "open_capability_services"

    BUILTIN_SPECS: tuple[dict, ...] = (
        {
            "id": "doc",
            "title": "公共离线文档处理服务",
            "category": "文档与归档",
            "description": "集中提供无头 LibreOffice 旧版 .doc/.xls/.ppt 转换、PDF 逐页高清 PNG 光栅化、结构化正文表格抽取及 .rar/.7z/.zip 安全流式解压（零文件留存）。",
            "mode": "upstream_pool",
            "env_var": "DSH_DOC_SERVICE_URLS",
            "default_urls": "http://doc-service:8090",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/doc/convert", "/api/open/v1/doc/extract", "/api/open/v1/doc/archive/list"],
            "mcp_tools": DOC_MCP_TOOLS,
        },
        {
            "id": "idp",
            "title": "统一组织与人员名录服务",
            "category": "身份与组织",
            "description": "只读提供四级组织机构树、实名成员归属与平台角色组查询，供业务场景与智能体按组织权限联动。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/idp/directory", "/api/open/v1/idp/user_groups"],
            "mcp_tools": IDP_MCP_TOOLS,
        },
        {
            "id": "llm",
            "title": "唯一逻辑模型网关寻址服务",
            "category": "模型与推理",
            "description": "提供平台唯一逻辑模型（dsh-default）主备池状态与标准 OpenAI 兼容推理入口发现。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/llm/models"],
            "mcp_tools": LLM_MCP_TOOLS,
        },
        {
            "id": "automation",
            "title": "个人工作台自动唤醒与续跑服务",
            "category": "自动化编排",
            "description": "支持外部定时调度与工单系统按员工账号冷态唤醒隔离容器执行任务，或传 session_id 恢复多轮会话。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/automation/trigger"],
            "mcp_tools": AUTOMATION_MCP_TOOLS,
        },
        {
            "id": "vision",
            "title": "通用视觉与票据公文 OCR 服务",
            "category": "视觉感知（可插拔）",
            "description": "预留标准视觉/OCR 能力域，可直接挂载开源 RapidOCR / PaddleOCR 服务容器节点池并自动负载均衡。",
            "mode": "upstream_pool",
            "env_var": "DSH_VISION_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/vision/ocr"],
            "mcp_tools": VISION_MCP_TOOLS,
        },
        {
            "id": "speech",
            "title": "通用语音转写与合成服务（ASR/TTS）",
            "category": "语音交互（可插拔）",
            "description": "预留标准语音能力域，可直接挂载开源 Faster-Whisper（ASR）或 OpenedAI-Speech（TTS）容器节点池。",
            "mode": "upstream_pool",
            "env_var": "DSH_SPEECH_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/speech/asr", "/api/open/v1/speech/tts"],
            "mcp_tools": SPEECH_MCP_TOOLS,
        },
    )

    def __init__(self, engine):
        self.engine = engine
        self.conf = ConfigStore(engine)
        self.pool = UpstreamNodePool()

    def _load_overrides(self) -> dict[str, dict]:
        self.conf.ensure()
        raw = self.conf.get_all().get(self.CONFIG_KEY) or "{}"
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        return data if isinstance(data, dict) else {}

    def _save_overrides(self, actor: str, overrides: dict[str, dict]) -> None:
        self.conf.ensure()
        self.conf.set(
            str(actor or "admin").strip()[:120],
            self.CONFIG_KEY,
            json.dumps(overrides, ensure_ascii=False),
        )

    def list_definitions(self) -> list[dict]:
        overrides = self._load_overrides()
        out: list[dict] = []
        builtin_ids = set()
        for spec in self.BUILTIN_SPECS:
            sid = spec["id"]
            builtin_ids.add(sid)
            ov = overrides.get(sid) if isinstance(overrides.get(sid), dict) else {}
            if spec["mode"] == "upstream_pool":
                if "urls" in ov and isinstance(ov["urls"], list) and ov["urls"]:
                    urls = [str(u).strip().rstrip("/") for u in ov["urls"] if str(u).strip()]
                    url_source = "ops"
                else:
                    urls = _parse_env_urls(spec["env_var"], spec["default_urls"])
                    url_source = "env"
            else:
                urls = []
                url_source = "native"
            out.append(
                {
                    **spec,
                    "builtin": True,
                    "urls": urls,
                    "url_source": url_source,
                    "auth_token": str(ov.get("auth_token") or ""),
                }
            )

        for sid, custom in sorted(overrides.items()):
            if sid in builtin_ids or not isinstance(custom, dict) or not custom.get("custom"):
                continue
            urls = [str(u).strip().rstrip("/") for u in (custom.get("urls") or []) if str(u).strip()]
            out.append(
                {
                    "id": sid,
                    "title": str(custom.get("title") or sid),
                    "category": str(custom.get("category") or "自定义扩展服务"),
                    "description": str(custom.get("description") or ""),
                    "mode": "upstream_pool",
                    "builtin": False,
                    "urls": urls,
                    "url_source": "ops",
                    "health_path": str(custom.get("health_path") or "/healthz"),
                    "upstream_mcp_path": str(custom.get("upstream_mcp_path") or ""),
                    "auth_token": str(custom.get("auth_token") or ""),
                    "rest_examples": [f"/api/open/v1/{sid}/*"],
                    "mcp_tools": [],
                }
            )
        return out

    def get_definition(self, service_id: str) -> dict | None:
        sid = str(service_id or "").strip().lower()
        for item in self.list_definitions():
            if item["id"] == sid:
                return item
        return None

    def upsert_service(self, actor: str, payload: dict) -> dict:
        sid = str(payload.get("id") or "").strip().lower()
        if not SERVICE_ID_RE.match(sid) or sid in {"catalog", "mcp"}:
            raise ValueError("服务标识须为 2~32 位小写字母、数字、下划线或连字符（且不能为 catalog/mcp）")
        raw_urls = payload.get("urls")
        if isinstance(raw_urls, str):
            url_list = [u.strip() for u in raw_urls.split(",") if u.strip()]
        elif isinstance(raw_urls, list):
            url_list = [str(u).strip() for u in raw_urls if str(u).strip()]
        else:
            url_list = []
        validated_urls = [validate_upstream_service_url(u) for u in url_list]

        overrides = self._load_overrides()
        builtin_map = {s["id"]: s for s in self.BUILTIN_SPECS}
        if sid in builtin_map:
            if builtin_map[sid]["mode"] != "upstream_pool":
                raise ValueError(f"内置原生服务 '{sid}' 无需配置外部节点池")
            entry = dict(overrides.get(sid) or {})
            entry["urls"] = validated_urls
            if "auth_token" in payload and payload["auth_token"] != "******":
                entry["auth_token"] = str(payload.get("auth_token") or "").strip()
            overrides[sid] = entry
        else:
            if not validated_urls:
                raise ValueError("新增自定义公共服务至少需要配置 1 个后端节点 URL")
            title = str(payload.get("title") or "").strip()[:80]
            if not title:
                raise ValueError("服务中文名称不能为空")
            prev = overrides.get(sid) if isinstance(overrides.get(sid), dict) else {}
            tok = prev.get("auth_token", "")
            if "auth_token" in payload and payload["auth_token"] != "******":
                tok = str(payload.get("auth_token") or "").strip()
            health_path = str(payload.get("health_path") or "/healthz").strip()
            if not health_path.startswith("/"):
                health_path = "/" + health_path
            mcp_path = str(payload.get("upstream_mcp_path") or "").strip()
            if mcp_path and not mcp_path.startswith("/"):
                mcp_path = "/" + mcp_path
            overrides[sid] = {
                "custom": True,
                "title": title,
                "category": str(payload.get("category") or "自定义扩展服务").strip()[:40],
                "description": str(payload.get("description") or "").strip()[:300],
                "urls": validated_urls,
                "health_path": health_path,
                "upstream_mcp_path": mcp_path,
                "auth_token": tok,
            }
        self._save_overrides(actor, overrides)
        res = self.get_definition(sid)
        assert res is not None
        return res

    def delete_or_reset_service(self, actor: str, service_id: str) -> bool:
        sid = str(service_id or "").strip().lower()
        overrides = self._load_overrides()
        if sid not in overrides:
            return False
        overrides.pop(sid, None)
        self._save_overrides(actor, overrides)
        return True


def _probe_node(url: str, health_path: str, token: str = "") -> dict:
    target = url.rstrip("/") + (health_path if health_path.startswith("/") else f"/{health_path}")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    t0 = time.monotonic()
    try:
        r = httpx.get(target, headers=headers, timeout=2.0, trust_env=False)
        ms = int((time.monotonic() - t0) * 1000)
        detail: Any = r.status_code
        inflight = None
        max_conc = None
        if r.headers.get("content-type", "").startswith("application/json"):
            try:
                j = r.json()
                if isinstance(j, dict):
                    inflight = j.get("inflight")
                    max_conc = j.get("max_concurrency")
            except Exception:
                pass
        return {
            "url": url,
            "ok": r.status_code < 500,
            "ms": ms,
            "detail": detail,
            "remote_inflight": inflight,
            "max_concurrency": max_conc,
        }
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        return {"url": url, "ok": False, "ms": ms, "detail": str(exc)[:80]}


def build_catalog_snapshot(
    registry: OpenCapabilityRegistry,
    *,
    public_origin: str,
    include_node_details: bool = False,
    default_internal_token: str = "",
) -> list[dict]:
    defs = registry.list_definitions()
    probe_jobs: list[tuple[str, str, str, str]] = []
    for d in defs:
        if d["mode"] == "upstream_pool":
            tok = d.get("auth_token") or (default_internal_token if d["id"] == "doc" else "")
            for u in d["urls"]:
                probe_jobs.append((d["id"], u, d.get("health_path") or "/healthz", tok))

    probed_map: dict[tuple[str, str], dict] = {}
    if probe_jobs:
        with ThreadPoolExecutor(max_workers=min(8, len(probe_jobs))) as ex:
            futures = {
                ex.submit(_probe_node, u, hp, tok): (sid, u)
                for sid, u, hp, tok in probe_jobs
            }
            for fut, key in futures.items():
                probed_map[key] = fut.result()

    origin = public_origin.rstrip("/")
    items: list[dict] = []
    for d in defs:
        sid = d["id"]
        rest_base = f"{origin}/services/platform/api/open/v1/{sid}"
        mcp_url = f"{origin}/services/platform/api/open/v1/{sid}/mcp"
        if d["mode"] == "native":
            status = "online"
            nodes_summary = []
            healthy_cnt = 1
            total_cnt = 1
        else:
            urls = d["urls"]
            total_cnt = len(urls)
            nodes_summary = []
            healthy_cnt = 0
            for u in urls:
                pr = probed_map.get((sid, u), {"url": u, "ok": False, "ms": 0, "detail": "unprobed"})
                if pr.get("ok"):
                    healthy_cnt += 1
                nodes_summary.append(
                    {
                        **pr,
                        "gateway_inflight": registry.pool.inflight_of(u),
                    }
                )
            if total_cnt == 0:
                status = "unconfigured"
            elif healthy_cnt > 0:
                status = "online"
            else:
                status = "offline"

        entry = {
            "id": sid,
            "title": d["title"],
            "category": d["category"],
            "description": d["description"],
            "mode": d["mode"],
            "builtin": d["builtin"],
            "status": status,
            "healthy_nodes": healthy_cnt,
            "total_nodes": total_cnt,
            "rest_base_url": rest_base,
            "internal_rest_base_url": f"http://platform:8000/api/open/v1/{sid}",
            "mcp_url": mcp_url,
            "rest_examples": d.get("rest_examples") or [],
            "mcp_tool_names": [t["name"] for t in (d.get("mcp_tools") or [])],
        }
        if include_node_details:
            entry["urls"] = d.get("urls") or []
            entry["url_source"] = d.get("url_source") or "env"
            entry["health_path"] = d.get("health_path") or "/healthz"
            entry["upstream_mcp_path"] = d.get("upstream_mcp_path") or ""
            entry["has_auth_token"] = bool(d.get("auth_token"))
            entry["nodes"] = nodes_summary
        items.append(entry)
    return items


async def _forward_to_pool(
    registry: OpenCapabilityRegistry,
    defn: dict,
    subpath: str,
    request: Request | None,
    *,
    default_internal_token: str = "",
    override_json: dict | None = None,
    override_method: str | None = None,
) -> Response:
    candidates = registry.pool.order_candidates(defn.get("urls") or [])
    if not candidates:
        return JSONResponse(
            {
                "error": f"公共服务「{defn['title']}」（{defn['id']}）尚未配置后端运行节点，请联系管理员在运营管理台「公共服务与外部接入」挂载服务地址。",
                "code": "service_unconfigured",
            },
            status_code=503,
        )

    method = (override_method or (request.method if request is not None else "POST")).upper()
    raw_body = (
        json.dumps(override_json, ensure_ascii=False).encode("utf-8")
        if override_json is not None
        else (await request.body() if request is not None else b"")
    )
    fwd_headers: dict[str, str] = {}
    if override_json is not None:
        fwd_headers["Content-Type"] = "application/json"
    elif request is not None:
        ct = request.headers.get("content-type")
        if ct:
            fwd_headers["Content-Type"] = ct
    accept = request.headers.get("accept") if request is not None else None
    if accept:
        fwd_headers["Accept"] = accept

    tok = defn.get("auth_token") or (default_internal_token if defn["id"] == "doc" else "")
    if tok:
        fwd_headers["Authorization"] = f"Bearer {tok}"

    query_str = request.url.query if request is not None else ""
    last_err = ""
    for node_url in candidates:
        target = f"{node_url}/{subpath.lstrip('/')}"
        if query_str and override_json is None:
            target = f"{target}?{query_str}"
        registry.pool.acquire(node_url)
        failed = False
        try:
            async with httpx.AsyncClient(timeout=120.0, trust_env=False) as cli:
                resp = await cli.request(method, target, content=raw_body, headers=fwd_headers)
            if resp.status_code in (502, 503, 504) and len(candidates) > 1:
                failed = True
                last_err = f"upstream {node_url} returned {resp.status_code}"
                continue
            out_headers = {}
            for hk in ("content-disposition", "cache-control"):
                if hk in resp.headers:
                    out_headers[hk] = resp.headers[hk]
            return Response(
                content=resp.content,
                status_code=resp.status_code,
                media_type=resp.headers.get("content-type", "application/json"),
                headers=out_headers,
            )
        except httpx.HTTPError as exc:
            failed = True
            last_err = f"{node_url}: {exc}"
            continue
        finally:
            registry.pool.release(node_url, failed=failed)

    return JSONResponse(
        {"error": f"公共服务「{defn['title']}」后端节点池暂不可达：{last_err}", "code": "upstream_unavailable"},
        status_code=502,
    )


def register_open_gateway_routes(
    app: FastAPI,
    prefix: str,
    *,
    engine,
    registry: OpenCapabilityRegistry,
    automation_keys: AutomationKeyStore,
    services: ServiceStore,
    audit,
    identify: Callable[[Request], tuple[str | None, str | None]],
    require_admin: Callable[[Request], tuple[str | None, Any]],
    roles_of: Callable[[str], list[str]],
    service_token: str,
    public_origin: str,
    llm_gateway_url_fn: Callable[[], str],
    primary_model_fn: Callable[[], str],
    model_tiers_snapshot_fn: Callable[[], dict],
    automation_trigger_fn: Callable[[Request, dict, str], Any],
) -> None:
    """挂载 /api/open/v1/* 统一开放公共能力网关与 /api/admin/open-services 管理路由。"""

    def _authenticate_caller(request: Request, required_scope: str | None) -> tuple[dict | None, JSONResponse | None]:
        # 1) 优先检查显式 API Key（X-API-Key 或 Authorization: Bearer ...）
        x_key = (request.headers.get("x-api-key") or "").strip()
        auth = (request.headers.get("authorization") or "").strip()
        bearer = ""
        if x_key:
            bearer = x_key
        elif auth.lower().startswith("bearer "):
            bearer = auth[7:].strip()

        if bearer:
            if service_token and hmac.compare_digest(bearer, service_token):
                return {"actor": "service:platform", "source": "master_token", "scopes": ["*"], "privileged_idp": True}, None
            svc_name = services.verify_token(bearer)
            if svc_name:
                allowed = {"idp", "doc", "vision", "speech", "llm"}
                if required_scope and required_scope not in allowed:
                    return None, JSONResponse(
                        {"error": f"场景服务令牌未授权访问 '{required_scope}' 能力域", "code": "scope_denied"},
                        status_code=403,
                    )
                return {"actor": f"service:{svc_name}", "source": "scenario_service", "scopes": sorted(allowed), "privileged_idp": True}, None

            matched = automation_keys.verify_and_touch(bearer, service_id=required_scope or "catalog")
            if matched is None:
                return None, JSONResponse({"error": "无效或已吊销的接入密钥（Bearer ak-...）"}, status_code=401)
            if required_scope and not AutomationKeyStore.allows_scope(matched, required_scope):
                return None, JSONResponse(
                    {
                        "error": f"当前接入密钥「{matched['name']}」未开通 '{required_scope}' 服务权限（已授权：{','.join(matched.get('scopes') or [])}）",
                        "code": "scope_denied",
                    },
                    status_code=403,
                )
            return {
                "actor": f"key:{matched['name']}",
                "source": "api_key",
                "scopes": matched.get("scopes") or [],
                "privileged_idp": True,
            }, None

        # 2) Web 个人工作台实例令牌（Authorization: token ...）或已登录浏览器会话
        user, src = identify(request)
        if user:
            is_adm = "platform-admin" in roles_of(user)
            allowed_user_scopes = {"doc", "vision", "speech", "llm", "idp"}
            if is_adm and src == "browser":
                allowed_user_scopes.add("automation")
            if required_scope and required_scope not in allowed_user_scopes:
                return None, JSONResponse(
                    {"error": f"个人工作台会话不允许跨账号调用 '{required_scope}' 服务", "code": "scope_denied"},
                    status_code=403,
                )
            return {
                "actor": user,
                "source": src or "instance",
                "scopes": sorted(allowed_user_scopes),
                "privileged_idp": is_adm,
            }, None

        return None, JSONResponse(
            {"error": "需要提供有效的接入密钥（Authorization: Bearer ak-...）或平台登录身份"},
            status_code=401,
        )

    def _record_open_audit(caller: dict, service_id: str, op: str, ok: bool = True) -> None:
        try:
            audit.record(
                str(caller.get("actor") or "anonymous"),
                "open_api_call",
                f"{service_id}:{op}",
                {"source": caller.get("source") or "", "service": service_id, "operation": op, "ok": ok},
            )
        except Exception:
            pass

    async def open_catalog(request: Request):
        caller, err = _authenticate_caller(request, None)
        if err is not None:
            return err
        assert caller is not None
        snap = await asyncio.to_thread(
            build_catalog_snapshot,
            registry,
            public_origin=public_origin,
            include_node_details=False,
            default_internal_token=service_token,
        )
        caller_scopes = set(caller.get("scopes") or [])
        if "*" not in caller_scopes:
            for item in snap:
                item["authorized"] = item["id"] in caller_scopes
        else:
            for item in snap:
                item["authorized"] = True
        return {
            "ok": True,
            "caller": {"actor": caller["actor"], "source": caller["source"], "scopes": sorted(caller_scopes)},
            "combo_mcp_url": f"{public_origin.rstrip('/')}/services/platform/api/open/v1/mcp?services=doc,idp",
            "services": snap,
        }

    def _idp_directory_payload(privileged: bool) -> dict:
        snap = directory_snapshot(engine)
        if privileged:
            return snap
        redacted_users = [
            {k: v for k, v in u.items() if k not in ("mobile", "email", "employ_no")}
            for u in (snap.get("users") or [])
        ]
        return {**snap, "users": redacted_users}

    async def _call_domain_mcp_tool(caller: dict, tool_name: str, args: dict) -> dict:
        if tool_name in {"doc_convert", "doc_extract", "doc_archive_list", "doc_archive_extract"}:
            defn = registry.get_definition("doc")
            assert defn is not None
            route_map = {
                "doc_convert": "/v1/convert",
                "doc_extract": "/v1/extract",
                "doc_archive_list": "/v1/archive/list",
                "doc_archive_extract": "/v1/archive/extract",
            }
            payload = {**args, "response_mode": "json"}
            resp = await _forward_to_pool(
                registry,
                defn,
                route_map[tool_name],
                request=None,  # type: ignore[arg-type]
                default_internal_token=service_token,
                override_json=payload,
                override_method="POST",
            )
            _record_open_audit(caller, "doc", f"mcp:{tool_name}", ok=resp.status_code < 400)
            txt = resp.body.decode("utf-8", errors="replace")
            return {"content": [{"type": "text", "text": txt}], "isError": resp.status_code >= 400}

        if tool_name == "idp_list_orgs":
            snap = await asyncio.to_thread(_idp_directory_payload, bool(caller.get("privileged_idp")))
            kw = str(args.get("keyword") or "").strip().lower()
            orgs = snap.get("orgs") or []
            if kw:
                orgs = [o for o in orgs if kw in json.dumps(o, ensure_ascii=False).lower()]
            _record_open_audit(caller, "idp", "mcp:idp_list_orgs")
            return {"content": [{"type": "text", "text": json.dumps({"orgs": orgs}, ensure_ascii=False)}], "isError": False}

        if tool_name == "idp_search_users":
            snap = await asyncio.to_thread(_idp_directory_payload, bool(caller.get("privileged_idp")))
            kw = str(args.get("keyword") or "").strip().lower()
            limit = max(1, min(200, int(args.get("limit") or 50)))
            users = snap.get("users") or []
            if kw:
                users = [u for u in users if kw in json.dumps(u, ensure_ascii=False).lower()]
            _record_open_audit(caller, "idp", "mcp:idp_search_users")
            return {"content": [{"type": "text", "text": json.dumps({"users": users[:limit]}, ensure_ascii=False)}], "isError": False}

        if tool_name == "llm_list_models":
            info = await asyncio.to_thread(model_tiers_snapshot_fn)
            _record_open_audit(caller, "llm", "mcp:llm_list_models")
            return {"content": [{"type": "text", "text": json.dumps(info, ensure_ascii=False)}], "isError": False}

        if tool_name == "automation_trigger":
            res = await automation_trigger_fn(None, args, str(caller["actor"]))  # type: ignore[arg-type]
            if isinstance(res, JSONResponse):
                txt = res.body.decode("utf-8", errors="replace")
                return {"content": [{"type": "text", "text": txt}], "isError": res.status_code >= 400}
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "isError": False}

        if tool_name == "vision_ocr":
            defn = registry.get_definition("vision")
            assert defn is not None
            resp = await _forward_to_pool(
                registry, defn, "/v1/ocr", request=None,  # type: ignore[arg-type]
                override_json=args, override_method="POST",
            )
            _record_open_audit(caller, "vision", "mcp:vision_ocr", ok=resp.status_code < 400)
            return {"content": [{"type": "text", "text": resp.body.decode("utf-8", errors="replace")}], "isError": resp.status_code >= 400}

        if tool_name in {"speech_asr", "speech_tts"}:
            defn = registry.get_definition("speech")
            assert defn is not None
            up_path = "/v1/audio/transcriptions" if tool_name == "speech_asr" else "/v1/audio/speech"
            resp = await _forward_to_pool(
                registry, defn, up_path, request=None,  # type: ignore[arg-type]
                override_json=args, override_method="POST",
            )
            _record_open_audit(caller, "speech", f"mcp:{tool_name}", ok=resp.status_code < 400)
            return {"content": [{"type": "text", "text": resp.body.decode("utf-8", errors="replace")}], "isError": resp.status_code >= 400}

        raise ValueError(f"unsupported tool: {tool_name}")

    async def open_combo_mcp(request: Request):
        raw_svcs = str(request.query_params.get("services") or "doc").strip()
        req_ids = [s.strip().lower() for s in raw_svcs.split(",") if s.strip()]
        if not req_ids:
            req_ids = ["doc"]
        caller = None
        tools: list[dict] = []
        for sid in dict.fromkeys(req_ids):
            defn = registry.get_definition(sid)
            if defn is None:
                return JSONResponse({"error": f"未知的公共能力服务：{sid}"}, status_code=404)
            c, err = _authenticate_caller(request, sid)
            if err is not None:
                return err
            caller = c
            tools.extend(defn.get("mcp_tools") or [])
        assert caller is not None
        return await dispatch_mcp_jsonrpc(
            request,
            server_name=f"dsh-open-{'-'.join(req_ids[:4])}",
            tools=tools,
            call_handler=lambda tname, targs: _call_domain_mcp_tool(caller, tname, targs),
        )

    async def open_service_mcp(service_id: str, request: Request):
        sid = str(service_id or "").strip().lower()
        defn = registry.get_definition(sid)
        if defn is None:
            return JSONResponse({"error": f"未知的公共能力服务：{sid}"}, status_code=404)
        caller, err = _authenticate_caller(request, sid)
        if err is not None:
            return err
        assert caller is not None
        if not defn["builtin"] and defn.get("upstream_mcp_path"):
            resp = await _forward_to_pool(registry, defn, defn["upstream_mcp_path"], request)
            _record_open_audit(caller, sid, "mcp:proxy", ok=resp.status_code < 400)
            return resp
        return await dispatch_mcp_jsonrpc(
            request,
            server_name=f"dsh-open-{sid}",
            tools=defn.get("mcp_tools") or [],
            call_handler=lambda tname, targs: _call_domain_mcp_tool(caller, tname, targs),
        )

    async def open_service_rest(service_id: str, action_path: str, request: Request):
        sid = str(service_id or "").strip().lower()
        sub = str(action_path or "").strip("/")
        defn = registry.get_definition(sid)
        if defn is None:
            return JSONResponse({"error": f"未知的公共能力服务：{sid}"}, status_code=404)
        caller, err = _authenticate_caller(request, sid)
        if err is not None:
            return err
        assert caller is not None

        if sid == "idp":
            if request.method != "GET":
                return JSONResponse({"error": "Method Not Allowed"}, status_code=405)
            if sub == "directory":
                data = await asyncio.to_thread(_idp_directory_payload, bool(caller.get("privileged_idp")))
                _record_open_audit(caller, "idp", "directory")
                return data
            if sub == "user_groups":
                rs = RoleStore(engine)
                rs.ensure()
                groups = await asyncio.to_thread(rs.all_groups)
                _record_open_audit(caller, "idp", "user_groups")
                return {"groups": groups}
            return JSONResponse({"error": f"未知的 idp 接口路径：{sub}"}, status_code=404)

        if sid == "llm":
            if request.method != "GET" or sub != "models":
                return JSONResponse({"error": f"未知的 llm 接口路径：{sub}"}, status_code=404)
            snap = await asyncio.to_thread(model_tiers_snapshot_fn)
            _record_open_audit(caller, "llm", "models")
            return {
                "ok": True,
                "primary_logic_model": "dsh-default",
                "primary_pool_model": primary_model_fn(),
                "internal_openai_base_url": llm_gateway_url_fn(),
                **snap,
            }

        if sid == "automation":
            if request.method != "POST" or sub != "trigger":
                return JSONResponse({"error": f"未知的 automation 接口路径：{sub}"}, status_code=404)
            try:
                body = await request.json()
            except Exception:
                return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
            if not isinstance(body, dict):
                return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
            return await automation_trigger_fn(request, body, str(caller["actor"]))

        if sid == "doc":
            doc_routes = {
                "convert": ("POST", "/v1/convert"),
                "extract": ("POST", "/v1/extract"),
                "archive/list": ("POST", "/v1/archive/list"),
                "archive/extract": ("POST", "/v1/archive/extract"),
                "healthz": ("GET", "/healthz"),
            }
            if sub not in doc_routes:
                return JSONResponse({"error": f"未知的公共文档服务动作：{sub}"}, status_code=404)
            exp_method, up_path = doc_routes[sub]
            if request.method != exp_method:
                return JSONResponse({"error": f"动作 {sub} 仅支持 {exp_method}"}, status_code=405)
            resp = await _forward_to_pool(
                registry, defn, up_path, request, default_internal_token=service_token
            )
            _record_open_audit(caller, "doc", sub, ok=resp.status_code < 400)
            return resp

        if sid == "vision":
            up_path = "/v1/ocr" if sub == "ocr" else f"/{sub}"
            resp = await _forward_to_pool(registry, defn, up_path, request)
            _record_open_audit(caller, "vision", sub or "root", ok=resp.status_code < 400)
            return resp

        if sid == "speech":
            speech_map = {"asr": "/v1/audio/transcriptions", "tts": "/v1/audio/speech"}
            up_path = speech_map.get(sub, f"/{sub}")
            resp = await _forward_to_pool(registry, defn, up_path, request)
            _record_open_audit(caller, "speech", sub or "root", ok=resp.status_code < 400)
            return resp

        # 动态自定义注册服务：按原路径透明转发至节点池
        resp = await _forward_to_pool(registry, defn, f"/{sub}", request)
        _record_open_audit(caller, sid, sub or "root", ok=resp.status_code < 400)
        return resp

    async def ops_list_open_services(request: Request):
        _, err = require_admin(request)
        if err is not None:
            return err
        snap = await asyncio.to_thread(
            build_catalog_snapshot,
            registry,
            public_origin=public_origin,
            include_node_details=True,
            default_internal_token=service_token,
        )
        return {
            "ok": True,
            "public_origin": public_origin,
            "catalog_url": f"{public_origin.rstrip('/')}/services/platform/api/open/v1/catalog",
            "combo_mcp_url": f"{public_origin.rstrip('/')}/services/platform/api/open/v1/mcp?services=doc,idp",
            "services": snap,
        }

    async def ops_upsert_open_service(request: Request):
        actor, err = require_admin(request)
        if err is not None:
            return err
        assert actor is not None
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        try:
            saved = await asyncio.to_thread(registry.upsert_service, actor, body)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        audit.record(
            actor,
            "open_service_upsert",
            saved["id"],
            {"title": saved["title"], "urls": saved.get("urls") or [], "builtin": saved["builtin"]},
        )
        return {"ok": True, "service": {k: v for k, v in saved.items() if k != "auth_token"}}

    async def ops_delete_open_service(service_id: str, request: Request):
        actor, err = require_admin(request)
        if err is not None:
            return err
        assert actor is not None
        ok = await asyncio.to_thread(registry.delete_or_reset_service, actor, service_id)
        if not ok:
            return JSONResponse({"error": "未找到对应的自定义服务或节点覆盖配置"}, status_code=404)
        audit.record(actor, "open_service_delete", service_id, {})
        return {"ok": True, "id": service_id}

    app.add_api_route(prefix + "/api/open/v1/catalog", open_catalog, methods=["GET"])
    app.add_api_route(prefix + "/api/open/v1/mcp", open_combo_mcp, methods=["POST"])
    app.add_api_route(prefix + "/api/open/v1/{service_id}/mcp", open_service_mcp, methods=["POST"])
    app.add_api_route(
        prefix + "/api/open/v1/{service_id}/{action_path:path}",
        open_service_rest,
        methods=["GET", "POST", "PUT", "DELETE"],
    )
    app.add_api_route(prefix + "/api/admin/open-services", ops_list_open_services, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/open-services", ops_upsert_open_service, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/open-services/{service_id}",
        ops_delete_open_service,
        methods=["DELETE"],
    )
