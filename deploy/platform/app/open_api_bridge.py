"""「万物皆服务、一切皆插件」API 导入解析、OpenAPI->MCP 动态编译器、标准能力槽重绑与 Scalar SSRF 安全调试代理。

严格遵循四级复用与零硬编码原则：
1. 支持解析 cURL 命令、OpenAPI 3.0/3.1 (Swagger 2.0) JSON/YAML 与 Postman Collection v2.x JSON；
2. 将任意外部 HTTP 服务端点动态编译为标准 Streamable-HTTP MCP 工具（供「通用助手」与数字员工零代码调用），
   并可同步投射进 CatalogStore 成为一等公民 MCP 连接器（`open-svc-<service_id>`）；
3. 提供 6 大平台标准能力槽（speech_asr / speech_diarize / vision_ocr / doc_engine / image_gen / embedding）运行时动态重绑，
   其中 vision_ocr 原生支持绑定外部 OCR HTTP 服务池或直接绑定任一多模态视觉模型档位（如 dsh-vl）；
4. 为离线内置 @scalar/api-client 提供管理员专属 SSRF 安全调试代理（服务端内存代注已存掩码凭据，浏览器零明文回显）。
"""

from __future__ import annotations

import base64
import json
import re
import shlex
import time
from typing import Any
import urllib.parse

import httpx
import yaml

from app.foundation import ConfigStore, scrub_secrets

CAPABILITY_BINDINGS_KEY = "open_capability_bindings"

_OP_ID_CLEAN_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}|\{([a-zA-Z0-9_.-]+)\}")
_SENSITIVE_REQ_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "x-api-key", "api-key", "cookie", "set-cookie"}
)

CAPABILITY_SLOT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "slot_id": "speech_asr",
        "title": "对话短语音听写（ASR）",
        "description": "驱动工作台对话框右下角原生麦克风短语音转文字（/api/open/v1/speech/v1/audio/transcriptions）。",
        "supports_model_tier": False,
        "default_target_type": "service",
        "default_service_id": "speech",
        "default_path": "/v1/audio/transcriptions",
        "default_method": "POST",
    },
    {
        "slot_id": "speech_diarize",
        "title": "会议录音多人声纹分离转写",
        "description": "驱动工作台「记录会议」长音频分片说话人分离与纪要转写（/api/open/v1/speech/diarize）。",
        "supports_model_tier": False,
        "default_target_type": "service",
        "default_service_id": "speech",
        "default_path": "/v1/audio/transcriptions",
        "default_method": "POST",
    },
    {
        "slot_id": "vision_ocr",
        "title": "票据扫描件与图片 OCR 识别",
        "description": "驱动 /api/open/v1/vision/ocr 与内置 vision_ocr 工具；可绑定外部 OCR 服务池，或直接绑定支持多模态输入的逻辑模型档位（如 dsh-fast）。",
        "supports_model_tier": True,
        "default_target_type": "service",
        "default_service_id": "vision",
        "default_model_tier": "dsh-fast",
        "default_path": "/v1/ocr",
        "default_method": "POST",
        "default_prompt": "请精确识别并输出图片中的全部文字与表格（保持原有段落与 Markdown 表格结构，不要解释或添油加醋）。",
    },
    {
        "slot_id": "doc_engine",
        "title": "公共离线文档与版式转换引擎",
        "description": "驱动 Office / PDF / OFD 版式转换、高清页图渲染与正文结构化抽取（默认对接内置 doc-service）。",
        "supports_model_tier": False,
        "default_target_type": "service",
        "default_service_id": "doc",
        "default_path": "/v1/convert",
        "default_method": "POST",
    },
    {
        "slot_id": "image_gen",
        "title": "文生图与图表视觉生成",
        "description": "驱动 /api/open/v1/image/* 文生图接口（兼容 OpenAI Images 或自定义 JSON 生图接口）。",
        "supports_model_tier": False,
        "default_target_type": "service",
        "default_service_id": "image",
        "default_path": "/v1/images/generations",
        "default_method": "POST",
    },
    {
        "slot_id": "embedding",
        "title": "文本向量化与重排（Embedding）",
        "description": "驱动 /api/open/v1/embedding/* 向量化接口（兼容 OpenAI Embeddings 协议）。",
        "supports_model_tier": False,
        "default_target_type": "service",
        "default_service_id": "embedding",
        "default_path": "/v1/embeddings",
        "default_method": "POST",
    },
)


def sanitize_operation_id(raw_val: str, fallback: str = "call") -> str:
    cleaned = _OP_ID_CLEAN_RE.sub("_", str(raw_val or "").strip()).strip("_-").lower()
    return (cleaned or fallback)[:48]


