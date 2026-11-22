"""测试用假模型服务：OpenAI 兼容，支持流式和工具调用。

只进测试编排，不进部署镜像。另有一个 /_seen 调试端点记录
到达上游的 Authorization 头，用来断言两个用户的虚拟密钥不同。
"""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEEN_AUTH = []
SEEN_TOOLS = []
LOCK = threading.Lock()

REPLY_TEXT = "内网假模型的回复：你好！"


def _tool_result_text(req):
    """第二轮（带 tool 结果）：把收到的工具输出回声进回复，
    让测试能断言命令真的在实例里执行过、结果到了上游。"""
    for m in reversed(req.get("messages", [])):
        if m.get("role") == "tool":
            c = m.get("content")
            if isinstance(c, list):
                c = "".join(p.get("text", "") for p in c if isinstance(p, dict))
            return f"内网假模型的回复：收到工具结果 {c}"
    return REPLY_TEXT
TOOL_CALL_ID = "call_fake_bash"


def _sleep_seconds(req):
    """用户消息含 `SLEEP:<秒>` 时，先睡这么久再应答——把模型响应拉慢，
    让 agent 在这段时间内一直停在 running（A5 长任务验收用）。"""
    import re
    for m in reversed(req.get("messages", [])):
        if m.get("role") == "user":
            hit = re.search(r"SLEEP:(\d+)", m.get("content") or "")
            if hit:
                return int(hit.group(1))
    return 0


def _check_reply(req):
    """填报质检（S17）：系统消息含"质检员"时回 JSON 判定——
    用户材料带 BADREPORT 判有问题，否则判无问题。"""
    msgs = req.get("messages", [])
    if not any(m.get("role") == "system"
               and "质检员" in (m.get("content") or "")
               for m in msgs):
        return None
    payload = "\n".join(
        m.get("content") or "" for m in msgs
        if m.get("role") == "user")
    bad = "BADREPORT" in payload
    return json.dumps({
        "has_issue": bad,
        "category": "空话套话" if bad else "无",
        "opinion": ("填报空泛、无实质进展内容" if bad
                    else "填报内容具体、进展正常"),
    }, ensure_ascii=False)


def _similar_reply(req):
    """相似比对（S18）：系统消息含"相似比对员"时回 JSON 数组——
    新任务标题带 SIMILAR 就回第一个候选，否则 []。"""
    msgs = req.get("messages", [])
    if not any(m.get("role") == "system"
               and "相似比对员" in (m.get("content") or "")
               for m in msgs):
        return None
    payload = "\n".join(
        m.get("content") or "" for m in msgs
        if m.get("role") == "user")
    if "SIMILAR" not in payload:
        return "[]"
    # 候选行格式：id|标题|时限
    ids = re.findall(r"\n(\d+)\|", payload)
    if not ids:
        return "[]"
    return json.dumps(
        [{"id": int(ids[0]), "reason": "题材相近"}],
        ensure_ascii=False)


def _tool_call(req):
    """返回工具调用：用户消息含 `MCP:` 时调平台 MCP 工具（P3 验收）；
    含 `RUN:<命令>` 时调 bash 按它跑；否则跑默认命令。"""
    for m in reversed(req.get("messages", [])):
        if m.get("role") != "user":
            continue
        content = m.get("content") or ""
        if "MCP:" not in content:
            continue
        # MCP:<tool>[:<json-args>] → 指定督办服务工具（S16 验收：
        # 假模型驱动 sup_* 工具调用）；裸 MCP: → whoami（P3）。
        # 9bbfb27 督办从平台摘出后 sup_* 住 supervision 自己的 /mcp，
        # DSH 会话里注册名是 supervision（平台 /mcp 只剩 whoami）
        hit = re.search(r"MCP:(sup_\w+)(?::(\{.*\}))?",
                        content)
        if hit:
            return {
                "id": "call_mcp_sup",
                "type": "function",
                "function": {
                    "name": f"mcp__supervision__{hit.group(1)}",
                    "arguments": hit.group(2) or "{}",
                },
            }
        return {
            "id": "call_mcp_whoami",
            "type": "function",
            "function": {
                "name": "mcp__platform__whoami",
                "arguments": "{}",
            },
        }
    command = "echo mock-llm-tool-ran"
    for m in reversed(req.get("messages", [])):
        if m.get("role") == "user" and "RUN:" in (m.get("content") or ""):
            command = m["content"].split("RUN:", 1)[1].strip()
            break
    return {
        "id": TOOL_CALL_ID,
        "type": "function",
        "function": {
            "name": "bash",
            "arguments": json.dumps({
                "command": command,
                "description": "执行请求的命令",
            }),
        },
    }


