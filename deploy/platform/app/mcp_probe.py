"""标准 MCP (Model Context Protocol 2025-03-26) 探测与调试引擎。

支持三大标准传输协议：
1. Streamable HTTP（2025-03-26 单端点 POST + Mcp-Session-Id，兼容 application/json 与 text/event-stream）；
2. Legacy SSE（GET 事件流握手获取 event: endpoint 投递地址 + POST JSON-RPC 2.0 异步消息回传）；
3. stdio 本地进程（换行分隔 JSON-RPC 2.0，仅注入最小安全基线环境变量，严格剥离控制面敏感密钥）。

同时支持发现与在线调试 MCP 三大原语：Tools / Resources / Prompts。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Callable
from typing import Any
import urllib.parse

import httpx

MCP_PROTOCOL_VERSION = "2025-03-26"

_SAFE_STDIO_BASE_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "USER",
    "TZ",
)

_FORBIDDEN_STDIO_ENV_KEYS: frozenset[str] = frozenset(
    {
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "NODE_OPTIONS",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "BASH_ENV",
        "ENV",
        "JUPYTERHUB_API_TOKEN",
        "DSH_PLATFORM_API_TOKEN",
        "DSH_SERVICE_TOKEN",
        "DSH_PLATFORM_SECRET",
        "LITELLM_MASTER_KEY",
        "DATABASE_URL",
    }
)


def parse_mcp_rpc_body(resp: httpx.Response) -> dict | None:
    """兼容解析 Streamable-HTTP MCP 返回的 application/json 或 text/event-stream (SSE) JSON-RPC 报文。"""
    ctype = (resp.headers.get("content-type") or "").lower()
    text_body = resp.text or ""
    if "event-stream" in ctype or text_body.lstrip().startswith(("event:", "data:")):
        last_obj = None
        for line in text_body.splitlines():
            s = line.strip()
            if s.startswith("data:"):
                raw_json = s[5:].strip()
                if not raw_json or raw_json == "[DONE]":
                    continue
                try:
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, dict):
                        last_obj = parsed
                except Exception:
                    continue
        return last_obj
    try:
        parsed = resp.json()
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _normalize_tools(raw_tools: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_tools, list):
        return out
    for t in raw_tools[:60]:
        if isinstance(t, dict) and t.get("name"):
            out.append(
                {
                    "name": str(t.get("name") or "")[:120],
                    "description": str(t.get("description") or "")[:400],
                    "inputSchema": (
                        t.get("inputSchema")
                        if isinstance(t.get("inputSchema"), dict)
                        else {"type": "object", "properties": {}}
                    ),
                }
            )
    return out


def _normalize_resources(raw_res: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_res, list):
        return out
    for r in raw_res[:60]:
        if isinstance(r, dict) and r.get("uri"):
            out.append(
                {
                    "uri": str(r.get("uri") or "")[:400],
                    "name": str(r.get("name") or r.get("uri") or "")[:120],
                    "description": str(r.get("description") or "")[:400],
                    "mimeType": str(r.get("mimeType") or "")[:120],
                }
            )
    return out


def _normalize_prompts(raw_prompts: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_prompts, list):
        return out
    for p in raw_prompts[:60]:
        if isinstance(p, dict) and p.get("name"):
            args_out = []
            for a in (p.get("arguments") or [])[:20]:
                if isinstance(a, dict) and a.get("name"):
                    args_out.append(
                        {
                            "name": str(a.get("name") or "")[:80],
                            "description": str(a.get("description") or "")[:300],
                            "required": bool(a.get("required")),
                        }
                    )
            out.append(
                {
                    "name": str(p.get("name") or "")[:120],
                    "description": str(p.get("description") or "")[:400],
                    "arguments": args_out,
                }
            )
    return out


def parse_mcp_servers_json(raw_obj: dict) -> list[dict]:
    """将标准 {"mcpServers": {...}} 或单个 MCP 服务配置解析为多服务归一化数组（支持 streamable-http / sse / stdio）。"""
    if not isinstance(raw_obj, dict):
        return []
    if isinstance(raw_obj.get("mcpServers"), dict):
        servers_map = raw_obj["mcpServers"]
    elif any(k in raw_obj for k in ("url", "serverUrl", "command")):
        servers_map = {str(raw_obj.get("name") or raw_obj.get("title") or "mcp-server"): raw_obj}
    else:
        return []

    out: list[dict] = []
    for srv_key, srv_cfg in servers_map.items():
        if not isinstance(srv_cfg, dict):
            continue
        key_clean = str(srv_key or "mcp-server").strip()
        title = str(srv_cfg.get("title") or srv_cfg.get("name") or key_clean or "MCP 连接器").strip()[:80]
        desc = str(srv_cfg.get("description") or "").strip()[:300]
        raw_type = str(srv_cfg.get("transport") or srv_cfg.get("type") or "").strip().lower()
        srv_url = str(srv_cfg.get("url") or srv_cfg.get("serverUrl") or "").strip()
        cmd = str(srv_cfg.get("command") or "").strip()

        if cmd and not srv_url:
            raw_args = srv_cfg.get("args")
            args = [str(a) for a in raw_args if a is not None][:32] if isinstance(raw_args, list) else []
            raw_env = srv_cfg.get("env")
            env = (
                {str(k).strip(): str(v) for k, v in raw_env.items() if str(k).strip()}
                if isinstance(raw_env, dict)
                else {}
            )
            out.append(
                {
                    "key": key_clean,
                    "title": title,
                    "description": desc or f"由 mcpServers JSON 导入的 stdio 连接器（{cmd}）",
                    "transport": "stdio",
                    "command": cmd,
                    "args": args,
                    "env": env,
                    "cwd": str(srv_cfg.get("cwd") or "").strip()[:240],
                }
            )
        elif srv_url:
            if raw_type == "sse" or (not raw_type and srv_url.rstrip("/").lower().endswith("/sse")):
                transport = "sse"
            else:
                transport = "streamable-http"
            raw_hdrs = srv_cfg.get("headers")
            headers = (
                {str(k).strip(): str(v) for k, v in raw_hdrs.items() if str(k).strip()}
                if isinstance(raw_hdrs, dict)
                else {}
            )
            out.append(
                {
                    "key": key_clean,
                    "title": title,
                    "description": desc or f"由 mcpServers JSON 导入的标准 {transport} 连接器",
                    "transport": transport,
                    "url": srv_url,
                    "headers": headers,
                }
            )
    return out


async def probe_mcp_http(
    *,
    url: str,
    headers: dict[str, str] | None = None,
    transport: str = "streamable-http",
    call_tool: dict | None = None,
    read_resource: dict | None = None,
    get_prompt: dict | None = None,
    url_validator: Callable[[str], tuple[bool, int, str]] | None = None,
    timeout_sec: float = 25.0,
) -> dict:
    """探测并按需调用 Streamable HTTP 或 Legacy SSE MCP 服务。"""
    clean_transport = "sse" if str(transport or "").strip().lower() == "sse" else "streamable-http"
    extra_hdrs = dict(headers or {})
    if clean_transport == "sse":
        return await _probe_mcp_legacy_sse(
            url=url,
            headers=extra_hdrs,
            call_tool=call_tool,
            read_resource=read_resource,
            get_prompt=get_prompt,
            url_validator=url_validator,
            timeout_sec=timeout_sec,
        )
    return await _probe_mcp_streamable_http(
        url=url,
        headers=extra_hdrs,
        call_tool=call_tool,
        read_resource=read_resource,
        get_prompt=get_prompt,
        timeout_sec=timeout_sec,
    )


async def _probe_mcp_streamable_http(
    *,
    url: str,
    headers: dict[str, str],
    call_tool: dict | None = None,
    read_resource: dict | None = None,
    get_prompt: dict | None = None,
    timeout_sec: float = 25.0,
) -> dict:
    req_headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        **headers,
    }
    t0 = time.monotonic()
    tools_out: list[dict] = []
    resources_out: list[dict] = []
    prompts_out: list[dict] = []
    server_info: dict = {}
    protocol_ver = MCP_PROTOCOL_VERSION
    call_result: dict | None = None
    resource_result: dict | None = None
    prompt_result: dict | None = None

    async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False) as cli:
        init_resp = await cli.post(
            url,
            headers=req_headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "dsh-mcp-inspector", "version": "2.0.0"},
                },
            },
        )
        if init_resp.status_code in (401, 403):
            raise PermissionError(f"目标连接器鉴权未通过（HTTP {init_resp.status_code}），请检查鉴权请求头")
        if init_resp.status_code >= 400:
            raise ConnectionError(f"目标连接器握手返回异常状态（HTTP {init_resp.status_code}）")

        init_json = parse_mcp_rpc_body(init_resp) or {}
        if isinstance(init_json.get("error"), dict):
            raise ValueError(f"MCP 初始化返回错误：{init_json['error'].get('message') or init_json['error']}")
        init_res = init_json.get("result") if isinstance(init_json.get("result"), dict) else {}
        if init_res.get("protocolVersion"):
            protocol_ver = str(init_res["protocolVersion"])[:40]
        if isinstance(init_res.get("serverInfo"), dict):
            server_info = {
                "name": str(init_res["serverInfo"].get("name") or "")[:80],
                "version": str(init_res["serverInfo"].get("version") or "")[:40],
            }

        sess_id = init_resp.headers.get("mcp-session-id") or init_resp.headers.get("Mcp-Session-Id")
        follow_headers = {**req_headers, **({"Mcp-Session-Id": sess_id} if sess_id else {})}
        try:
            await cli.post(
                url,
                headers=follow_headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )
        except httpx.HTTPError:
            pass

        async def _rpc_post(rpc_id: int, method: str, params: dict) -> tuple[int, dict | None, str]:
            r = await cli.post(
                url,
                headers=follow_headers,
                json={"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params},
            )
            return r.status_code, parse_mcp_rpc_body(r), r.text

        st_t, body_t, _ = await _rpc_post(2, "tools/list", {})
        if st_t < 400 and isinstance(body_t, dict) and isinstance(body_t.get("result"), dict):
            tools_out = _normalize_tools(body_t["result"].get("tools"))

        try:
            st_r, body_r, _ = await _rpc_post(3, "resources/list", {})
            if st_r < 400 and isinstance(body_r, dict) and isinstance(body_r.get("result"), dict):
                resources_out = _normalize_resources(body_r["result"].get("resources"))
        except httpx.HTTPError:
            pass

        try:
            st_p, body_p, _ = await _rpc_post(4, "prompts/list", {})
            if st_p < 400 and isinstance(body_p, dict) and isinstance(body_p.get("result"), dict):
                prompts_out = _normalize_prompts(body_p["result"].get("prompts"))
        except httpx.HTTPError:
            pass

        if isinstance(call_tool, dict) and str(call_tool.get("name") or "").strip():
            cname = str(call_tool["name"]).strip()
            cargs = call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {}
            st_c, body_c, raw_c = await _rpc_post(5, "tools/call", {"name": cname, "arguments": cargs})
            call_result = _extract_rpc_outcome(st_c, body_c, raw_c)

        if isinstance(read_resource, dict) and str(read_resource.get("uri") or "").strip():
            ruri = str(read_resource["uri"]).strip()
            st_rr, body_rr, raw_rr = await _rpc_post(6, "resources/read", {"uri": ruri})
            resource_result = _extract_rpc_outcome(st_rr, body_rr, raw_rr)

        if isinstance(get_prompt, dict) and str(get_prompt.get("name") or "").strip():
            pname = str(get_prompt["name"]).strip()
            pargs = get_prompt.get("arguments") if isinstance(get_prompt.get("arguments"), dict) else {}
            st_gp, body_gp, raw_gp = await _rpc_post(7, "prompts/get", {"name": pname, "arguments": pargs})
            prompt_result = _extract_rpc_outcome(st_gp, body_gp, raw_gp)

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    ok_flag = True
    for outcome in (call_result, resource_result, prompt_result):
        if outcome is not None and bool(outcome.get("isError")):
            ok_flag = False
    return {
        "ok": ok_flag,
        "ms": elapsed_ms,
        "transport": "streamable-http",
        "protocol_version": protocol_ver,
        "server_info": server_info,
        "tool_count": len(tools_out),
        "tools": tools_out,
        "resources": resources_out,
        "prompts": prompts_out,
        **({"call_result": call_result} if call_result is not None else {}),
        **({"resource_result": resource_result} if resource_result is not None else {}),
        **({"prompt_result": prompt_result} if prompt_result is not None else {}),
    }


async def _probe_mcp_legacy_sse(
    *,
    url: str,
    headers: dict[str, str],
    call_tool: dict | None = None,
    read_resource: dict | None = None,
    get_prompt: dict | None = None,
    url_validator: Callable[[str], tuple[bool, int, str]] | None = None,
    timeout_sec: float = 25.0,
) -> dict:
    """真实 Legacy SSE MCP 握手：GET SSE 流 -> 提取 event: endpoint -> POST JSON-RPC 并异步关联 SSE message 响应。"""
    t0 = time.monotonic()
    sse_headers = {"Accept": "text/event-stream", **headers}
    post_headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", **headers}

    endpoint_future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    pending_rpc: dict[int, asyncio.Future[dict]] = {}
    reader_task: asyncio.Task | None = None

    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=10.0), follow_redirects=False) as cli:
        async with cli.stream("GET", url, headers=sse_headers) as sse_resp:
            if sse_resp.status_code in (401, 403):
                raise PermissionError(f"目标 SSE 连接器鉴权未通过（HTTP {sse_resp.status_code}）")
            if sse_resp.status_code >= 400:
                raise ConnectionError(f"SSE 建连失败（HTTP {sse_resp.status_code}）")

            async def _pump_sse() -> None:
                cur_event = "message"
                data_lines: list[str] = []

                def _flush() -> None:
                    nonlocal cur_event, data_lines
                    if not data_lines:
                        cur_event = "message"
                        return
                    payload_txt = "\n".join(data_lines).strip()
                    ev_name = cur_event
                    cur_event = "message"
                    data_lines = []
                    if ev_name == "endpoint":
                        if payload_txt and not endpoint_future.done():
                            endpoint_future.set_result(payload_txt)
                        return
                    if not payload_txt:
                        return
                    try:
                        msg = json.loads(payload_txt)
                    except Exception:
                        return
                    if isinstance(msg, dict) and msg.get("id") in pending_rpc:
                        fut = pending_rpc.pop(msg["id"], None)
                        if fut and not fut.done():
                            fut.set_result(msg)

                try:
                    async for raw_line in sse_resp.aiter_lines():
                        line = raw_line.rstrip("\r")
                        if not line:
                            _flush()
                            continue
                        if line.startswith(":"):
                            continue
                        if line.startswith("event:"):
                            cur_event = line[6:].strip() or "message"
                        elif line.startswith("data:"):
                            val_part = line[5:]
                            data_lines.append(val_part[1:] if val_part.startswith(" ") else val_part)
                    _flush()
                except Exception as exc:
                    if not endpoint_future.done():
                        endpoint_future.set_exception(exc)
                    for fut in list(pending_rpc.values()):
                        if not fut.done():
                            fut.set_exception(exc)
                finally:
                    eof_err = ConnectionError("SSE 连接已关闭，未收到预期响应")
                    if not endpoint_future.done():
                        endpoint_future.set_exception(eof_err)
                    for fut in list(pending_rpc.values()):
                        if not fut.done():
                            fut.set_exception(eof_err)

            reader_task = asyncio.create_task(_pump_sse())
            try:
                try:
                    ep_raw = await asyncio.wait_for(endpoint_future, timeout=min(10.0, timeout_sec))
                except asyncio.TimeoutError as exc:
                    raise ConnectionError("SSE 握手超时：服务端未返回 event: endpoint 消息投递地址") from exc

                post_url = urllib.parse.urljoin(url, ep_raw.strip())
                src_p = urllib.parse.urlparse(url)
                dst_p = urllib.parse.urlparse(post_url)
                src_port = src_p.port or (443 if src_p.scheme == "https" else 80)
                dst_port = dst_p.port or (443 if dst_p.scheme == "https" else 80)
                if (
                    dst_p.scheme not in ("http", "https")
                    or dst_p.scheme != src_p.scheme
                    or (dst_p.hostname or "").lower() != (src_p.hostname or "").lower()
                    or dst_port != src_port
                ):
                    raise PermissionError("SSE 返回的投递地址必须与初始 SSE 地址保持同源（协议/主机/端口一致）")
                if url_validator is not None:
                    ok_ep, _code_ep, reason_ep = url_validator(post_url)
                    if not ok_ep:
                        raise PermissionError(f"SSE 返回的投递地址被安全策略拦截：{reason_ep}")

                async def _sse_rpc(rpc_id: int, method: str, params: dict) -> dict:
                    fut: asyncio.Future[dict] = asyncio.get_running_loop().create_future()
                    pending_rpc[rpc_id] = fut
                    try:
                        pr = await cli.post(
                            post_url,
                            headers=post_headers,
                            json={"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params},
                        )
                        if pr.status_code >= 400:
                            pending_rpc.pop(rpc_id, None)
                            return {"error": {"code": pr.status_code, "message": f"HTTP {pr.status_code}: {pr.text[:500]}"}}
                        direct = parse_mcp_rpc_body(pr)
                        if isinstance(direct, dict) and (direct.get("result") is not None or direct.get("error") is not None):
                            pending_rpc.pop(rpc_id, None)
                            return direct
                        return await asyncio.wait_for(fut, timeout=min(15.0, timeout_sec))
                    finally:
                        pending_rpc.pop(rpc_id, None)

                init_msg = await _sse_rpc(
                    1,
                    "initialize",
                    {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "dsh-mcp-inspector", "version": "2.0.0"},
                    },
                )
                if isinstance(init_msg.get("error"), dict):
                    raise ValueError(f"MCP SSE 初始化失败：{init_msg['error'].get('message') or init_msg['error']}")
                init_res = init_msg.get("result") if isinstance(init_msg.get("result"), dict) else {}
                protocol_ver = str(init_res.get("protocolVersion") or MCP_PROTOCOL_VERSION)[:40]
                server_info = (
                    {
                        "name": str(init_res["serverInfo"].get("name") or "")[:80],
                        "version": str(init_res["serverInfo"].get("version") or "")[:40],
                    }
                    if isinstance(init_res.get("serverInfo"), dict)
                    else {}
                )

                try:
                    await cli.post(
                        post_url,
                        headers=post_headers,
                        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    )
                except httpx.HTTPError:
                    pass

                tools_msg = await _sse_rpc(2, "tools/list", {})
                tools_out = _normalize_tools((tools_msg.get("result") or {}).get("tools") if isinstance(tools_msg.get("result"), dict) else [])

                resources_out: list[dict] = []
                prompts_out: list[dict] = []
                try:
                    res_msg = await _sse_rpc(3, "resources/list", {})
                    if isinstance(res_msg.get("result"), dict):
                        resources_out = _normalize_resources(res_msg["result"].get("resources"))
                except Exception:
                    pass
                try:
                    pr_msg = await _sse_rpc(4, "prompts/list", {})
                    if isinstance(pr_msg.get("result"), dict):
                        prompts_out = _normalize_prompts(pr_msg["result"].get("prompts"))
                except Exception:
                    pass

                call_result = None
                resource_result = None
                prompt_result = None
                if isinstance(call_tool, dict) and str(call_tool.get("name") or "").strip():
                    c_msg = await _sse_rpc(
                        5,
                        "tools/call",
                        {
                            "name": str(call_tool["name"]).strip(),
                            "arguments": call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {},
                        },
                    )
                    call_result = _extract_rpc_outcome(200, c_msg, "")
                if isinstance(read_resource, dict) and str(read_resource.get("uri") or "").strip():
                    r_msg = await _sse_rpc(6, "resources/read", {"uri": str(read_resource["uri"]).strip()})
                    resource_result = _extract_rpc_outcome(200, r_msg, "")
                if isinstance(get_prompt, dict) and str(get_prompt.get("name") or "").strip():
                    p_msg = await _sse_rpc(
                        7,
                        "prompts/get",
                        {
                            "name": str(get_prompt["name"]).strip(),
                            "arguments": get_prompt.get("arguments") if isinstance(get_prompt.get("arguments"), dict) else {},
                        },
                    )
                    prompt_result = _extract_rpc_outcome(200, p_msg, "")

                elapsed_ms = int((time.monotonic() - t0) * 1000)
                ok_flag = True
                for outcome in (call_result, resource_result, prompt_result):
                    if outcome is not None and bool(outcome.get("isError")):
                        ok_flag = False
                return {
                    "ok": ok_flag,
                    "ms": elapsed_ms,
                    "transport": "sse",
                    "protocol_version": protocol_ver,
                    "server_info": server_info,
                    "tool_count": len(tools_out),
                    "tools": tools_out,
                    "resources": resources_out,
                    "prompts": prompts_out,
                    **({"call_result": call_result} if call_result is not None else {}),
                    **({"resource_result": resource_result} if resource_result is not None else {}),
                    **({"prompt_result": prompt_result} if prompt_result is not None else {}),
                }
            finally:
                if reader_task is not None and not reader_task.done():
                    reader_task.cancel()
                    try:
                        await reader_task
                    except BaseException:
                        pass


async def probe_mcp_stdio(
    *,
    command: str,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
    cwd: str = "",
    call_tool: dict | None = None,
    read_resource: dict | None = None,
    get_prompt: dict | None = None,
    timeout_sec: float = 25.0,
) -> dict:
    """在严格剥离控制面密钥的最小安全环境中拉起 stdio MCP 子进程执行探测与单次调用。"""
    t0 = time.monotonic()
    safe_env = {k: os.environ[k] for k in _SAFE_STDIO_BASE_ENV_KEYS if k in os.environ}
    for k, v in (env or {}).items():
        sk = str(k or "").strip()
        if sk and sk.upper() not in _FORBIDDEN_STDIO_ENV_KEYS:
            safe_env[sk] = str(v)

    work_dir = cwd if (cwd and os.path.isdir(cwd)) else "/tmp"
    try:
        proc = await asyncio.create_subprocess_exec(
            command,
            *[str(a) for a in (args or [])],
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=safe_env,
            cwd=work_dir,
        )
    except FileNotFoundError as exc:
        raise ValueError(f"当前运行环境未找到可执行命令 `{command}`（提示：若该命令仅安装在员工工作台容器内，请员工在工具箱内试跑或在镜像中预装）") from exc
    except Exception as exc:
        raise ValueError(f"启动 stdio MCP 进程失败：{exc}") from exc

    async def _send_json(obj: dict) -> None:
        assert proc.stdin is not None
        line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        proc.stdin.write(line)
        await proc.stdin.drain()

    async def _read_rpc(expected_id: int, step_timeout: float) -> dict:
        assert proc.stdout is not None
        deadline = time.monotonic() + step_timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"等待 stdio MCP 响应（id={expected_id}）超时")
            raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=rem)
            if not raw_line:
                err_tail = ""
                if proc.stderr is not None:
                    try:
                        err_bytes = await asyncio.wait_for(proc.stderr.read(2048), timeout=0.5)
                        err_tail = err_bytes.decode("utf-8", errors="replace").strip()
                    except Exception:
                        pass
                raise ConnectionError(f"stdio MCP 进程提前退出{('：' + err_tail) if err_tail else ''}")
            text_line = raw_line.decode("utf-8", errors="replace").strip()
            if not text_line or not text_line.startswith("{"):
                continue
            try:
                parsed = json.loads(text_line)
            except Exception:
                continue
            if isinstance(parsed, dict) and parsed.get("id") == expected_id:
                return parsed

    try:
        await _send_json(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "dsh-mcp-inspector", "version": "2.0.0"},
                },
            }
        )
        init_msg = await _read_rpc(1, min(10.0, timeout_sec))
        if isinstance(init_msg.get("error"), dict):
            raise ValueError(f"stdio MCP 初始化失败：{init_msg['error'].get('message') or init_msg['error']}")
        init_res = init_msg.get("result") if isinstance(init_msg.get("result"), dict) else {}
        protocol_ver = str(init_res.get("protocolVersion") or MCP_PROTOCOL_VERSION)[:40]
        server_info = (
            {
                "name": str(init_res["serverInfo"].get("name") or "")[:80],
                "version": str(init_res["serverInfo"].get("version") or "")[:40],
            }
            if isinstance(init_res.get("serverInfo"), dict)
            else {}
        )

        await _send_json({"jsonrpc": "2.0", "method": "notifications/initialized"})

        await _send_json({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools_msg = await _read_rpc(2, min(10.0, timeout_sec))
        tools_out = _normalize_tools((tools_msg.get("result") or {}).get("tools") if isinstance(tools_msg.get("result"), dict) else [])

        resources_out: list[dict] = []
        prompts_out: list[dict] = []
        try:
            await _send_json({"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}})
            res_msg = await _read_rpc(3, 4.0)
            if isinstance(res_msg.get("result"), dict):
                resources_out = _normalize_resources(res_msg["result"].get("resources"))
        except Exception:
            pass
        try:
            await _send_json({"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}})
            pr_msg = await _read_rpc(4, 4.0)
            if isinstance(pr_msg.get("result"), dict):
                prompts_out = _normalize_prompts(pr_msg["result"].get("prompts"))
        except Exception:
            pass

        call_result = None
        resource_result = None
        prompt_result = None
        if isinstance(call_tool, dict) and str(call_tool.get("name") or "").strip():
            await _send_json(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": str(call_tool["name"]).strip(),
                        "arguments": call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {},
                    },
                }
            )
            c_msg = await _read_rpc(5, timeout_sec)
            call_result = _extract_rpc_outcome(200, c_msg, "")

        if isinstance(read_resource, dict) and str(read_resource.get("uri") or "").strip():
            await _send_json(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "resources/read",
                    "params": {"uri": str(read_resource["uri"]).strip()},
                }
            )
            r_msg = await _read_rpc(6, timeout_sec)
            resource_result = _extract_rpc_outcome(200, r_msg, "")

        if isinstance(get_prompt, dict) and str(get_prompt.get("name") or "").strip():
            await _send_json(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "prompts/get",
                    "params": {
                        "name": str(get_prompt["name"]).strip(),
                        "arguments": get_prompt.get("arguments") if isinstance(get_prompt.get("arguments"), dict) else {},
                    },
                }
            )
            p_msg = await _read_rpc(7, timeout_sec)
            prompt_result = _extract_rpc_outcome(200, p_msg, "")

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        ok_flag = True
        for outcome in (call_result, resource_result, prompt_result):
            if outcome is not None and bool(outcome.get("isError")):
                ok_flag = False
        return {
            "ok": ok_flag,
            "ms": elapsed_ms,
            "transport": "stdio",
            "protocol_version": protocol_ver,
            "server_info": server_info,
            "tool_count": len(tools_out),
            "tools": tools_out,
            "resources": resources_out,
            "prompts": prompts_out,
            **({"call_result": call_result} if call_result is not None else {}),
            **({"resource_result": resource_result} if resource_result is not None else {}),
            **({"prompt_result": prompt_result} if prompt_result is not None else {}),
        }
    finally:
        try:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
        except Exception:
            pass


def _extract_rpc_outcome(status_code: int, body_json: dict | None, raw_text: str) -> dict:
    if status_code >= 400:
        return {"content": [{"type": "text", "text": f"HTTP {status_code}: {raw_text[:800]}"}], "isError": True}
    if isinstance(body_json, dict) and isinstance(body_json.get("error"), dict):
        err_msg = body_json["error"].get("message") or json.dumps(body_json["error"], ensure_ascii=False)
        return {"content": [{"type": "text", "text": str(err_msg)}], "isError": True}
    if isinstance(body_json, dict) and isinstance(body_json.get("result"), dict):
        return body_json["result"]
    return {"content": [{"type": "text", "text": raw_text[:1200]}], "isError": False}