def normalize_service_endpoints(raw_endpoints: Any) -> list[dict[str, Any]]:
    """清洗并标准化服务下挂的结构化 HTTP 端点列表。"""
    if not isinstance(raw_endpoints, list):
        return []
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_endpoints[:60]):
        if not isinstance(item, dict):
            continue
        method = str(item.get("method") or "POST").strip().upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            method = "POST"
        raw_path = str(item.get("path") or "/").strip()
        if not raw_path.startswith("/"):
            raw_path = "/" + raw_path
        base_op = sanitize_operation_id(
            str(item.get("operation_id") or item.get("name") or f"{method.lower()}_{raw_path}"),
            fallback=f"op_{idx + 1}",
        )
        op_id = base_op
        seq = 2
        while op_id in seen_ids:
            op_id = f"{base_op[:42]}_{seq}"
            seq += 1
        seen_ids.add(op_id)

        params_out: list[dict[str, Any]] = []
        raw_params = item.get("parameters")
        if isinstance(raw_params, list):
            for p in raw_params[:40]:
                if not isinstance(p, dict):
                    continue
                pname = str(p.get("name") or "").strip()[:64]
                if not pname:
                    continue
                pin = str(p.get("in") or "query").strip().lower()
                if pin not in {"path", "query", "header"}:
                    pin = "query"
                ptype = str(p.get("type") or (p.get("schema") or {}).get("type") or "string").strip().lower()
                if ptype not in {"string", "integer", "number", "boolean"}:
                    ptype = "string"
                params_out.append(
                    {
                        "name": pname,
                        "in": pin,
                        "required": bool(p.get("required") or pin == "path"),
                        "type": ptype,
                        "description": str(p.get("description") or "")[:200],
                        "default": p.get("default"),
                    }
                )
        # 自动从 path 中的 {var} / {{var}} 补齐缺失的 path 参数声明
        declared_names = {p["name"] for p in params_out}
        for m in _TEMPLATE_VAR_RE.finditer(raw_path):
            vname = (m.group(1) or m.group(2) or "").strip()
            if vname and vname not in declared_names:
                params_out.append(
                    {
                        "name": vname,
                        "in": "path",
                        "required": True,
                        "type": "string",
                        "description": f"路径参数 {vname}",
                        "default": None,
                    }
                )
                declared_names.add(vname)

        body_schema = item.get("request_body_schema")
        if not isinstance(body_schema, dict):
            body_schema = None
        sample_body = item.get("sample_body")
        if isinstance(sample_body, (dict, list)):
            if body_schema is None and isinstance(sample_body, dict):
                body_schema = _infer_json_schema_from_sample(sample_body)
        elif isinstance(sample_body, str) and sample_body.strip():
            try:
                parsed_sb = json.loads(sample_body)
                sample_body = parsed_sb
                if body_schema is None and isinstance(parsed_sb, dict):
                    body_schema = _infer_json_schema_from_sample(parsed_sb)
            except Exception:
                sample_body = sample_body.strip()[:4000]
        else:
            sample_body = None

        out.append(
            {
                "operation_id": op_id,
                "method": method,
                "path": raw_path[:260],
                "summary": str(item.get("summary") or f"{method} {raw_path}").strip()[:140],
                "description": str(item.get("description") or "").strip()[:400],
                "content_type": str(item.get("content_type") or "application/json").strip()[:80],
                "parameters": params_out,
                "request_body_schema": body_schema,
                "sample_body": sample_body,
                "response_extract_path": str(item.get("response_extract_path") or "").strip()[:120],
            }
        )
    return out