def _sse_chunk(cid, delta, finish=None):
    return (
        "data: "
        + json.dumps(
            {
                "id": cid,
                "object": "chat.completion.chunk",
                "choices": [
                    {
                        "index": 0,
                        "delta": delta,
                        "finish_reason": finish,
                    }
                ],
            }
        )
        + "\n\n"
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _auth(self):
        with LOCK:
            SEEN_AUTH.append(self.headers.get("Authorization", ""))

    def do_GET(self):
        if self.path == "/v1/models":
            body = {"object": "list", "data": [{"id": "fake-chat", "object": "model"}]}
            self._send(200, body)
        elif self.path == "/_seen":
            with LOCK:
                self._send(200, {"auth_headers": list(SEEN_AUTH),
                                 "tools": list(SEEN_TOOLS)})
        else:
            self._send(404, {"error": "not found"})

    def _maybe_sleep(self, req):
        secs = _sleep_seconds(req)
        if secs:
            import time
            time.sleep(secs)

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self._send(404, {"error": "not found"})
            return
        self._auth()
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with LOCK:
            if req.get("tools") is not None:
                SEEN_TOOLS[:] = [
                    t.get("function", {}).get("name", "?") for t in req["tools"]
                ]
        # S17 质检故障注入：材料带 CHECKFAIL → 网关下游 500，
        # 平台应吞掉并让提交照常成功
        if any("CHECKFAIL" in (m.get("content") or "")
               for m in req.get("messages", [])):
            self._send(500, {"error": "fake downstream failure"})
            return
        self._maybe_sleep(req)
        wants_stream = bool(req.get("stream"))
        wants_tool = bool(req.get("tools"))
        # 第二轮（带 tool 结果）回文本，不回新 tool_call
        has_tool_result = any(m.get("role") == "tool" for m in req.get("messages", []))
        check = _check_reply(req)
        sim = _similar_reply(req)
        reply = (
            check if check is not None else
            sim if sim is not None else
            (_tool_result_text(req) if has_tool_result else REPLY_TEXT)
        )
        cid = "chatcmpl-fake"

        if wants_stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if wants_tool and not has_tool_result:
                chunks = [
                    _sse_chunk(cid, {"role": "assistant", "content": ""}),
                    _sse_chunk(
                        cid,
                        {"tool_calls": [{"index": 0, **_tool_call(req)}]},
                    ),
                    _sse_chunk(cid, {}, finish="tool_calls"),
                ]
            else:
                chunks = [
                    _sse_chunk(cid, {"role": "assistant", "content": ""}),
                ] + [
                    _sse_chunk(cid, {"content": w}) for w in reply
                ] + [
                    _sse_chunk(cid, {}, finish="stop"),
                ]
            for c in chunks:
                self.wfile.write(c.encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            if wants_tool and not has_tool_result:
                msg = {"role": "assistant", "content": None,
                       "tool_calls": [_tool_call(req)]}
                finish = "tool_calls"
            else:
                msg = {"role": "assistant", "content": reply}
                finish = "stop"
            self._send(
                200,
                {
                    "id": cid,
                    "object": "chat.completion",
                    "choices": [
                        {"index": 0, "message": msg, "finish_reason": finish}
                    ],
                },
            )

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
