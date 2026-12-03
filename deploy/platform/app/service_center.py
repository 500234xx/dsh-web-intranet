"""平台服务中心（Service Center）：基于 FastAPI 原生 OpenAPI 3.1 与离线内置 Scalar (@scalar/api-reference, MIT) 的正规接口门户。

复用选型说明（严禁手写接口文档页面）：
- 契约生成层：100% 复用 `fastapi.openapi.utils.get_openapi` + Pydantic v2 标准模型自动生成 OpenAPI 3.1.0 规范，
  并在每次请求时动态合入 `OpenCapabilityRegistry` 中管理员已登记的全部透传组件服务池（OCR / 视觉 / 语音 / 自定义服务）；
- 交互门户层：100% 复用官方开源 `scalar-fastapi` (MIT) 与本地离线打包的 `@scalar/api-reference` standalone 产物
  （`app/vendor/scalar-api-reference.standalone.js.gz`），关闭外部字体、遥测与云端 Agent，确保内网 100% 零公网请求。
"""

from __future__ import annotations

import functools
import gzip
import hmac
import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, FastAPI, Path as PathParam, Query, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from scalar_fastapi import AgentScalarConfig, Layout, get_scalar_api_reference

from app.foundation import AutomationKeyStore, ServiceStore
from app.open_gateway import OpenCapabilityRegistry

_VENDOR_SCALAR_GZ = Path(__file__).resolve().parent / "vendor" / "scalar-api-reference.standalone.js.gz"


@functools.lru_cache(maxsize=1)
def _load_scalar_assets() -> tuple[bytes, bytes]:
    gz_bytes = _VENDOR_SCALAR_GZ.read_bytes()
    raw_bytes = gzip.decompress(gz_bytes)
    return gz_bytes, raw_bytes


# ---- 标准 OpenAPI 3.1 数据契约模型（由 FastAPI/Pydantic 原生推导 JSON Schema） ----


class AgentChatRequest(BaseModel):
    message: str = Field(
        ...,
        description="发送给智能体的对话消息或业务指令。",
        examples=["请汇总我个人上传与笔记目录下的本周巡检记录要点。"],
    )
    username: str | None = Field(
        default=None,
        description="目标员工 ISC 域账号。同源浏览器或个人容器内调用可省略（默认本人且禁止跨账号）；使用外部 `ak-*` 密钥调用时必填。",
        examples=["zhangsan"],
    )
    preset_id: str | None = Field(
        default="standard",
        description="数字员工标识（如 `standard` 通用助手、`doc-publisher` 公文成稿专员、`table-reconciler` 表格核算专员，或业务应用随包原生专员）。",
        examples=["standard"],
    )
    session_id: str | None = Field(
        default=None,
        description="多轮续聊会话 ID。首次对话留空自动创建新会话（在员工 Web 工作台左侧会话栏同步可见）；传入上次返回的 `session_id` 则在同一上下文续聊。",
        examples=["session-01j9example"],
    )
    files: list[str] | None = Field(
        default=None,
        description="可选关联的个人工作空间相对路径列表（禁止 `..` 越界路径）。",
        examples=[["个人上传与笔记/巡检台账.xlsx"]],
    )
    stream: bool = Field(
        default=False,
        description="是否启用标准 `text/event-stream` SSE 流式返回（`event: status` / `event: message` / `event: done`）。",
    )
    timeout_seconds: int = Field(
        default=180,
        ge=15,
        le=600,
        description="单轮执行最长等待秒数（休眠实例将自动冷态唤醒）。",
    )


class AgentChatResponse(BaseModel):
    ok: bool = Field(..., description="本轮执行是否成功")
    id: str = Field(..., examples=["agentchat-1796295000123"])
    object: Literal["agent.chat.completion"] = "agent.chat.completion"
    username: str = Field(..., description="执行会话所属员工账号")
    preset_id: str = Field(..., description="执行的数字员工标识")
    session_id: str | None = Field(default=None, description="DSH 原生会话 ID（可用于后续多轮续聊或在工作台查看）")
    spawned: bool = Field(default=False, description="本次请求是否触发了休眠容器冷态唤醒")
    status: str = Field(default="completed", description="执行状态（completed / timeout）")
    reply: str = Field(default="", description="智能体本轮最终回复正文")
    deliverables: list[str] = Field(default_factory=list, description="本轮在个人工作空间新生成或写入的交付物路径")


class OpenAIChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"] = Field(..., examples=["user"])
    content: str | list[dict[str, Any]] = Field(..., examples=["请用三句话概括国网数字化转型核心方向。"])


class OpenAIChatCompletionRequest(BaseModel):
    model: str = Field(
        default="dsh-default",
        description="平台逻辑模型池标识：`dsh-default`（主力通用池）、`dsh-fast`（轻量快答池）、`dsh-vl`（视觉多模态池）。后台自动按权重负载均衡与故障切换。",
        examples=["dsh-default"],
    )
    messages: list[OpenAIChatMessage] = Field(..., description="OpenAI 标准对话消息数组")
    temperature: float | None = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=2048, ge=1)
    stream: bool = Field(default=False, description="是否启用标准 OpenAI SSE 流式输出")
    tools: list[dict[str, Any]] | None = Field(default=None, description="可选 Tool Calling 函数定义列表")


class DocConvertRequest(BaseModel):
    filename: str = Field(..., description="源文件名（含扩展名，如 `会议材料.doc`）", examples=["会议材料.doc"])
    content_base64: str = Field(..., description="源文件二进制内容的 Base64 编码")
    target_format: Literal["pdf", "docx", "xlsx", "pptx", "png_pages"] = Field(
        ..., description="目标转换格式（`png_pages` 返回逐页高清 PNG 数组）"
    )
    dpi: int = Field(default=150, ge=72, le=300, description="`png_pages` 光栅化分辨率")
    pages: str | None = Field(default=None, description="可选页码范围（如 `1-3`）")
    response_mode: Literal["json", "binary"] = Field(default="json", description="返回 JSON Base64 或直接返回二进制文件流")


class DocExtractRequest(BaseModel):
    filename: str = Field(..., description="待抽取文档文件名（支持 `.doc/.docx/.xls/.xlsx/.ppt/.pptx/.pdf/.csv/.html`）")
    content_base64: str = Field(..., description="源文件二进制内容的 Base64 编码")
    include_chunks: bool = Field(default=False, description="是否同时返回按章节切分的检索分块数组")


class DocArchiveListRequest(BaseModel):
    filename: str = Field(..., description="压缩包文件名（支持 `.rar` 含 RAR4/RAR5、`.7z`、`.zip`）", examples=["资料包.rar"])
    content_base64: str = Field(..., description="压缩包二进制内容的 Base64 编码")


class DocArchiveExtractRequest(BaseModel):
    filename: str = Field(..., description="压缩包文件名")
    content_base64: str = Field(..., description="压缩包二进制内容的 Base64 编码")
    member: str = Field(..., description="待提取的包内成员相对路径（自动拦截路径穿越）")


class AutomationTriggerRequest(BaseModel):
    username: str = Field(..., description="目标获准入员工的 ISC 域账号（休眠实例自动唤醒）", examples=["zhangsan"])
    prompt: str | None = Field(default=None, description="投递给个人工作台智能体的任务指令")
    preset_id: str | None = Field(default=None, description="可选指定数字员工标识")
    session_id: str | None = Field(default=None, description="可选传入已有 `session_id` 恢复续跑")
    wait: bool = Field(default=True, description="是否同步等待任务完成并返回结果")
    timeout_seconds: int = Field(default=120, ge=15, le=600, description="同步等待超时秒数")