def _infer_json_schema_from_sample(sample: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    required: list[str] = []
    for k, v in list(sample.items())[:40]:
        key = str(k).strip()
        if not key:
            continue
        if isinstance(v, str):
            var_matches = [m.group(1) or m.group(2) for m in _TEMPLATE_VAR_RE.finditer(v)]
            if var_matches and v.strip().startswith("{"):
                props[key] = {"type": "string", "description": f"模板参数 {key}"}
                required.append(key)
            else:
                props[key] = {"type": "string", "default": v[:200]}
        elif isinstance(v, bool):
            props[key] = {"type": "boolean", "default": v}
        elif isinstance(v, int):
            props[key] = {"type": "integer", "default": v}
        elif isinstance(v, float):
            props[key] = {"type": "number", "default": v}
        elif isinstance(v, list):
            props[key] = {"type": "array", "items": {}}
        elif isinstance(v, dict):
            props[key] = {"type": "object"}
        else:
            props[key] = {"type": "string"}
    schema: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return schema


def parse_api_import_spec(raw_text: str, format_hint: str = "") -> dict[str, Any]:
    """一键将 cURL 命令、OpenAPI 3.0/3.1 (Swagger 2.0) JSON/YAML 或 Postman Collection v2.x 解析为标准化服务草稿。"""
    txt = str(raw_text or "").strip()
    if not txt:
        raise ValueError("导入内容不能为空，请粘贴 cURL 命令、OpenAPI 规范或 Postman Collection JSON")

    hint = str(format_hint or "").strip().lower()
    if hint == "curl" or (not hint and re.match(r"^\s*curl\b", txt, re.IGNORECASE)):
        return _parse_curl_command(txt)

    try:
        doc = json.loads(txt)
    except Exception:
        try:
            doc = yaml.safe_load(txt)
        except Exception as exc:
            if re.match(r"^\s*curl\b", txt, re.IGNORECASE):
                return _parse_curl_command(txt)
            raise ValueError(f"无法解析为有效的 JSON / YAML 或 cURL 命令：{exc}") from exc

    if not isinstance(doc, dict):
        raise ValueError("导入的规范顶层必须是 JSON/YAML 对象")

    if isinstance(doc.get("info"), dict) and isinstance(doc.get("item"), list):
        return _parse_postman_collection(doc)
    if doc.get("openapi") or doc.get("swagger") or isinstance(doc.get("paths"), dict):
        return _parse_openapi_document(doc)
    raise ValueError("未识别的接口规范格式：请提供 cURL 命令、OpenAPI 3.x / Swagger 2.0 文档或 Postman Collection v2.x")


def _parse_curl_command(raw_curl: str) -> dict[str, Any]:
    normalized = re.sub(r"\\\r?\n\s*", " ", raw_curl.strip())
    try:
        tokens = shlex.split(normalized)
    except ValueError as exc:
        raise ValueError(f"cURL 命令引号语法不完整：{exc}") from exc
    if not tokens or tokens[0].lower() != "curl":
        raise ValueError("cURL 命令须以 curl 开头")

    method = ""
    target_url = ""
    headers: dict[str, str] = {}
    auth_token = ""
    body_parts: list[str] = []
    form_fields: dict[str, str] = {}

    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-X", "--request") and i + 1 < len(tokens):
            method = tokens[i + 1].strip().upper()
            i += 2
            continue
        if tok in ("-H", "--header") and i + 1 < len(tokens):
            hdr = tokens[i + 1]
            if ":" in hdr:
                hk, hv = hdr.split(":", 1)
                hk_c = hk.strip()
                hv_c = hv.strip()
                if hk_c.lower() == "authorization" and hv_c.lower().startswith("bearer "):
                    auth_token = hv_c[7:].strip()
                elif hk_c.lower() != "content-length":
                    headers[hk_c] = hv_c
            i += 2
            continue
        if tok in ("-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--json") and i + 1 < len(tokens):
            body_parts.append(tokens[i + 1])
            if tok == "--json" and not any(k.lower() == "content-type" for k in headers):
                headers["Content-Type"] = "application/json"
            i += 2
            continue
        if tok in ("-F", "--form") and i + 1 < len(tokens):
            f_expr = tokens[i + 1]
            if "=" in f_expr:
                fk, fv = f_expr.split("=", 1)
                form_fields[fk.strip()] = fv.strip()
            i += 2
            continue
        if tok in ("-u", "--user") and i + 1 < len(tokens):
            b64_u = base64.b64encode(tokens[i + 1].encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {b64_u}"
            i += 2
            continue
        if tok in ("--url",) and i + 1 < len(tokens):
            target_url = tokens[i + 1].strip()
            i += 2
            continue
        if tok.startswith("-"):
            # 跳过无参开关（如 -s, -k, -L, -i, --compressed）
            i += 1
            continue
        if not target_url and (tok.startswith("http://") or tok.startswith("https://")):
            target_url = tok.strip()
        i += 1

    if not target_url:
        raise ValueError("cURL 命令中未找到有效的 http(s):// 目标 URL")

    parsed = urllib.parse.urlsplit(target_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"cURL 目标 URL 非法：{target_url}")

    base_url = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path or "/"
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    params = [
        {
            "name": k,
            "in": "query",
            "required": False,
            "type": "string",
            "description": f"查询参数 {k}",
            "default": v,
        }
        for k, v in query_pairs
    ]

    raw_body = "\n".join(body_parts).strip()
    sample_body: Any = None
    content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), "")
    headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}

    if raw_body:
        if not method:
            method = "POST"
        try:
            sample_body = json.loads(raw_body)
            content_type = content_type or "application/json"
        except Exception:
            sample_body = raw_body
            content_type = content_type or "application/x-www-form-urlencoded"
    elif form_fields:
        if not method:
            method = "POST"
        sample_body = form_fields
        content_type = "multipart/form-data"
    else:
        if not method:
            method = "GET"

    op_name = sanitize_operation_id(f"{method.lower()}_{path.strip('/') or 'root'}")
    endpoints = normalize_service_endpoints(
        [
            {
                "operation_id": op_name,
                "method": method,
                "path": path,
                "summary": f"{method} {path}",
                "content_type": content_type or "application/json",
                "parameters": params,
                "sample_body": sample_body,
            }
        ]
    )
    host_label = parsed.hostname or "external-api"
    return {
        "detected_format": "curl",
        "suggested_id": sanitize_operation_id(host_label.split(".")[0], fallback="ext_api")[:28],
        "title": f"{host_label} 接口服务",
        "description": f"由 cURL 导入的 HTTP 接口（{method} {path}）",
        "urls": [base_url],
        "auth_token": auth_token,
        "headers": headers,
        "endpoints": endpoints,
    }


def _resolve_openapi_ref(doc: dict[str, Any], node: Any, depth: int = 0) -> Any:
    if depth > 6 or not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        cur: Any = doc
        for part in ref[2:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(cur, dict) and key in cur:
                cur = cur[key]
            else:
                return node
        return _resolve_openapi_ref(doc, cur, depth + 1)
    if "properties" in node and isinstance(node["properties"], dict):
        return {
            **node,
            "properties": {
                k: _resolve_openapi_ref(doc, v, depth + 1)
                for k, v in list(node["properties"].items())[:40]
            },
        }
    return node


def _parse_openapi_document(doc: dict[str, Any]) -> dict[str, Any]:
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    title = str(info.get("title") or "外部 OpenAPI 服务").strip()[:80]
    desc = str(info.get("description") or "").strip()[:300]

    urls: list[str] = []
    servers = doc.get("servers")
    if isinstance(servers, list):
        for srv in servers:
            if isinstance(srv, dict) and srv.get("url"):
                u = str(srv["url"]).strip().rstrip("/")
                if u.startswith(("http://", "https://")):
                    urls.append(u)
    elif doc.get("host"):
        schemes = doc.get("schemes") if isinstance(doc.get("schemes"), list) else ["http"]
        sch = str(schemes[0] if schemes else "http")
        bp = str(doc.get("basePath") or "").rstrip("/")
        urls.append(f"{sch}://{doc['host']}{bp}".rstrip("/"))

    raw_paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
    raw_eps: list[dict[str, Any]] = []
    for path_str, path_item in raw_paths.items():
        if not isinstance(path_item, dict):
            continue
        common_params = path_item.get("parameters") if isinstance(path_item.get("parameters"), list) else []
        for m_lower in ("get", "post", "put", "patch", "delete"):
            op = path_item.get(m_lower)
            if not isinstance(op, dict):
                continue
            merged_params = [*common_params, *(op.get("parameters") if isinstance(op.get("parameters"), list) else [])]
            norm_params: list[dict[str, Any]] = []
            body_schema: dict[str, Any] | None = None
            sample_body: Any = None
            content_type = "application/json"

            for raw_p in merged_params:
                p = _resolve_openapi_ref(doc, raw_p)
                if not isinstance(p, dict):
                    continue
                if p.get("in") == "body" and isinstance(p.get("schema"), dict):
                    body_schema = _resolve_openapi_ref(doc, p["schema"])
                    continue
                sch = _resolve_openapi_ref(doc, p.get("schema") or {})
                norm_params.append(
                    {
                        "name": p.get("name"),
                        "in": p.get("in", "query"),
                        "required": bool(p.get("required")),
                        "type": (sch.get("type") if isinstance(sch, dict) else None) or p.get("type") or "string",
                        "description": p.get("description") or "",
                        "default": (sch.get("default") if isinstance(sch, dict) else None) or p.get("default"),
                    }
                )

            req_body = _resolve_openapi_ref(doc, op.get("requestBody"))
            if isinstance(req_body, dict) and isinstance(req_body.get("content"), dict):
                content_map = req_body["content"]
                for ctype_key in ("application/json", "multipart/form-data", "application/x-www-form-urlencoded"):
                    if ctype_key in content_map and isinstance(content_map[ctype_key], dict):
                        content_type = ctype_key
                        media_obj = content_map[ctype_key]
                        if isinstance(media_obj.get("schema"), dict):
                            body_schema = _resolve_openapi_ref(doc, media_obj["schema"])
                        if "example" in media_obj:
                            sample_body = media_obj["example"]
                        break

            raw_eps.append(
                {
                    "operation_id": op.get("operationId") or f"{m_lower}_{path_str}",
                    "method": m_lower.upper(),
                    "path": str(path_str),
                    "summary": op.get("summary") or op.get("description") or f"{m_lower.upper()} {path_str}",
                    "description": op.get("description") or "",
                    "content_type": content_type,
                    "parameters": norm_params,
                    "request_body_schema": body_schema,
                    "sample_body": sample_body,
                }
            )

    endpoints = normalize_service_endpoints(raw_eps)
    return {
        "detected_format": "openapi",
        "suggested_id": sanitize_operation_id(title, fallback="openapi_svc")[:28],
        "title": title,
        "description": desc,
        "urls": urls,
        "auth_token": "",
        "headers": {},
        "endpoints": endpoints,
    }


def _parse_postman_collection(doc: dict[str, Any]) -> dict[str, Any]:
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    title = str(info.get("name") or "Postman 导入服务").strip()[:80]
    desc = str(info.get("description") or "").strip()[:300]
    urls: list[str] = []
    common_headers: dict[str, str] = {}
    auth_token = ""
    top_auth = doc.get("auth")
    if isinstance(top_auth, dict) and str(top_auth.get("type") or "").lower() == "bearer":
        for item in top_auth.get("bearer") or []:
            if isinstance(item, dict) and item.get("key") == "token" and item.get("value"):
                auth_token = str(item["value"]).strip()
                break
    raw_eps: list[dict[str, Any]] = []

    def _walk_items(items: list[Any], prefix: str = "") -> None:
        nonlocal auth_token
        for it in items:
            if not isinstance(it, dict):
                continue
            if isinstance(it.get("item"), list):
                sub_p = f"{prefix}_{it.get('name', '')}".strip("_")
                _walk_items(it["item"], sub_p)
                continue
            req = it.get("request")
            if not isinstance(req, dict):
                continue
            method = str(req.get("method") or "GET").upper()
            url_obj = req.get("url")
            raw_url = url_obj if isinstance(url_obj, str) else str((url_obj or {}).get("raw") or "")
            raw_url = raw_url.strip()
            path_str = "/"
            q_params: list[dict[str, Any]] = []
            if raw_url.startswith(("http://", "https://")):
                sp = urllib.parse.urlsplit(raw_url)
                base_u = f"{sp.scheme}://{sp.netloc}"
                if base_u not in urls:
                    urls.append(base_u)
                path_str = sp.path or "/"
                for qk, qv in urllib.parse.parse_qsl(sp.query, keep_blank_values=True):
                    q_params.append({"name": qk, "in": "query", "type": "string", "default": qv})
            elif isinstance(url_obj, dict) and isinstance(url_obj.get("path"), list):
                path_str = "/" + "/".join(str(p).strip("/") for p in url_obj["path"] if str(p).strip("/"))
                for q in (url_obj.get("query") or []):
                    if isinstance(q, dict) and q.get("key") and not q.get("disabled"):
                        q_params.append(
                            {
                                "name": str(q["key"]),
                                "in": "query",
                                "type": "string",
                                "description": str(q.get("description") or ""),
                                "default": q.get("value"),
                            }
                        )
            elif raw_url:
                idx_sl = raw_url.find("/")
                path_str = raw_url[idx_sl:] if idx_sl >= 0 else f"/{raw_url}"

            for h in (req.get("header") or []):
                if isinstance(h, dict) and h.get("key") and not h.get("disabled"):
                    hk = str(h["key"]).strip()
                    hv = str(h.get("value") or "").strip()
                    if hk.lower() == "authorization" and hv.lower().startswith("bearer "):
                        auth_token = auth_token or hv[7:].strip()
                    elif hk.lower() not in ("content-type", "content-length"):
                        common_headers.setdefault(hk, hv)

            sample_body: Any = None
            body_obj = req.get("body")
            if isinstance(body_obj, dict):
                bmode = body_obj.get("mode")
                if bmode == "raw" and body_obj.get("raw"):
                    try:
                        sample_body = json.loads(str(body_obj["raw"]))
                    except Exception:
                        sample_body = str(body_obj["raw"])
                elif bmode in ("urlencoded", "formdata") and isinstance(body_obj.get(bmode), list):
                    sample_body = {
                        str(f["key"]): f.get("value", "")
                        for f in body_obj[bmode]
                        if isinstance(f, dict) and f.get("key") and not f.get("disabled")
                    }

            ep_name = str(it.get("name") or f"{method}_{path_str}")
            raw_eps.append(
                {
                    "operation_id": sanitize_operation_id(f"{prefix}_{ep_name}" if prefix else ep_name),
                    "method": method,
                    "path": path_str,
                    "summary": ep_name[:140],
                    "description": str(req.get("description") or "")[:300],
                    "parameters": q_params,
                    "sample_body": sample_body,
                }
            )

    _walk_items(doc.get("item") or [])
    endpoints = normalize_service_endpoints(raw_eps)
    return {
        "detected_format": "postman",
        "suggested_id": sanitize_operation_id(title, fallback="postman_svc")[:28],
        "title": title,
        "description": desc,
        "urls": urls,
        "auth_token": auth_token,
        "headers": common_headers,
        "endpoints": endpoints,
    }


def compile_endpoints_to_mcp_tools(
    service_id: str,
    service_title: str,
    endpoints: list[dict[str, Any]] | None,
    *,
    always_include_generic_if_empty: bool = False,
) -> list[dict[str, Any]]:
    """将服务的结构化 HTTP 端点编译为标准 MCP Tool JSON Schema 列表。"""
    sid = sanitize_operation_id(service_id, fallback="svc")
    norm_eps = normalize_service_endpoints(endpoints or [])
    tools: list[dict[str, Any]] = []
    for ep in norm_eps:
        tool_name = f"{sid}__{ep['operation_id']}"[:64]
        props: dict[str, Any] = {}
        required: list[str] = []
        for p in ep.get("parameters") or []:
            pname = p["name"]
            p_schema: dict[str, Any] = {
                "type": p.get("type") or "string",
                "description": p.get("description") or f"{p.get('in', 'query')} 参数 {pname}",
            }
            if p.get("default") is not None:
                p_schema["default"] = p["default"]
            props[pname] = p_schema
            if p.get("required") and pname not in required:
                required.append(pname)

        body_schema = ep.get("request_body_schema")
        if isinstance(body_schema, dict) and isinstance(body_schema.get("properties"), dict):
            for bk, bv in body_schema["properties"].items():
                if bk not in props:
                    props[bk] = bv if isinstance(bv, dict) else {"type": "string"}
            for br in (body_schema.get("required") or []):
                if isinstance(br, str) and br in props and br not in required:
                    required.append(br)
        elif ep["method"] in {"POST", "PUT", "PATCH"}:
            props.setdefault(
                "body",
                {
                    "type": "object",
                    "description": "JSON 请求体对象",
                },
            )

        desc_parts = [f"[{service_title}] {ep.get('summary') or ep['path']} ({ep['method']} {ep['path']})"]
        if ep.get("description") and ep["description"] != ep.get("summary"):
            desc_parts.append(ep["description"])
        input_schema: dict[str, Any] = {"type": "object", "properties": props}
        if required:
            input_schema["required"] = required
        tools.append(
            {
                "name": tool_name,
                "description": " — ".join(desc_parts)[:450],
                "inputSchema": input_schema,
                "_endpoint": ep,
            }
        )

    if not tools and always_include_generic_if_empty:
        tools.append(
            {
                "name": f"{sid}__request"[:64],
                "description": f"调用外部服务「{service_title}」（{service_id}）的任意 HTTP 接口路径与参数",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "method": {
                            "type": "string",
                            "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"],
                            "default": "POST",
                            "description": "HTTP 请求方法",
                        },
                        "path": {
                            "type": "string",
                            "default": "/",
                            "description": "服务内相对接口路径（如 /v1/query）",
                        },
                        "query": {
                            "type": "object",
                            "description": "可选 URL 查询参数字典",
                        },
                        "body": {
                            "type": "object",
                            "description": "可选 JSON 请求体对象",
                        },
                    },
                    "required": ["path"],
                },
            }
        )
    return tools