class McpJsonRpcRequest(BaseModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: int | str = Field(default=1, examples=[1])
    method: Literal["initialize", "ping", "tools/list", "tools/call"] = Field(
        default="tools/list", description="MCP JSON-RPC 2.0 标准方法名"
    )
    params: dict[str, Any] | None = Field(default=None, description="方法参数（如 `tools/call` 传 `{name, arguments}`）")


@functools.lru_cache(maxsize=1)
def _build_base_openapi_template() -> dict[str, Any]:
    ref_router = APIRouter()

    @ref_router.post(
        "/api/open/v1/agent/chat",
        tags=["1. DSH 智能体对话服务 (Agent)"],
        summary="发起或续接个人数字员工多轮对话（同步 JSON / SSE 流式）",
        response_model=AgentChatResponse,
        description=(
            "底层直调员工隔离容器内的 `@deepseek-ai/dsh` 原生会话引擎（零自研兼容层）。\n\n"
            "- **同源互通**：产生的会话轨迹自动写入用户 `/home/dsh/.dsh/sessions`，员工打开 Web 工作台左侧会话栏即可看到并无缝接着聊；\n"
            "- **多轮记忆**：传入上轮返回的 `session_id` 即可在同一会话上下文连续追问或分步加工文件；\n"
            "- **权限边界**：浏览器登录态或容器内回环调用仅允许操作本人实例；外部系统跨账号投递需持开通 `agent`（或 `automation`）权限范围的 `ak-*` 密钥。"
        ),
    )
    async def _doc_agent_chat(body: Annotated[AgentChatRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/agent/sessions",
        tags=["1. DSH 智能体对话服务 (Agent)"],
        summary="查询个人智能体历史会话列表",
        description="按更新时间倒序返回目标员工的 DSH 原生会话元数据列表（即使员工容器处于空闲休眠状态亦可毫秒级查询）。",
    )
    async def _doc_agent_sessions(
        username: str | None = Query(default=None, description="目标员工账号（浏览器/实例会话默认本人）"),
        preset_id: str | None = Query(default=None, description="按数字员工标识筛选"),
        q: str | None = Query(default=None, description="按会话内容关键词检索"),
        limit: int = Query(default=30, ge=1, le=100, description="返回条数上限"),
    ):
        return None

    @ref_router.get(
        "/api/open/v1/agent/sessions/{session_id}/messages",
        tags=["1. DSH 智能体对话服务 (Agent)"],
        summary="查询指定会话的多轮消息与工作空间交付物",
        description="返回指定 `session_id` 内的用户输入、数字员工回复、工具调用摘要及写入个人工作空间的交付物路径列表。",
    )
    async def _doc_agent_session_messages(
        session_id: str = PathParam(..., description="DSH 原生会话标识"),
        username: str | None = Query(default=None, description="目标员工账号（浏览器/实例会话默认本人）"),
    ):
        return None

    @ref_router.post(
        "/api/open/v1/llm/v1/chat/completions",
        tags=["2. 逻辑大模型路由池 (LLM)"],
        summary="OpenAI 标准兼容 Chat Completions 推理接口（含流式 SSE）",
        description=(
            "100% 兼容官方 OpenAI SDK（将 `base_url` 指向 `<门户地址>/services/platform/api/open/v1/llm/v1` 即可零改动调用）。\n\n"
            "- 支持逻辑模型池：`dsh-default`（主力通用池）、`dsh-fast`（轻量快答池）、`dsh-vl`（视觉多模态池）；\n"
            "- 后台支持为每个逻辑模型池挂载 1～N 个上游算力节点（省公司 AI 平台或自建 vLLM/GPU 集群），自动完成自定义鉴权 Header 注入、权重负载均衡与异常熔断转移。"
        ),
    )
    async def _doc_llm_chat_completions(body: Annotated[OpenAIChatCompletionRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/llm/v1/models",
        tags=["2. 逻辑大模型路由池 (LLM)"],
        summary="查询可用逻辑大模型池列表（OpenAI /v1/models 兼容）",
        description="返回当前平台对外暴露的逻辑模型档位清单及底层主备池健康映射摘要。",
    )
    async def _doc_llm_models():
        return None

    @ref_router.post(
        "/api/open/v1/doc/convert",
        tags=["3. 公共文档与归档引擎 (Doc)"],
        summary="Office / 旧版二进制文档 (.doc/.xls/.ppt) / PDF 高保真格式转换与转图",
        description="基于独立无状态 `doc-service` 容器池（LibreOffice Headless + 国网公文四体字库 + PyMuPDF），转换完成即焚零文件留存。",
    )
    async def _doc_convert(body: Annotated[DocConvertRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/extract",
        tags=["3. 公共文档与归档引擎 (Doc)"],
        summary="Word / Excel / PPT / PDF 结构化 Markdown 与表格抽取",
        description="提取各类办公文档的标题层级、Markdown 正文与结构化表格数据（复用 pdfplumber 与 python-docx/openpyxl/pptx）。",
    )
    async def _doc_extract(body: Annotated[DocExtractRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/archive/list",
        tags=["3. 公共文档与归档引擎 (Doc)"],
        summary="RAR / 7z / ZIP 压缩包目录安全预览",
        description="复用 7-Zip（含 RAR4/RAR5 解码器）只读列出归档包成员清单、原始大小与压缩比。",
    )
    async def _doc_archive_list(body: Annotated[DocArchiveListRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/archive/extract",
        tags=["3. 公共文档与归档引擎 (Doc)"],
        summary="RAR / 7z / ZIP 单文件安全限额提取",
        description="从压缩包流式提取指定成员文件并返回 Base64（自动拦截软硬链接、路径穿越与解压炸弹）。",
    )
    async def _doc_archive_extract(body: Annotated[DocArchiveExtractRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/idp/directory",
        tags=["4. 统一身份与组织名录 (IDP)"],
        summary="查询国网四级组织架构树、单位列表与实名人员目录",
        description="返回经 ISC WSDL 推送、门户通讯录同步或花名册导入构建的标准多单位四级组织树与在岗实名员工列表。",
    )
    async def _doc_idp_directory():
        return None

    @ref_router.get(
        "/api/open/v1/idp/user_groups",
        tags=["4. 统一身份与组织名录 (IDP)"],
        summary="查询平台内部角色组分配映射",
    )
    async def _doc_idp_groups():
        return None

    @ref_router.post(
        "/api/open/v1/automation/trigger",
        tags=["5. 外部自动化任务唤醒 (Automation)"],
        summary="冷态唤醒目标员工隔离实例投递无人值守任务或按 session_id 续跑",
        description="供定时作业、RPA 或外部业务工单系统调用（需持含 `automation` 权限范围的 `ak-*` 密钥）。",
    )
    async def _doc_automation_trigger(body: Annotated[AutomationTriggerRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/catalog",
        tags=["6. 组件服务透传池与目录发现"],
        summary="查询当前调用方可用公共服务目录与授权状态",
        description="实时列出平台内置能力域及管理员在 `/ops` 动态登记的全部组件服务池、健康状态与 MCP 端点地址。",
    )
    async def _doc_open_catalog():
        return None

    @ref_router.post(
        "/api/open/v1/mcp",
        tags=["7. 标准 MCP 工具协议网关 (MCP)"],
        summary="多能力域按需组合 Streamable-HTTP MCP 端点（JSON-RPC 2.0）",
        description="通过 `?services=agent,doc,idp` 按需组合挂载多个平台公共能力域工具，兼容桌面端 DSH、Claude Desktop、Cursor 等标准 MCP 客户端。",
    )
    async def _doc_combo_mcp(
        body: Annotated[McpJsonRpcRequest, Body()],
        services: str = Query(default="doc,idp", description="逗号分隔的能力域标识列表，如 `agent,doc,idp`"),
    ):
        return None

    @ref_router.post(
        "/api/open/v1/{service_id}/mcp",
        tags=["7. 标准 MCP 工具协议网关 (MCP)"],
        summary="单能力域独立 Streamable-HTTP MCP 端点（JSON-RPC 2.0）",
    )
    async def _doc_single_mcp(
        body: Annotated[McpJsonRpcRequest, Body()],
        service_id: str = PathParam(..., description="能力域标识（如 `agent`、`doc`、`idp`、`llm`、`vision`、`speech`）"),
    ):
        return None

    return get_openapi(
        title="渝电光明 · 平台开放服务中心接口规范",
        version="3.0.0",
        openapi_version="3.1.0",
        summary="DSH 内网多用户智能体平台底座 —— 智能体对话、逻辑大模型池、公共文档、组织身份与组件透传网关统一 OpenAPI 3.1 契约",
        description=(
            "本服务中心基于 **FastAPI OpenAPI 3.1** 与 **Scalar API Reference** 实时生成，覆盖平台全部对外开放能力。\n\n"
            "### 三类标准调用通道（共享同一套语义与接口路径）\n"
            "1. **外部业务系统 / 后端微服务 / 自动化脚本**：请求地址 `<门户地址>/services/platform/api/open/v1/...`，携带请求头 `Authorization: Bearer ak-<分权密钥>`（或 `X-API-Key: ak-...`）；\n"
            "2. **个人工作台容器内技能脚本 / 原生插件**：免密钥直连本机安全回环 `http://127.0.0.1:18935/api/open/v1/...`（宿主内存自动注入实例身份），或直接使用内置 `dsh-open` CLI；\n"
            "3. **当前页面在线调试（Test Request）**：已登录平台的用户可直接点击各接口右侧 **「Test Request」** 使用当前浏览器同源会话实测本人权限范围内的全部接口，也可在顶部认证框填入 `ak-*` 密钥测试外部调用。"
        ),
        routes=ref_router.routes,
    )


def build_open_gateway_openapi_spec(
    *,
    registry: OpenCapabilityRegistry,
    public_origin: str,
    server_base_path: str = "/services/platform",
) -> dict[str, Any]:
    import copy

    spec = copy.deepcopy(_build_base_openapi_template())
    clean_origin = str(public_origin or "").strip().rstrip("/")
    base_prefix = str(server_base_path or "").rstrip("/")
    servers: list[dict[str, str]] = []
    if base_prefix:
        servers.append({"url": base_prefix, "description": "当前门户同源入口（推荐在线调试）"})
    if clean_origin:
        servers.append(
            {
                "url": f"{clean_origin}{base_prefix}",
                "description": "平台统一对外门户（生产标准 :31081）",
            }
        )
    servers.append(
        {
            "url": "http://127.0.0.1:18935",
            "description": "个人工作台容器内免密安全回环（仅限容器内脚本）",
        }
    )
    spec["servers"] = servers

    comps = spec.setdefault("components", {})
    comps["securitySchemes"] = {
        "BearerKeyAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "ak-* / ServiceToken",
            "description": "运营管理台签发的分权接入密钥 `ak-...` 或已注册场景服务令牌。",
        },
        "ApiKeyHeader": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
            "description": "与 Bearer 等价的 `X-API-Key: ak-...` 请求头。",
        },
        "PlatformSessionCookie": {
            "type": "apiKey",
            "in": "cookie",
            "name": "dsh-platform-session",
            "description": "浏览器完成统一身份登录后的平台同源会话 Cookie（在线调试默认自动携带）。",
        },
    }
    spec["security"] = [
        {"BearerKeyAuth": []},
        {"ApiKeyHeader": []},
        {"PlatformSessionCookie": []},
    ]

    # 动态注入 OpenCapabilityRegistry 中的所有 upstream_pool 透传组件服务（vision / speech / ocr / 自定义登记服务）
    paths = spec.setdefault("paths", {})
    tag_name = "6. 组件服务透传池与目录发现"
    for defn in registry.list_definitions():
        if defn.get("mode") != "upstream_pool" or defn["id"] == "doc":
            continue
        sid = defn["id"]
        title = defn.get("title") or sid
        desc = defn.get("description") or ""
        urls = defn.get("urls") or []
        hdr_keys = sorted((defn.get("headers") or {}).keys())
        status_line = (
            f"当前已挂载 **{len(urls)}** 个后端算力节点（`least-inflight` 自动负载均衡"
            + (f"，网关自动注入上游鉴权头 `{', '.join(hdr_keys)}`" if hdr_keys else "")
            + "）。"
            if urls
            else "当前尚未挂载后端节点 URL（管理员可在 `/ops → 运营管控 → 工具箱与组件服务` 配置节点池与自定义鉴权 Header 后即刻生效）。"
        )
        route_key = f"/api/open/v1/{sid}/{{subpath}}"
        paths[route_key] = {
            "post": {
                "tags": [tag_name],
                "summary": f"{title}（纯透传路由池 · POST）",
                "description": (
                    f"{desc}\n\n{status_line}\n\n"
                    "- **纯透传零篡改契约**：平台网关仅执行调用方验票、最少在途节点选择与自定义上游鉴权头注入，原样流式转发请求体（JSON / Multipart 文件流）与上游响应，绝不介入改写场景业务报文。"
                ),
                "parameters": [
                    {
                        "name": "subpath",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "default": "ocr" if sid in ("vision", "ocr") else "v1/infer"},
                        "description": "转发至上游算力节点的子路径（如 `ocr`、`asr`、`tts` 或上游原生路径）",
                    }
                ],
                "requestBody": {
                    "required": False,
                    "content": {
                        "application/json": {
                            "schema": {"type": "object", "additionalProperties": True},
                            "example": {"filename": "scan.png", "content_base64": "<Base64>"},
                        },
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "properties": {"file": {"type": "string", "format": "binary"}},
                            }
                        },
                    },
                },
                "responses": {
                    "200": {"description": "原样透传上游算力节点响应（JSON 或二进制流）"},
                    "401": {"description": "未提供有效接入密钥或登录会话"},
                    "403": {"description": f"当前密钥未开通 `{sid}` 服务范围权限"},
                    "502": {"description": "后端算力节点池未配置或暂不可达"},
                },
            },
            "get": {
                "tags": [tag_name],
                "summary": f"{title}（纯透传路由池 · GET）",
                "description": f"{desc}\n\n{status_line}",
                "parameters": [
                    {
                        "name": "subpath",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "default": "healthz"},
                        "description": "转发至上游算力节点的 GET 子路径",
                    }
                ],
                "responses": {"200": {"description": "原样透传上游响应"}},
            },
        }

    return spec


def register_service_center_routes(
    app: FastAPI,
    prefix: str,
    *,
    registry: OpenCapabilityRegistry,
    automation_keys: AutomationKeyStore,
    services: ServiceStore,
    identify: Callable[[Request], tuple[str | None, str | None]],
    service_token: str,
    public_origin: str,
    service_path: str = "/services/platform",
) -> None:
    """挂载 OpenAPI 3.1 动态规范端点与离线内置 Scalar 服务中心门户。"""

    def _is_authorized_reader(request: Request) -> bool:
        x_key = (request.headers.get("x-api-key") or "").strip()
        auth = (request.headers.get("authorization") or "").strip()
        bearer = x_key or (auth[7:].strip() if auth.lower().startswith("bearer ") else "")
        if bearer:
            if service_token and hmac.compare_digest(bearer, service_token):
                return True
            if services.verify_token(bearer):
                return True
            if automation_keys.verify_and_touch(bearer, service_id="openapi") is not None:
                return True
            return False
        user, _src = identify(request)
        return bool(user)

    async def get_open_gateway_openapi(request: Request):
        if not _is_authorized_reader(request):
            return JSONResponse(
                {"error": "需要平台登录会话或有效的接入密钥（Bearer ak-...）方可读取接口规范"},
                status_code=401,
            )
        req_path = request.url.path
        effective_base = service_path if req_path.startswith(service_path + "/") else ""
        spec = build_open_gateway_openapi_spec(
            registry=registry,
            public_origin=public_origin,
            server_base_path=effective_base,
        )
        return JSONResponse(spec, headers={"Cache-Control": "no-store"})

    async def get_scalar_standalone_js(request: Request):
        gz_bytes, raw_bytes = _load_scalar_assets()
        accept_enc = (request.headers.get("accept-encoding") or "").lower()
        headers = {
            "Cache-Control": "public, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        }
        if "gzip" in accept_enc:
            headers["Content-Encoding"] = "gzip"
            return Response(content=gz_bytes, media_type="application/javascript; charset=utf-8", headers=headers)
        return Response(content=raw_bytes, media_type="application/javascript; charset=utf-8", headers=headers)

    async def get_service_center_portal(request: Request):
        if not _is_authorized_reader(request):
            target_next = f"{service_path}/api-docs" if prefix == service_path else "/api-docs"
            return RedirectResponse(f"{service_path}/oauth_login?next={target_next}")

        req_path = request.url.path.rstrip("/")
        base_root = service_path if req_path.startswith(service_path) else ""
        openapi_url = f"{base_root}/api/open/v1/openapi.json"
        scalar_js_url = f"{base_root}/api-docs/assets/scalar.js"
        favicon_url = f"{service_path}/ops-assets/brand-logo.png"
        prod_name = os.environ.get("DSH_PRODUCT_NAME", "渝电光明")

        resp = get_scalar_api_reference(
            openapi_url=openapi_url,
            scalar_js_url=scalar_js_url,
            scalar_favicon_url=favicon_url,
            title=f"{prod_name} · 服务中心（OpenAPI 3.1 接口手册与在线调试台）",
            layout=Layout.MODERN,
            default_open_all_tags=True,
            expand_all_model_sections=False,
            with_default_fonts=False,
            telemetry=False,
            show_developer_tools="never",
            agent=AgentScalarConfig(disabled=True),
            custom_css=(
                ":root { --scalar-font: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Noto Sans CJK SC', 'Microsoft YaHei', sans-serif; "
                "--scalar-color-accent: #006B5B; }"
            ),
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    app.add_api_route(
        prefix + "/api/open/v1/openapi.json",
        get_open_gateway_openapi,
        methods=["GET"],
        include_in_schema=False,
    )
    app.add_api_route(
        prefix + "/api-docs/assets/scalar.js",
        get_scalar_standalone_js,
        methods=["GET"],
        include_in_schema=False,
    )
    app.add_api_route(
        prefix + "/api-docs",
        get_service_center_portal,
        methods=["GET"],
        include_in_schema=False,
    )