def strip_internal_mcp_tool_fields(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in t.items() if not k.startswith("_")} for t in tools]


def build_endpoint_invocation_from_args(
    service_id: str,
    endpoints: list[dict[str, Any]] | None,
    tool_name: str,
    args: dict[str, Any],
) -> tuple[str, str, dict[str, str], dict[str, str], Any]:
    """根据 MCP 工具调用入参还原 (method, sub_path, query_params, extra_headers, json_body)。"""
    sid = sanitize_operation_id(service_id, fallback="svc")
    if tool_name == f"{sid}__request"[:64]:
        method = str(args.get("method") or "POST").strip().upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            method = "POST"
        path = str(args.get("path") or "/").strip()
        if not path.startswith("/"):
            path = "/" + path
        raw_q = args.get("query")
        query = {str(k): str(v) for k, v in raw_q.items() if v is not None} if isinstance(raw_q, dict) else {}
        body = args.get("body") if method not in {"GET", "HEAD"} else None
        return method, path, query, {}, body

    compiled = compile_endpoints_to_mcp_tools(service_id, service_id, endpoints or [])
    matched = next((t.get("_endpoint") for t in compiled if t["name"] == tool_name), None)
    if not isinstance(matched, dict):
        raise LookupError(f"未找到端点工具定义: {tool_name}")

    method = matched["method"]
    path_tpl = matched["path"]
    consumed_keys: set[str] = set()
    query_out: dict[str, str] = {}
    hdr_out: dict[str, str] = {}

    def _sub_path(m: re.Match[str]) -> str:
        vname = (m.group(1) or m.group(2) or "").strip()
        consumed_keys.add(vname)
        val = args.get(vname, "")
        return urllib.parse.quote(str(val), safe="")

    resolved_path = _TEMPLATE_VAR_RE.sub(_sub_path, path_tpl)

    for p in matched.get("parameters") or []:
        pname = p["name"]
        pin = p.get("in", "query")
        if pin == "path":
            consumed_keys.add(pname)
            continue
        val = args.get(pname, p.get("default"))
        consumed_keys.add(pname)
        if val is None:
            continue
        if pin == "header":
            hdr_out[pname] = str(val)
        else:
            query_out[pname] = str(val)

    json_body: Any = None
    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        if "body" in args and isinstance(args["body"], (dict, list)) and len(args) - len(consumed_keys) == 1:
            json_body = args["body"]
        else:
            rem = {k: v for k, v in args.items() if k not in consumed_keys}
            if rem:
                json_body = rem
            elif isinstance(matched.get("sample_body"), dict):
                json_body = dict(matched["sample_body"])
    return method, resolved_path, query_out, hdr_out, json_body


def extract_json_path(data: Any, dot_path: str) -> Any:
    p = str(dot_path or "").strip()
    if not p:
        return data
    cur = data
    for seg in p.split("."):
        key = seg.strip()
        if not key:
            continue
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list) and key.isdigit():
            idx = int(key)
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                return data
        else:
            return data
    return cur


class CapabilityBindingStore:
    """平台 6 大标准能力槽运行时动态重绑配置存储（ConfigStore JSON）。"""

    def __init__(self, engine):
        self.engine = engine
        self.conf = ConfigStore(engine)

    def _load_raw(self) -> dict[str, dict[str, Any]]:
        self.conf.ensure()
        raw = self.conf.get_all().get(CAPABILITY_BINDINGS_KEY) or "{}"
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {}
        return parsed if isinstance(parsed, dict) else {}

    def list_bindings(self) -> list[dict[str, Any]]:
        saved = self._load_raw()
        out: list[dict[str, Any]] = []
        for spec in CAPABILITY_SLOT_SPECS:
            slot_id = spec["slot_id"]
            ov = saved.get(slot_id) if isinstance(saved.get(slot_id), dict) else {}
            ttype = str(ov.get("target_type") or spec["default_target_type"]).strip().lower()
            if ttype not in ("service", "model_tier") or (ttype == "model_tier" and not spec["supports_model_tier"]):
                ttype = spec["default_target_type"]
            raw_mtier = str(ov.get("model_tier") or "").strip()
            if not raw_mtier or raw_mtier == "dsh-vl":
                raw_mtier = str(spec.get("default_model_tier") or "dsh-fast")
            out.append(
                {
                    "slot_id": slot_id,
                    "title": spec["title"],
                    "description": spec["description"],
                    "supports_model_tier": bool(spec["supports_model_tier"]),
                    "target_type": ttype,
                    "service_id": str(ov.get("service_id") or spec["default_service_id"]).strip().lower(),
                    "model_tier": raw_mtier,
                    "path": str(ov.get("path") or spec["default_path"]).strip(),
                    "method": str(ov.get("method") or spec["default_method"]).strip().upper(),
                    "prompt": str(ov.get("prompt") or spec.get("default_prompt") or "").strip()[:1000],
                    "response_text_field": str(ov.get("response_text_field") or "").strip()[:120],
                    "customized": bool(ov),
                }
            )
        return out

    def get_binding(self, slot_id: str) -> dict[str, Any] | None:
        target = str(slot_id or "").strip().lower()
        return next((b for b in self.list_bindings() if b["slot_id"] == target), None)

    def save_bindings(self, actor: str, updates: dict[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(updates, dict):
            raise ValueError("能力槽绑定配置必须是 JSON 对象")
        spec_map = {s["slot_id"]: s for s in CAPABILITY_SLOT_SPECS}
        cur = self._load_raw()
        for slot_id, raw_cfg in updates.items():
            sid = str(slot_id or "").strip().lower()
            if sid not in spec_map:
                raise ValueError(f"未知的平台标准能力槽: {sid}")
            if raw_cfg is None or raw_cfg == {}:
                cur.pop(sid, None)
                continue
            if not isinstance(raw_cfg, dict):
                raise ValueError(f"能力槽 {sid} 配置格式错误")
            spec = spec_map[sid]
            ttype = str(raw_cfg.get("target_type") or spec["default_target_type"]).strip().lower()
            if ttype == "model_tier" and not spec["supports_model_tier"]:
                raise ValueError(f"能力槽「{spec['title']}」不支持直接绑定语言/视觉大模型档位")
            if ttype not in ("service", "model_tier"):
                raise ValueError("target_type 仅支持 service 或 model_tier")
            path_val = str(raw_cfg.get("path") or spec["default_path"]).strip()
            if not path_val.startswith("/"):
                path_val = "/" + path_val
            method_val = str(raw_cfg.get("method") or spec["default_method"]).strip().upper()
            if method_val not in {"GET", "POST", "PUT"}:
                method_val = "POST"
            cur[sid] = {
                "target_type": ttype,
                "service_id": str(raw_cfg.get("service_id") or spec["default_service_id"]).strip().lower()[:32],
                "model_tier": str(raw_cfg.get("model_tier") or spec.get("default_model_tier") or "dsh-fast").strip()[:64],
                "path": path_val[:240],
                "method": method_val,
                "prompt": str(raw_cfg.get("prompt") or spec.get("default_prompt") or "").strip()[:1000],
                "response_text_field": str(raw_cfg.get("response_text_field") or "").strip()[:120],
            }
        self.conf.set(
            str(actor or "admin")[:120],
            CAPABILITY_BINDINGS_KEY,
            json.dumps(cur, ensure_ascii=False),
        )
        return self.list_bindings()


async def execute_vision_ocr_via_model_tier(
    *,
    client: httpx.AsyncClient,
    llm_gateway_url: str,
    llm_gateway_key: str,
    model_tier: str,
    filename: str,
    file_bytes: bytes,
    mime_type: str,
    prompt: str = "",
    exact_dispatch_fn: Any = None,
) -> tuple[int, dict[str, Any]]:
    """当 vision_ocr 能力槽绑定至多模态视觉模型档位（如 dsh-vl）时，通过标准 OpenAI Vision image_url 完成图片 OCR。"""
    if not file_bytes:
        return 400, {"ok": False, "error": "待识别图片字节内容为空"}
    b64_img = base64.b64encode(file_bytes).decode("ascii")
    eff_mime = mime_type if mime_type.startswith("image/") else "image/png"
    eff_prompt = (
        prompt.strip()
        or "请精确识别并输出图片中的全部文字与表格（保持原有段落与 Markdown 表格结构，不要添加多余解释）。"
    )
    payload = {
        "model": model_tier or "dsh-fast",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": eff_prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{eff_mime};base64,{b64_img}"}},
                ],
            }
        ],
        "temperature": 0.0,
    }
    if exact_dispatch_fn is not None:
        exact_res = await exact_dispatch_fn(payload)
        resp = exact_res.get("response")
        if resp is None:
            err_msg = str(exact_res.get("error") or f"调用多模态视觉模型档位 {model_tier} 失败")
            return 502, {"ok": False, "error": scrub_secrets(err_msg)}
    else:
        gw_base = str(llm_gateway_url or "http://model-gateway:4000/v1").rstrip("/")
        if not gw_base.endswith("/v1"):
            gw_base = f"{gw_base}/v1"
        hdrs = {"Content-Type": "application/json"}
        if llm_gateway_key:
            hdrs["Authorization"] = f"Bearer {llm_gateway_key}"
        try:
            resp = await client.post(f"{gw_base}/chat/completions", json=payload, headers=hdrs, timeout=90.0)
        except httpx.HTTPError as exc:
            return 502, {"ok": False, "error": f"调用多模态视觉模型档位 {model_tier} 失败：{scrub_secrets(str(exc))}"}
    if resp.status_code >= 400:
        return resp.status_code, {
            "ok": False,
            "error": f"多模态视觉模型档位 {model_tier} 返回 HTTP {resp.status_code}: {scrub_secrets(resp.text[:300])}",
        }
    try:
        data = resp.json()
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
        text_out = str(msg.get("content") or "").strip()
    except Exception:
        text_out = resp.text.strip()
    return 200, {
        "ok": True,
        "filename": filename,
        "provider": f"model_tier:{model_tier}",
        "model": model_tier,
        "text": text_out,
        "markdown": text_out,
    }


async def execute_admin_api_client_proxy(
    *,
    client: httpx.AsyncClient,
    method: str,
    target_url: str,
    headers: dict[str, str] | None,
    query: dict[str, Any] | None,
    body_bytes: bytes | None,
    validate_url_fn,
    stored_auth_token: str = "",
    stored_headers: dict[str, str] | None = None,
    timeout_sec: float = 30.0,
) -> dict[str, Any]:
    """管理员专属 Scalar API Client SSRF 安全调试代理执行器（内存代注已存密钥，响应零密钥泄漏）。"""
    clean_method = str(method or "GET").strip().upper()
    if clean_method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
        raise ValueError(f"不支持的 HTTP 方法: {clean_method}")

    parsed = urllib.parse.urlsplit(str(target_url or "").strip())
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("请输入以 http:// 或 https:// 开头的完整请求地址")
    origin_and_base = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    validate_url_fn(origin_and_base)

    merged_query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if isinstance(query, dict):
        for qk, qv in query.items():
            if qv is not None and str(qk).strip():
                merged_query.append((str(qk).strip(), str(qv)))
    final_url = urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path or "/", urllib.parse.urlencode(merged_query), "")
    )

    out_headers: dict[str, str] = {}
    secret_values: list[str] = []
    if isinstance(stored_headers, dict):
        for sk, sv in stored_headers.items():
            if str(sk).strip() and sv is not None:
                out_headers[str(sk).strip()] = str(sv)
                secret_values.append(str(sv))

    if isinstance(headers, dict):
        for hk, hv in headers.items():
            ck = str(hk or "").strip()
            if not ck or ck.lower() in {"host", "content-length", "connection"}:
                continue
            # Scalar 代理转发约定头自动还原
            if ck.lower() == "x-scalar-cookie":
                ck = "Cookie"
            sv = str(hv if hv is not None else "").strip()
            if sv in ("******", "Bearer ******", "") and any(k.lower() == ck.lower() for k in out_headers):
                continue
            if sv and sv != "******":
                # 覆盖同名已存头
                for existing_k in list(out_headers.keys()):
                    if existing_k.lower() == ck.lower():
                        out_headers.pop(existing_k, None)
                out_headers[ck] = sv

    if stored_auth_token:
        secret_values.append(stored_auth_token)
        has_auth = any(k.lower() == "authorization" for k in out_headers)
        if not has_auth:
            out_headers["Authorization"] = f"Bearer {stored_auth_token}"

    eff_timeout = max(1.0, min(120.0, float(timeout_sec or 30.0)))
    t0 = time.monotonic()
    try:
        resp = await client.request(
            clean_method,
            final_url,
            headers=out_headers,
            content=body_bytes if clean_method not in {"GET", "HEAD"} else None,
            timeout=eff_timeout,
        )
    except httpx.HTTPError as exc:
        ms = int((time.monotonic() - t0) * 1000)
        err_msg = scrub_secrets(str(exc))
        for sec in secret_values:
            if sec and len(sec) >= 4:
                err_msg = err_msg.replace(sec, "[REDACTED]")
        return {
            "ok": False,
            "status_code": 502,
            "ms": ms,
            "url": final_url,
            "method": clean_method,
            "content_type": "application/json",
            "headers": {},
            "body_text": json.dumps({"error": f"上游请求连接失败：{err_msg[:300]}"}, ensure_ascii=False),
            "body_bytes": b"",
            "error": err_msg[:300],
        }

    ms = int((time.monotonic() - t0) * 1000)
    safe_resp_headers = {
        k: v
        for k, v in resp.headers.items()
        if k.lower() not in {*_SENSITIVE_REQ_HEADERS, "transfer-encoding", "content-encoding", "content-length"}
    }
    raw_content = resp.content[: 2 * 1024 * 1024]  # 上限 2MB 调试预览防爆内存
    ctype = resp.headers.get("content-type", "application/octet-stream")
    body_text = raw_content.decode("utf-8", errors="replace")
    return {
        "ok": 200 <= resp.status_code < 400,
        "status_code": resp.status_code,
        "ms": ms,
        "url": final_url,
        "method": clean_method,
        "content_type": ctype,
        "headers": safe_resp_headers,
        "body_text": body_text,
        "body_bytes": raw_content,
    }


def build_single_service_openapi_spec(defn: dict[str, Any], *, server_url: str = "") -> dict[str, Any]:
    """将单个外部服务（或模型节点）动态组装为 OpenAPI 3.1 文档，供内嵌离线 @scalar/api-client 即时加载调试。"""
    sid = str(defn.get("id") or "draft-service")
    title = str(defn.get("title") or sid)
    urls = [str(u).strip().rstrip("/") for u in (defn.get("urls") or []) if str(u).strip()]
    primary_server = (server_url or (urls[0] if urls else "http://example.intranet")).rstrip("/")
    servers = [{"url": u} for u in (urls or [primary_server])]

    endpoints = normalize_service_endpoints(defn.get("endpoints") or [])
    if not endpoints:
        hp = str(defn.get("health_path") or "/healthz")
        endpoints = normalize_service_endpoints(
            [
                {
                    "operation_id": "health_check",
                    "method": "GET",
                    "path": hp if hp.startswith("/") else f"/{hp}",
                    "summary": "健康检查探针",
                }
            ]
        )

    paths: dict[str, dict[str, Any]] = {}
    for ep in endpoints:
        p = ep["path"]
        m_low = ep["method"].lower()
        op_obj: dict[str, Any] = {
            "operationId": ep["operation_id"],
            "summary": ep.get("summary") or f"{ep['method']} {p}",
            "description": ep.get("description") or "",
            "tags": [title],
            "responses": {"200": {"description": "上游服务响应"}},
        }
        if ep.get("parameters"):
            op_obj["parameters"] = [
                {
                    "name": prm["name"],
                    "in": prm.get("in", "query"),
                    "required": bool(prm.get("required") or prm.get("in") == "path"),
                    "description": prm.get("description") or "",
                    "schema": {
                        "type": prm.get("type") or "string",
                        **({"default": prm["default"]} if prm.get("default") is not None else {}),
                    },
                }
                for prm in ep["parameters"]
            ]
        if ep["method"] in {"POST", "PUT", "PATCH"}:
            ctype = ep.get("content_type") or "application/json"
            media_entry: dict[str, Any] = {
                "schema": ep.get("request_body_schema") or {"type": "object"},
            }
            if ep.get("sample_body") is not None:
                media_entry["example"] = ep["sample_body"]
            op_obj["requestBody"] = {"required": False, "content": {ctype: media_entry}}
        paths.setdefault(p, {})[m_low] = op_obj

    return {
        "openapi": "3.1.0",
        "info": {
            "title": title,
            "version": "1.0.0",
            "description": str(defn.get("description") or "通过平台 SSRF 安全代理在线发包调试（已存掩码凭据由服务端内存自动注入）。"),
        },
        "servers": servers,
        "paths": paths,
    }
