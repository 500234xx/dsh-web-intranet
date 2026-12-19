"""平台服务中心（Service Center）：基于 FastAPI 原生 OpenAPI 3.1 与离线内置 Scalar (@scalar/api-reference, MIT) 的正规接口门户。

复用选型说明（严禁手写接口文档页面）：
- 契约生成层：100% 复用 `fastapi.openapi.utils.get_openapi` + Pydantic v2 标准模型自动生成 OpenAPI 3.1.0 规范，
  并按数据库 `open_service_categories` 动态有序生成 Tags，实时合入 `OpenCapabilityRegistry` 中登记的全部服务；
- 交互门户层：100% 复用官方开源 `scalar-fastapi` (MIT) 与本地离线打包的 `@scalar/api-reference` standalone 产物
  （`app/vendor/scalar-api-reference.standalone.js.gz`），注入 Chromium 88 兼容垫片，关闭外部字体与遥测，确保 100% 离线运行。
"""

from __future__ import annotations

from collections.abc import Callable
import functools
import gzip
import hmac
import io
import json
import os
from pathlib import Path
import re
from typing import Annotated, Any, Literal
import urllib.parse
import zipfile

from fastapi import APIRouter, Body, FastAPI, Path as PathParam, Query, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from scalar_fastapi import AgentScalarConfig, Layout, get_scalar_api_reference

from app.foundation import AutomationKeyStore, ServiceStore, get_platform_version, get_product_name
from app.model_orchestrator import normalize_protocol, resolve_exact_llm_target_url
from app.open_api_bridge import build_single_service_openapi_spec, normalize_service_endpoints
from app.open_gateway import OpenCapabilityRegistry

_VENDOR_SCALAR_GZ = Path(__file__).resolve().parent / "vendor" / "scalar-api-reference.standalone.js.gz"

_CHROME88_COMPAT_SHIM = """<script>
(function(){
  if(typeof globalThis==='undefined'){window.globalThis=window;}
  var def=function(obj,k,fn){try{Object.defineProperty(obj,k,{value:fn,writable:true,configurable:true,enumerable:false});}catch(e){obj[k]=fn;}};
  if(!Object.hasOwn){Object.hasOwn=function(o,k){return Object.prototype.hasOwnProperty.call(Object(o),k);};}
  if(!Array.prototype.at){def(Array.prototype,'at',function(n){n=Math.trunc(n)||0;if(n<0)n+=this.length;return(n<0||n>=this.length)?undefined:this[n];});}
  if(!Array.prototype.findLast){
    def(Array.prototype,'findLast',function(fn,thisArg){
      if(typeof fn!=='function')throw new TypeError('Predicate must be a function');
      var o=Object(this),len=o.length>>>0;
      for(var i=len-1;i>=0;i--){var v=o[i];if(fn.call(thisArg,v,i,o))return v;}
      return undefined;
    });
  }
  if(!Array.prototype.findLastIndex){
    def(Array.prototype,'findLastIndex',function(fn,thisArg){
      if(typeof fn!=='function')throw new TypeError('Predicate must be a function');
      var o=Object(this),len=o.length>>>0;
      for(var i=len-1;i>=0;i--){if(fn.call(thisArg,o[i],i,o))return i;}
      return -1;
    });
  }
  if(!Array.prototype.toSorted){
    def(Array.prototype,'toSorted',function(cmp){
      if(cmp!==undefined&&typeof cmp!=='function')throw new TypeError('Compare function must be a function');
      var a=Array.prototype.slice.call(this);
      return cmp?a.sort(cmp):a.sort();
    });
  }
  if(!Array.prototype.toReversed){
    def(Array.prototype,'toReversed',function(){return Array.prototype.slice.call(this).reverse();});
  }
  if(!Array.prototype.toSpliced){
    def(Array.prototype,'toSpliced',function(){
      var a=Array.prototype.slice.call(this);
      a.splice.apply(a,arguments);
      return a;
    });
  }
  if(!Array.prototype.with){
    def(Array.prototype,'with',function(index,value){
      var a=Array.prototype.slice.call(this),len=a.length,i=Math.trunc(Number(index))||0;
      if(i<0)i+=len;
      if(i<0||i>=len)throw new RangeError('Invalid index');
      a[i]=value;
      return a;
    });
  }
  if(!String.prototype.at){def(String.prototype,'at',function(n){n=Math.trunc(n)||0;if(n<0)n+=this.length;return(n<0||n>=this.length)?undefined:String(this).charAt(n);});}
  if(!String.prototype.replaceAll){def(String.prototype,'replaceAll',function(s,r){return s instanceof RegExp?this.replace(s,r):this.split(String(s)).join(String(r));});}
  if(typeof Promise==='function'&&typeof Promise.withResolvers!=='function'){
    Promise.withResolvers=function(){var res,rej,p=new this(function(a,b){res=a;rej=b;});return{promise:p,resolve:res,reject:rej};};
  }
  if(typeof URL==='function'&&typeof URL.canParse!=='function'){
    URL.canParse=function(u,b){try{arguments.length>1&&b!==undefined?new URL(u,b):new URL(u);return true;}catch(e){return false;}};
  }
  if(typeof AbortSignal==='function'&&typeof AbortController==='function'){
    var mkErr=function(n,m){try{if(typeof DOMException==='function')return new DOMException(m,n);}catch(e){}var e=new Error(m);e.name=n;return e;};
    if(AbortSignal.prototype&&!('reason' in AbortSignal.prototype)){
      var rm=typeof WeakMap==='function'?new WeakMap():null;
      var oa=AbortController.prototype.abort;
      AbortController.prototype.abort=function(r){
        if(this&&this.signal&&!this.signal.aborted&&rm){rm.set(this.signal,arguments.length>0&&r!==undefined?r:mkErr('AbortError','The operation was aborted.'));}
        return oa.apply(this,arguments);
      };
      try{Object.defineProperty(AbortSignal.prototype,'reason',{configurable:true,enumerable:true,get:function(){if(!this||!this.aborted)return undefined;return rm&&rm.has(this)?rm.get(this):mkErr('AbortError','The operation was aborted.');}});}catch(e){}
    }
    if(AbortSignal.prototype&&typeof AbortSignal.prototype.throwIfAborted!=='function'){
      def(AbortSignal.prototype,'throwIfAborted',function(){
        if(this&&this.aborted){throw('reason' in this&&this.reason!==undefined)?this.reason:mkErr('AbortError','The operation was aborted.');}
      });
    }
    if(typeof AbortSignal.timeout!=='function'){
      AbortSignal.timeout=function(ms){
        var d=Number(ms);if(isNaN(d)||d<0||!isFinite(d))throw new TypeError('Invalid timeout');
        var c=new AbortController();
        setTimeout(function(){c.abort(mkErr('TimeoutError','The operation timed out.'));},d);
        return c.signal;
      };
    }
    if(typeof AbortSignal.any!=='function'){
      AbortSignal.any=function(sigs){
        if(sigs==null||typeof Symbol!=='function'||typeof sigs[Symbol.iterator]!=='function')throw new TypeError('Parameter 1 is not iterable');
        var arr=Array.from(sigs),c=new AbortController(),seen=[],binds=[];
        for(var i=0;i<arr.length;i++){
          var s=arr[i];
          if(!s||typeof s!=='object'||!('aborted' in s)||typeof s.addEventListener!=='function')throw new TypeError('Member is not an AbortSignal');
          if(s.aborted){c.abort('reason' in s&&s.reason!==undefined?s.reason:mkErr('AbortError','The operation was aborted.'));return c.signal;}
          if(seen.indexOf(s)===-1)seen.push(s);
        }
        var clean=function(){for(var k=0;k<binds.length;k++){try{binds[k].s.removeEventListener('abort',binds[k].f);}catch(e){}}binds.length=0;};
        for(var j=0;j<seen.length;j++){
          (function(src){
            var fn=function(){clean();if(!c.signal.aborted)c.abort('reason' in src&&src.reason!==undefined?src.reason:mkErr('AbortError','The operation was aborted.'));};
            binds.push({s:src,f:fn});src.addEventListener('abort',fn,{once:true});
          })(seen[j]);
        }
        return c.signal;
      };
    }
  }
  if(typeof structuredClone!=='function'){window.structuredClone=function(v){return v===undefined?undefined:JSON.parse(JSON.stringify(v));};}
  if(window.crypto&&typeof window.crypto.randomUUID!=='function'){
    window.crypto.randomUUID=function(){
      var b=new Uint8Array(16);window.crypto.getRandomValues(b);
      b[6]=(b[6]&0x0f)|0x40;b[8]=(b[8]&0x3f)|0x80;
      var h=Array.from(b,function(x){return x.toString(16).padStart(2,'0');}).join('');
      return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);
    };
  }
  try{
    if(typeof navigator==='object'&&navigator&&(!navigator.clipboard||typeof navigator.clipboard.writeText!=='function'||window.isSecureContext===false)){
      var copyFallback=function(text){
        return new Promise(function(resolve,reject){
          try{
            var ta=document.createElement('textarea');
            ta.value=String(text==null?'':text);
            ta.setAttribute('readonly','');
            ta.style.cssText='position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;pointer-events:none;';
            var prev=document.activeElement;
            var host=(prev&&prev.closest&&prev.closest('[role="dialog"]'))||document.body||document.documentElement;
            host.appendChild(ta);
            try{ta.focus({preventScroll:true});}catch(e){ta.focus();}
            ta.select();
            try{ta.setSelectionRange(0,ta.value.length);}catch(e){}
            var ok=false;
            try{ok=document.execCommand('copy');}catch(e){ok=false;}
            if(ta.parentNode)ta.parentNode.removeChild(ta);
            try{if(prev&&typeof prev.focus==='function')prev.focus();}catch(e){}
            if(ok)resolve();else reject(new Error('Clipboard copy failed'));
          }catch(err){reject(err);}
        });
      };
      if(!navigator.clipboard){
        var clipObj={writeText:copyFallback,__dshHttpClipboardShim:true};
        try{Object.defineProperty(navigator,'clipboard',{value:clipObj,configurable:true,writable:true});}
        catch(e){try{if(typeof Navigator==='function'&&Navigator.prototype){Object.defineProperty(Navigator.prototype,'clipboard',{value:clipObj,configurable:true,writable:true});}}catch(e2){}}
      }else{
        try{Object.defineProperty(navigator.clipboard,'writeText',{value:copyFallback,configurable:true,writable:true});}
        catch(e){try{navigator.clipboard.writeText=copyFallback;}catch(e2){}}
      }
    }
  }catch(e){}
})();
</script>"""


@functools.lru_cache(maxsize=1)
def _load_scalar_assets() -> tuple[bytes, bytes]:
    gz_bytes = _VENDOR_SCALAR_GZ.read_bytes()
    raw_bytes = gzip.decompress(gz_bytes)
    return gz_bytes, raw_bytes


def build_extension_starter_kit_zip_bytes(product_name: str = "渝电小信") -> bytes:
    """动态构建纯离线、零硬编码地址/端口/密钥的标准扩展开发脚手架包 (.zip)。"""
    prod = (product_name or "渝电小信").strip() or "渝电小信"
    files: dict[str, str] = {
        "README.md": (
            f"# {prod} · 底座标准扩展开发脚手架包\n\n"
            "本脚手架包提供 100% 遵循公网开放生态与内网断网自包含规范的三类标准扩展最小模板：\n\n"
            "1. `skill-demo/SKILL.md`：标准 Markdown 专业技能模板（零私有必填字段，外网社区技能可直接迁入）；\n"
            "2. `mcp-demo/mcp.json`：标准 Streamable-HTTP MCP 连接器配置模板；\n"
            "3. `plugin-demo/`：标准 DSH `.tgz` 工作台插件骨架（含 `package.json`、`cordis.patch.yml`、`host.js`、`lib/client.js`）；\n"
            "4. `8项离线兼容性自检清单.md`：上架前必检的离线自包含、容器形态与防撞车核对表。\n\n"
            "## 环境变量与接口调用约定（严禁硬编码 IP / 端口 / 密钥）\n\n"
            "- 在个人工作台或托管应用容器内调用底座开放能力网关时，统一读取环境变量 `DSH_OPEN_API_URL`（如 `${DSH_OPEN_API_URL}/doc/extract`、`${DSH_OPEN_API_URL}/kb/search`）；\n"
            "- 在浏览器前端插件中请求同源网关接口时，统一使用相对路径（如 `/services/platform/api/open/v1/...`）；\n"
            "- 产出文档统一落入用户工作空间 `/home/dsh/工作空间/` 对应可见子目录，删除操作统一移入 `/home/dsh/工作空间/.trash/` 7 天回收站（严禁调用桌面端 `gio trash` 或 `Show in Finder`）；\n"
            "- 插件打包命令：`cd plugin-demo && npm pack`，随后在运营管理台「运营管控 → 能力目录与上架审批」执行兼容性预检并上架。\n"
        ),
        "skill-demo/SKILL.md": (
            "---\n"
            "name: skill-intranet-report-demo\n"
            "description: 结构化读取个人工作空间材料并调用底座公共文档抽取接口生成周报摘要。当用户要求汇总工作空间文档生成标准化周报时启用。\n"
            "---\n\n"
            "# 周报摘要生成技能示例\n\n"
            "## 执行步骤\n\n"
            "1. 在当前工作空间目录读取待汇总的原始材料，严禁读写隐藏系统目录。\n"
            "2. 如遇 `.ofd`、`.docx`、`.pdf` 等格式，优先调用底座开放能力网关 `${DSH_OPEN_API_URL}/doc/extract` 或内置 `dsh-open` CLI 获取结构化正文。\n"
            "3. 输出条理清晰的 Markdown 汇报草稿并保存在当前专员工作空间子目录，最后调用 `present` 呈现交付物。\n"
        ),
        "mcp-demo/mcp.json": (
            json.dumps(
                {
                    "mcpServers": {
                        "intranet-demo-connector": {
                            "type": "streamable-http",
                            "url": "${DSH_OPEN_API_URL}/mcp?services=doc,idp,decision",
                            "description": f"{prod} 标准 Streamable-HTTP MCP 组合工具连接示例（零硬编码地址与密钥）",
                        }
                    }
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        ),
        "plugin-demo/package.json": (
            json.dumps(
                {
                    "name": "dsh-plugin-starter-demo",
                    "version": "0.1.0",
                    "description": f"{prod} 标准工作台扩展插件最小示例",
                    "main": "host.js",
                    "license": "MIT",
                    "files": ["host.js", "lib/", "cordis.patch.yml"],
                    "dsh": {
                        "kind": "plugin",
                        "bundle": {"patch": "./cordis.patch.yml"},
                        "client": {
                            "entry": "./lib/client.js",
                            "inject": ["slots", "locale"],
                        },
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        ),
        "plugin-demo/cordis.patch.yml": (
            "# 标准工作台插件增量挂载声明（仅使用 insert / disabled / 一对一替换，严禁修改宿主产物）\n"
            "- insert:\n"
            "    dsh-plugin-starter-demo: {}\n"
        ),
        "plugin-demo/host.js": (
            "'use strict';\n\n"
            "const path = require('node:path');\n\n"
            "module.exports.name = 'dsh-plugin-starter-demo';\n\n"
            "module.exports.apply = function apply(ctx) {\n"
            "  const openApiBase = process.env.DSH_OPEN_API_URL || '';\n"
            "  ctx.logger('starter-demo').info('plugin mounted, openApiConfigured=%s', Boolean(openApiBase));\n"
            "  if (ctx.webui && typeof ctx.webui.addEntry === 'function') {\n"
            "    ctx.webui.addEntry(path.resolve(__dirname, 'lib/client.js'));\n"
            "  }\n"
            "};\n"
        ),
        "plugin-demo/lib/client.js": (
            "// 浏览器端扩展入口示例：遵循原生 __ModuleLoader__.load + apply(ctx)，100% 复用 var(--q-*) 语义令牌\n"
            "window.__ModuleLoader__.load({\n"
            "  id: 'dsh-plugin-starter-demo',\n"
            "  factory: () => ({\n"
            "    inject: ['slots', 'locale'],\n"
            "    apply(ctx) {\n"
            "      const _slots = ctx && ctx.slots;\n"
            "      void _slots;\n"
            "      return {\n"
            "        mountCard(container) {\n"
            "          if (!container) return;\n"
            "          const card = document.createElement('section');\n"
            "          card.style.padding = 'var(--q-space-4)';\n"
            "          card.style.borderRadius = 'var(--q-r-lg)';\n"
            "          card.style.border = '1px solid var(--q-line)';\n"
            "          card.style.background = 'var(--q-surface-1)';\n"
            "          card.style.color = 'var(--q-text-1)';\n"
            "          card.textContent = '扩展插件已就绪（同源接口：/services/platform/api/open/v1/catalog）';\n"
            "          container.appendChild(card);\n"
            "        },\n"
            "      };\n"
            "    },\n"
            "  }),\n"
            "});\n"
        ),
        "8项离线兼容性自检清单.md": (
            f"# {prod} · 扩展包 8 项离线兼容性与防撞车自检清单\n\n"
            "在将 `.tgz` 插件、业务应用或 `SKILL.md` 提交上架前，请逐项核对以下 8 项准入标准：\n\n"
            "1. **唯一能力域正交（P-CHECK-1）**：不重复造底座已内置的导航栏、资料库、工具箱或文档转换轮子。\n"
            "2. **UI 槽位与青衡令牌正交（P-CHECK-2）**：前端样式 100% 使用 `var(--q-*)` 语义令牌，零硬编码色值、零 Emoji、零虚线边框。\n"
            "3. **JupyterHub 子路径与同源路由兼容（P-CHECK-3）**：前端请求与静态资源兼容 `/user/<name>/` 与 `/services/platform/` 同源路径。\n"
            "4. **AI 工具 / 技能 / 数字员工契约无冲突（P-CHECK-4）**：工具命名清晰唯义，不覆盖宿主内置核心工具名。\n"
            "5. **100% 纯内网断网自包含（P-CHECK-5）**：零公网 CDN 脚本、零 Google Fonts 外链、零外部遥测上报。\n"
            "6. **零硬编码地址、端口与凭据**：所有上游服务地址与鉴权信息均经环境变量（如 `DSH_OPEN_API_URL`）或后台配置注入。\n"
            "7. **标准包结构无私有篡改（P-CHECK-6）**：保持标准 `package.json` / `cordis.patch.yml` / `SKILL.md` 结构，运营展陈属性在管理台侧挂配置。\n"
            "8. **Web 容器产品形态与统一回收站适配**：禁止调用宿主机桌面 `Finder / 资源管理器 / 系统回收站`，交付物统一归档至工作空间可见目录并接入 7 天 `.trash/` 回收站。\n"
        ),
    }

    buf = io.BytesIO()
    fixed_dt = (2026, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, content in files.items():
            info = zipfile.ZipInfo(filename=arcname, date_time=fixed_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, content.encode("utf-8"))
    return buf.getvalue()


# ---- 标准 OpenAPI 3.1 数据契约模型 ----


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    message: str = Field(..., description="发送给智能体的对话消息或业务指令。")
    username: str | None = Field(default=None, description="目标员工账号（使用外部 `ak-*` 密钥调用时必填，受密钥 `subjects` 约束）。")
    preset_id: str | None = Field(default="standard", description="数字员工标识（需目标账号具备该专员可用授权）。")
    session_id: str | None = Field(default=None, description="多轮续聊会话 ID。")
    files: list[str] | None = Field(default=None, description="关联的个人工作空间相对路径列表。")
    stream: bool = Field(default=False, description="是否启用 SSE 流式返回（每 15s 自动输出 `: keepalive` 心跳）。")
    async_mode: bool = Field(default=False, alias="async", description="设为 `true` 时立即返回 HTTP 202 `job_id`，后台异步执行。")
    timeout_sec: int = Field(default=180, ge=15, le=600, description="单轮执行最长等待秒数（15~600，默认 180）。")


class AgentChatResponse(BaseModel):
    ok: bool = Field(..., description="本轮执行是否成功")
    id: str = Field(..., examples=["agentchat-1796295000123"])
    object: Literal["agent.chat.completion"] = "agent.chat.completion"
    username: str = Field(..., description="执行会话所属员工账号")
    preset_id: str = Field(..., description="执行的数字员工标识")
    session_id: str | None = Field(default=None, description="DSH 原生会话 ID")
    spawned: bool = Field(default=False, description="是否触发了休眠容器冷态唤醒")
    status: str = Field(default="completed", description="执行状态")
    reply: str = Field(default="", description="无损完整回复正文")
    deliverables: list[str] = Field(default_factory=list, description="工作空间产出交付物相对路径列表")


class OpenAIChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"] = Field(..., examples=["user"])
    content: str | list[dict[str, Any]] = Field(..., examples=["请概括迎峰度冬保供核心举措。"])


class OpenAIChatCompletionRequest(BaseModel):
    model: str = Field(
        default="dsh-fast",
        description="逻辑模型档位：`dsh-fast`（极速模式 · 默认）、`dsh-default`（思考模式）、`dsh-vl`（多模态视觉池）。",
        examples=["dsh-fast"],
    )
    messages: list[OpenAIChatMessage] = Field(..., description="OpenAI 标准对话消息数组")
    temperature: float | None = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=2048, ge=1)
    stream: bool = Field(default=False, description="是否启用标准 OpenAI SSE 流式输出")
    tools: list[dict[str, Any]] | None = Field(default=None, description="可选 Tool Calling 定义")


class DecisionEvaluateRequest(BaseModel):
    state: Any = Field(..., description="待评估的上下文状态（文本或 JSON 对象）")
    questions: dict[str, dict[str, Any]] = Field(
        ...,
        description="问题字典：`{key: {type: 'noul'|'choice'|'score', instructions: '...', choices: [...]}}`",
        examples=[{"need_thinking": {"type": "noul", "instructions": "是否需要开启深度思考模式？"}}],
    )


class DocConvertRequest(BaseModel):
    filename: str = Field(..., description="源文件名（原生支持 `.ofd`、`.doc/.docx/.xls/.xlsx/.ppt/.pptx/.pdf`）", examples=["红头通知.ofd"])
    content_base64: str = Field(..., description="源文件二进制内容的 Base64 编码")
    target_format: Literal["pdf", "docx", "xlsx", "pptx", "png_pages"] = Field(
        ..., description="目标转换格式（`.ofd` 支持含印章 `png_pages` 与嵌入透明可检索文本层的 `pdf`）"
    )
    dpi: int = Field(default=200, ge=72, le=300, description="光栅化分辨率")
    pages: str | None = Field(default=None, description="可选页码范围（如 `1-3`）")
    response_mode: Literal["json", "binary"] = Field(default="json", description="返回 JSON Base64 或直接返回二进制流")


class DocExtractRequest(BaseModel):
    filename: str = Field(..., description="待抽取文档文件名（原生支持 `.ofd`、`.doc/.docx/.xls/.xlsx/.ppt/.pptx/.pdf/.csv/.html`）")
    content_base64: str = Field(..., description="源文件二进制内容的 Base64 编码")
    include_chunks: bool = Field(default=False, description="是否同时返回按章节切分的检索分块数组")


class DocArchiveListRequest(BaseModel):
    filename: str = Field(..., description="压缩包文件名（支持 `.rar`、`.7z`、`.zip`）")
    content_base64: str = Field(..., description="压缩包二进制内容的 Base64 编码")


class DocArchiveExtractRequest(BaseModel):
    filename: str = Field(..., description="压缩包文件名")
    content_base64: str = Field(..., description="压缩包二进制内容的 Base64 编码")
    member: str = Field(..., description="待提取的包内成员相对路径")


class AutomationTriggerRequest(BaseModel):
    username: str = Field(..., description="目标获准入员工的账号")
    prompt: str | None = Field(default=None, description="任务指令")
    preset_id: str | None = Field(default=None, description="数字员工标识")
    session_id: str | None = Field(default=None, description="续跑会话 ID")
    wait: bool = Field(default=True, description="是否同步等待")
    timeout_sec: int = Field(default=180, ge=15, le=600, description="超时秒数（15~600，默认 180）")


class McpJsonRpcRequest(BaseModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: int | str = Field(default=1)
    method: Literal["initialize", "ping", "tools/list", "tools/call"] = Field(default="tools/list")
    params: dict[str, Any] | None = Field(default=None)


def build_open_gateway_openapi_spec(
    *,
    registry: OpenCapabilityRegistry,
    public_origin: str,
    server_base_path: str = "/services/platform",
    product_name: str = "渝电小信",
) -> dict[str, Any]:
    categories = registry.list_categories()
    defs_by_id = {d["id"]: d for d in registry.list_definitions()}
    cat_title_by_id = {c["category_id"]: c["title"] for c in categories}

    def _tag_for_service(sid: str, fallback_cid: str) -> str:
        d = defs_by_id.get(sid) or {}
        if d.get("category"):
            return str(d["category"])
        return cat_title_by_id.get(fallback_cid) or fallback_cid

    ref_router = APIRouter()

    @ref_router.post(
        "/api/open/v1/agent/chat",
        tags=[_tag_for_service("agent", "agent")],
        summary="发起或续接个人数字员工多轮对话（无损同步 / 15s 心跳 SSE / async 202 异步作业）",
        response_model=AgentChatResponse,
    )
    async def _doc_agent_chat(body: Annotated[AgentChatRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/agent/jobs/{job_id}",
        tags=[_tag_for_service("agent", "agent")],
        summary="轮询查询异步智能体对话作业状态与产出交付物",
    )
    async def _doc_agent_job(job_id: str = PathParam(..., description="异步任务 ID（如 `job-...`）")):
        return None

    @ref_router.get(
        "/api/open/v1/agent/sessions",
        tags=[_tag_for_service("agent", "agent")],
        summary="查询个人智能体历史会话列表",
    )
    async def _doc_agent_sessions(
        username: str | None = Query(default=None),
        preset_id: str | None = Query(default=None),
        q: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
    ):
        return None

    @ref_router.get(
        "/api/open/v1/agent/sessions/{session_id}/messages",
        tags=[_tag_for_service("agent", "agent")],
        summary="查询指定会话的多轮消息与工作空间交付物",
    )
    async def _doc_agent_session_messages(
        session_id: str = PathParam(...),
        username: str | None = Query(default=None),
    ):
        return None

    @ref_router.post(
        "/api/open/v1/llm/v1/chat/completions",
        tags=[_tag_for_service("llm", "llm")],
        summary="OpenAI 兼容极速/思考两档模型推理接口（支持 System-One 200ms 自动升档）",
    )
    async def _doc_llm_chat_completions(body: Annotated[OpenAIChatCompletionRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/llm/v1/models",
        tags=[_tag_for_service("llm", "llm")],
        summary="查询可用逻辑大模型池列表（OpenAI /v1/models 兼容）",
    )
    async def _doc_llm_models():
        return None

    @ref_router.post(
        "/api/open/v1/decision/evaluate",
        tags=[_tag_for_service("decision", "llm")],
        summary="System-One 快速结构化决策接口（兼容 Jev / Strands Decider / OpenAI Structured）",
    )
    async def _doc_decision_evaluate(body: Annotated[DecisionEvaluateRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/convert",
        tags=[_tag_for_service("doc", "doc")],
        summary="OFD / Office / 旧版二进制文档 / PDF 高保真格式转换与含印章转图",
    )
    async def _doc_convert(body: Annotated[DocConvertRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/extract",
        tags=[_tag_for_service("doc", "doc")],
        summary="OFD / Word / Excel / PPT / PDF 结构化 Markdown 与表格抽取",
    )
    async def _doc_extract(body: Annotated[DocExtractRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/archive/list",
        tags=[_tag_for_service("doc", "doc")],
        summary="RAR / 7z / ZIP 压缩包目录安全预览",
    )
    async def _doc_archive_list(body: Annotated[DocArchiveListRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/archive/extract",
        tags=[_tag_for_service("doc", "doc")],
        summary="RAR / 7z / ZIP 单文件安全限额提取",
    )
    async def _doc_archive_extract(body: Annotated[DocArchiveExtractRequest, Body()]):
        return None

    @ref_router.post(
        "/api/open/v1/doc/pdf/watermark",
        tags=[_tag_for_service("doc", "doc")],
        summary="PDF / OFD / Office 斜向防泄密文字水印",
    )
    async def _doc_pdf_watermark():
        return None

    @ref_router.post(
        "/api/open/v1/doc/pdf/manipulate",
        tags=[_tag_for_service("doc", "doc")],
        summary="多文档混排合并、PDF 按页拆分提取、删页与旋转",
    )
    async def _doc_pdf_manipulate():
        return None

    @ref_router.post(
        "/api/open/v1/doc/word/clean",
        tags=[_tag_for_service("doc", "doc")],
        summary="Word 标准公文模板格式规范清洗与多份材料合册成稿",
    )
    async def _doc_word_clean():
        return None

    @ref_router.get(
        "/api/open/v1/library/list",
        tags=[_tag_for_service("library", "doc")],
        summary="列举个人资料库目录与文件（严格拦截隐藏目录）",
    )
    async def _doc_lib_list(
        path: str = Query(default="", description="工作空间内相对目录路径"),
        username: str | None = Query(default=None),
    ):
        return None

    @ref_router.get(
        "/api/open/v1/library/search",
        tags=[_tag_for_service("library", "doc")],
        summary="个人资料库全文与分块检索（实例休眠时自动直查平台索引）",
    )
    async def _doc_lib_search(
        q: str = Query(..., description="检索关键词"),
        path: str = Query(default="", description="可选目录前缀过滤"),
        username: str | None = Query(default=None),
    ):
        return None

    @ref_router.post(
        "/api/open/v1/library/upload",
        tags=[_tag_for_service("library", "doc")],
        summary="同源流式上传文件至个人资料库",
    )
    async def _doc_lib_upload(
        path: str = Query(default="个人上传与笔记", description="目标相对目录路径"),
        username: str | None = Query(default=None),
    ):
        return None

    @ref_router.get(
        "/api/open/v1/library/download",
        tags=[_tag_for_service("library", "doc")],
        summary="同源流式下载个人资料库文件",
    )
    async def _doc_lib_download(
        path: str = Query(..., description="文件相对路径"),
        username: str | None = Query(default=None),
    ):
        return None

    @ref_router.get(
        "/api/open/v1/kb/spaces",
        tags=[_tag_for_service("kb", "doc")],
        summary="查询当前可见的公司公共知识空间与专属 Token 知识空间",
    )
    async def _doc_kb_spaces(
        refresh: bool = Query(default=False, description="是否强制刷新在线空间列表"),
        username: str | None = Query(default=None),
    ):
        return None

    @ref_router.post(
        "/api/open/v1/kb/search",
        tags=[_tag_for_service("kb", "doc")],
        summary="跨公司公共与员工专属知识空间执行多令牌并发 ReRank 检索",
    )
    async def _doc_kb_search():
        return None

    @ref_router.post(
        "/api/open/v1/speech/diarize",
        tags=[_tag_for_service("speech", "multimodal")],
        summary="便捷语音说话人分离转写（自动注入 diarize=true 与 diarized_json）",
    )
    async def _doc_speech_diarize():
        return None

    @ref_router.get(
        "/api/open/v1/idp/directory",
        tags=[_tag_for_service("idp", "idp")],
        summary="查询组织架构与实名人员目录",
    )
    async def _doc_idp_directory():
        return None

    @ref_router.get(
        "/api/open/v1/idp/user_groups",
        tags=[_tag_for_service("idp", "idp")],
        summary="查询平台内部角色组分配映射",
    )
    async def _doc_idp_groups():
        return None

    @ref_router.get(
        "/api/open/v1/directory/presets",
        tags=[_tag_for_service("directory", "idp")],
        summary="查询当前调用方可用数字员工（Presets）清单",
    )
    async def _doc_dir_presets(username: str | None = Query(default=None)):
        return None

    @ref_router.get(
        "/api/open/v1/directory/skills",
        tags=[_tag_for_service("directory", "idp")],
        summary="查询当前调用方可用专业技能（Skills）清单",
    )
    async def _doc_dir_skills(username: str | None = Query(default=None)):
        return None

    @ref_router.post(
        "/api/open/v1/automation/trigger",
        tags=[_tag_for_service("automation", "automation")],
        summary="冷态唤醒目标员工隔离实例投递无人值守任务",
    )
    async def _doc_automation_trigger(body: Annotated[AutomationTriggerRequest, Body()]):
        return None

    @ref_router.get(
        "/api/open/v1/catalog",
        tags=[_tag_for_service("idp", "idp")],
        summary="查询当前调用方可用公共服务目录与分类健康状态",
    )
    async def _doc_open_catalog():
        return None

    mcp_tag = cat_title_by_id.get("mcp") or "标准 MCP 工具协议网关"

    @ref_router.post(
        "/api/open/v1/mcp",
        tags=[mcp_tag],
        summary="多能力域按需组合 Streamable-HTTP MCP 端点（JSON-RPC 2.0）",
    )
    async def _doc_combo_mcp(
        body: Annotated[McpJsonRpcRequest, Body()],
        services: str = Query(default="doc,idp,decision"),
    ):
        return None

    @ref_router.post(
        "/api/open/v1/{service_id}/mcp",
        tags=[mcp_tag],
        summary="单能力域独立 Streamable-HTTP MCP 端点（JSON-RPC 2.0）",
    )
    async def _doc_single_mcp(
        body: Annotated[McpJsonRpcRequest, Body()],
        service_id: str = PathParam(...),
    ):
        return None

    spec = get_openapi(
        title=f"{product_name} · 平台开放服务中心接口规范",
        version=get_platform_version(),
        openapi_version="3.1.0",
        summary=f"{product_name} 内网多用户智能体平台底座 —— 双向真流式开放能力网关统一 OpenAPI 3.1 契约",
        description=(
            "本服务中心基于 **FastAPI OpenAPI 3.1** 与离线内置 **Scalar API Reference** 实时生成，分类顺序由后台 `open_service_categories` 动态驱动。\n\n"
            "1. **外部业务系统 / 自动化脚本**：`<门户地址>/services/platform/api/open/v1/...`，携带 `Authorization: Bearer ak-<分权密钥>`；\n"
            "2. **个人工作台容器内脚本 / 插件**：免密直连本机安全回环 `http://127.0.0.1:18935/api/open/v1/...` 或使用 `dsh-open` CLI；\n"
            "3. **页面在线调试**：点击右侧 **Test Request** 即可使用当前登录态或填入 `ak-*` 密钥在线实测。"
        ),
        routes=ref_router.routes,
    )

    clean_origin = str(public_origin or "").strip().rstrip("/")
    base_prefix = str(server_base_path or "").rstrip("/")
    servers: list[dict[str, str]] = []
    if base_prefix:
        servers.append({"url": base_prefix, "description": "当前门户同源入口（推荐在线调试）"})
    if clean_origin:
        servers.append({"url": f"{clean_origin}{base_prefix}", "description": "平台统一对外门户"})
    servers.append({"url": "http://127.0.0.1:18935", "description": "个人工作台容器内免密安全回环"})
    spec["servers"] = servers

    comps = spec.setdefault("components", {})
    comps["securitySchemes"] = {
        "BearerKeyAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "ak-* / ServiceToken",
            "description": "运营管理台签发的分权接入密钥 `ak-...`（支持 `scopes` 与 `subjects` 人员边界）或场景服务令牌。",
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
            "description": "浏览器统一身份登录后的同源会话 Cookie。",
        },
    }
    spec["security"] = [
        {"BearerKeyAuth": []},
        {"ApiKeyHeader": []},
        {"PlatformSessionCookie": []},
    ]

    paths = spec.setdefault("paths", {})
    for defn in registry.list_definitions():
        if defn.get("mode") != "upstream_pool":
            continue
        sid = defn["id"]
        title = defn.get("title") or sid
        desc = defn.get("description") or ""
        urls = defn.get("urls") or []
        tag_name = str(defn.get("category") or cat_title_by_id.get("custom") or "自定义扩展服务")
        status_line = (
            f"当前已挂载 **{len(urls)}** 个后端算力节点（双向真流式透传 + `least-inflight` 负载均衡）。"
            if urls
            else "当前尚未配置后端节点 URL（未配置时调用返回 HTTP 503 `service_unconfigured`）。"
        )

        norm_eps = normalize_service_endpoints(defn.get("endpoints") or [])
        for ep in norm_eps:
            ep_path = re.sub(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}", r"{\1}", ep["path"])
            full_route = f"/api/open/v1/{sid}{ep_path}"
            m_low = ep["method"].lower()
            op_entry: dict[str, Any] = {
                "operationId": f"{sid}_{ep['operation_id']}",
                "tags": [tag_name],
                "summary": f"[{title}] {ep.get('summary') or ep_path}",
                "description": "\n\n".join(p for p in (ep.get("description") or desc, status_line) if p),
                "responses": {
                    "200": {"description": "上游服务响应"},
                    "503": {"description": "尚未配置后端算力节点 URL（`service_unconfigured`）"},
                },
            }
            if ep.get("parameters"):
                op_entry["parameters"] = [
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
                media_obj: dict[str, Any] = {"schema": ep.get("request_body_schema") or {"type": "object"}}
                if ep.get("sample_body") is not None:
                    media_obj["example"] = ep["sample_body"]
                op_entry["requestBody"] = {"required": False, "content": {ctype: media_obj}}
            paths.setdefault(full_route, {})[m_low] = op_entry

        if not defn.get("builtin") and (defn.get("expose_as_plugin") or defn.get("mcp_tools")):
            mcp_route = f"/api/open/v1/{sid}/mcp"
            paths.setdefault(mcp_route, {})["post"] = {
                "operationId": f"{sid}_mcp_jsonrpc",
                "tags": [tag_name],
                "summary": f"[{title}] 标准 Streamable-HTTP MCP 工具端点",
                "description": f"{desc}\n\n已编译 MCP 工具数：{len(defn.get('mcp_tools') or [])}。",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/McpJsonRpcRequest"},
                        }
                    },
                },
                "responses": {"200": {"description": "标准 MCP JSON-RPC 2.0 响应"}},
            }

        if sid in ("doc", "decision") or norm_eps:
            continue
        route_key = f"/api/open/v1/{sid}/{{subpath}}"
        paths[route_key] = {
            "post": {
                "tags": [tag_name],
                "summary": f"{title}（双向流式透传路由池 · POST）",
                "description": f"{desc}\n\n{status_line}",
                "parameters": [
                    {
                        "name": "subpath",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "default": "ocr" if sid == "vision" else "v1/audio/transcriptions" if sid == "speech" else "v1/infer"},
                    }
                ],
                "requestBody": {
                    "required": False,
                    "content": {
                        "application/json": {"schema": {"type": "object", "additionalProperties": True}},
                        "multipart/form-data": {
                            "schema": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}
                        },
                    },
                },
                "responses": {
                    "200": {"description": "双向流式透传上游响应（JSON / SSE / 音频流 / HTTP 206 Range）"},
                    "503": {"description": "尚未配置后端算力节点 URL（`service_unconfigured`）"},
                },
            },
            "get": {
                "tags": [tag_name],
                "summary": f"{title}（双向流式透传路由池 · GET）",
                "description": f"{desc}\n\n{status_line}",
                "parameters": [
                    {
                        "name": "subpath",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string", "default": "healthz"},
                    }
                ],
                "responses": {"200": {"description": "流式透传上游响应"}},
            },
        }

    # 按 open_service_categories 的 sort_order 动态输出有序 OpenAPI Tags（零写死固定 Tag 列表）
    used_tags: set[str] = set()
    for path_item in paths.values():
        if isinstance(path_item, dict):
            for op_obj in path_item.values():
                if isinstance(op_obj, dict):
                    for tg in op_obj.get("tags") or []:
                        used_tags.add(str(tg))
    ordered_tags: list[dict[str, str]] = []
    seen_tag_names: set[str] = set()
    for c in categories:
        tname = c["title"]
        if tname in used_tags and tname not in seen_tag_names:
            ordered_tags.append({"name": tname})
            seen_tag_names.add(tname)
    for extra_t in sorted(used_tags - seen_tag_names):
        ordered_tags.append({"name": extra_t})
    spec["tags"] = ordered_tags

    return spec


def register_service_center_routes(
    app: FastAPI,
    prefix: str,
    *,
    engine=None,
    registry: OpenCapabilityRegistry,
    automation_keys: AutomationKeyStore,
    services: ServiceStore,
    identify: Callable[[Request], tuple[str | None, str | None]],
    require_admin: Callable[[Request], tuple[str | None, Any]] | None = None,
    service_token: str,
    public_origin: str,
    service_path: str = "/services/platform",
) -> None:
    """挂载 OpenAPI 3.1 动态规范端点与离线内置 Scalar 服务中心门户（兼容 Chromium 88）。"""

    def _is_authorized_reader(request: Request) -> bool:
        x_key = (request.headers.get("x-api-key") or "").strip()
        auth = (request.headers.get("authorization") or "").strip()
        bearer = x_key or (auth[7:].strip() if auth.lower().startswith("bearer ") else "")
        if bearer:
            if service_token and hmac.compare_digest(bearer, service_token):
                return True
            if services.verify_token(bearer):
                return True
            matched_ak = automation_keys.verify_and_touch(bearer, service_id="openapi")
            if matched_ak is not None and not matched_ak.get("_rate_limited_reason"):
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
        prod_name = get_product_name(engine or registry.engine)
        spec = build_open_gateway_openapi_spec(
            registry=registry,
            public_origin=public_origin,
            server_base_path=effective_base,
            product_name=prod_name,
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
        favicon_url = f"{service_path}/ops-assets/brand-logo.png?v=20261207e"
        prod_name = get_product_name(engine or registry.engine)
        q_theme = (request.query_params.get("theme") or "").strip().lower()
        forced_theme: Literal["dark", "light"] | None = (
            "dark" if q_theme == "dark" else ("light" if q_theme == "light" else None)
        )

        resp = get_scalar_api_reference(
            openapi_url=openapi_url,
            scalar_js_url=scalar_js_url,
            scalar_favicon_url=favicon_url,
            title=f"{prod_name} · 服务中心（OpenAPI 3.1 接口手册与在线调试台）",
            layout=Layout.MODERN,
            dark_mode=(True if forced_theme == "dark" else (False if forced_theme == "light" else None)),
            force_dark_mode_state=forced_theme,
            default_open_all_tags=True,
            expand_all_model_sections=False,
            with_default_fonts=False,
            telemetry=False,
            show_developer_tools="never",
            agent=AgentScalarConfig(disabled=True),
            custom_css=(
                ":root { --scalar-font: 'HarmonyOS Sans SC', 'PingFang SC', 'Microsoft YaHei UI', "
                "'Microsoft YaHei', system-ui, -apple-system, BlinkMacSystemFont, sans-serif; "
                "--scalar-color-accent: #006B5B; --full-height: 100vh; }\n"
                "html, body, #app { min-height: 100vh; min-height: 100dvh; }\n"
                ".scalar-app, .references-layout { min-height: 100vh; min-height: 100dvh; --full-height: 100vh !important; }\n"
                ".scalar-app .h-dvh { height: 100vh; height: 100dvh; }\n"
                ".scalar-app .max-h-dvh { max-height: 100vh; max-height: 100dvh; }\n"
                "@supports (height: 100dvh) {\n"
                "  :root { --full-height: 100dvh; }\n"
                "  .scalar-app, .references-layout { --full-height: 100dvh !important; }\n"
                "}\n"
                "@media (max-width: 1366px) {\n"
                "  :root { --refs-sidebar-width: 236px; --scalar-sidebar-width: 236px; }\n"
                "  .section-container, .section-accordion-wrapper { padding-left: 28px !important; padding-right: 28px !important; }\n"
                "  .introduction-section .section-columns { flex-direction: column !important; gap: 20px !important; }\n"
                "  .introduction-section .section-column { width: 100% !important; max-width: 100% !important; min-width: 0 !important; }\n"
                "  .scalar-app header, .references-header { flex-wrap: wrap !important; gap: 8px !important; height: auto !important; }\n"
                "}\n"
                "@media (min-width: 768px) and (max-width: 999px) {\n"
                "  :root { --refs-sidebar-width: 224px; --scalar-sidebar-width: 224px; --scalar-header-height: 0px; --refs-header-height: 0px; }\n"
                "  .scalar-api-references-standalone-mobile:not(.references-classic) { --scalar-header-height: 0px !important; }\n"
                "  .references-layout {\n"
                "    --refs-sidebar-height: calc(100vh - var(--scalar-custom-header-height, 0px)) !important;\n"
                "    grid-template-columns: var(--refs-sidebar-width, 224px) minmax(0, 1fr) !important;\n"
                "    grid-template-rows: var(--scalar-header-height, 0px) repeat(2, auto) !important;\n"
                "    grid-template-areas: \"header header\" \"navigation rendered\" \"footer footer\" !important;\n"
                "  }\n"
                "  .references-layout > .t-doc__sidebar {\n"
                "    display: flex !important;\n"
                "    position: sticky !important;\n"
                "    top: var(--refs-header-height, 0px) !important;\n"
                "    height: 100vh !important;\n"
                "    height: 100dvh !important;\n"
                "    height: var(--refs-sidebar-height, 100vh) !important;\n"
                "    width: var(--refs-sidebar-width, 224px) !important;\n"
                "  }\n"
                "  @supports (height: 100dvh) {\n"
                "    .references-layout {\n"
                "      --refs-sidebar-height: calc(100dvh - var(--scalar-custom-header-height, 0px)) !important;\n"
                "    }\n"
                "    .references-layout > .t-doc__sidebar {\n"
                "      height: var(--refs-sidebar-height, 100dvh) !important;\n"
                "    }\n"
                "  }\n"
                "  .references-layout > .t-doc__header { display: none !important; }\n"
                "  .references-rendered { position: relative !important; min-width: 0 !important; }\n"
                "}"
            ),
        )
        html_str = resp.body.decode("utf-8", errors="replace")
        theme_boot_js = (
            "(function(cfg){if(cfg&&typeof cfg==='object'){cfg.proxyUrl='';}"
            "try{"
            "var qp=new URLSearchParams(window.location.search||'').get('theme');"
            "var st=qp||localStorage.getItem('dsh.ops.theme')||localStorage.getItem('dsh-theme')||'';"
            "var dark=(st==='dark')||(st!=='light'&&window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);"
            "if(cfg.darkMode===undefined)cfg.darkMode=dark;"
            "localStorage.setItem('isDark',dark?'true':'false');"
            "document.body.classList.toggle('dark-mode',dark);"
            "document.body.classList.toggle('light-mode',!dark);"
            "}catch(e){}return Scalar.createApiReference('#app',cfg);})("
        )
        if 'Scalar.createApiReference("#app", ' in html_str:
            html_str = html_str.replace('Scalar.createApiReference("#app", ', theme_boot_js, 1)
        if "<head>" in html_str:
            html_str = html_str.replace("<head>", f"<head>\n{_CHROME88_COMPAT_SHIM}", 1)
        else:
            html_str = _CHROME88_COMPAT_SHIM + html_str
        return Response(
            content=html_str.encode("utf-8"),
            status_code=200,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    async def get_extension_starter_kit_zip():
        headers = {
            "Content-Disposition": 'attachment; filename="dsh-extension-starter-kit.zip"',
            "Cache-Control": "no-store",
        }
        env_zip = (os.environ.get("DSH_STARTER_KIT_ZIP") or "").strip()
        resolved_parents = Path(__file__).resolve().parents
        cands = [Path(env_zip)] if env_zip else []
        if len(resolved_parents) > 3:
            cands.append(resolved_parents[3] / "docs" / "渝电小信底座扩展开发手册与脚手架包.zip")
        cands.append(Path("/srv/platform/docs/渝电小信底座扩展开发手册与脚手架包.zip"))
        for cand in cands:
            if cand.is_file():
                return FileResponse(path=str(cand), media_type="application/zip", headers=headers)

        prod_name = get_product_name(engine or registry.engine)
        payload = build_extension_starter_kit_zip_bytes(product_name=prod_name)
        return Response(content=payload, media_type="application/zip", headers=headers)

    async def get_admin_api_client_frame(request: Request):
        if require_admin is not None:
            _, adm_err = require_admin(request)
            if adm_err is not None:
                return adm_err
        elif not _is_authorized_reader(request):
            return JSONResponse({"error": "需要平台管理员会话"}, status_code=401)

        req_path = request.url.path.rstrip("/")
        base_root = service_path if req_path.startswith(service_path) else ""
        scalar_js_url = f"{base_root}/api-docs/assets/scalar.js"
        proxy_url = f"{base_root}/api/admin/api-client/proxy"

        q_sid = str(request.query_params.get("service_id") or "").strip().lower()
        q_nid = str(request.query_params.get("model_node_id") or "").strip()
        auto_open = str(request.query_params.get("auto_open") or "1").strip().lower() not in ("0", "false", "no")

        initial_spec: dict[str, Any]
        if q_sid:
            d = registry.get_definition(q_sid)
            if d:
                initial_spec = build_single_service_openapi_spec(d)
            else:
                initial_spec = build_single_service_openapi_spec({"id": q_sid, "title": q_sid, "urls": []})
        elif q_nid:
            node = registry._lookup_model_pool_node(q_nid) or {}
            proto = normalize_protocol(node.get("protocol"))
            raw_ep = str(node.get("endpoint_url") or node.get("base_url") or "").strip()
            default_target = (
                "http://model-gateway:4000/v1/messages"
                if proto == "anthropic"
                else "http://model-gateway:4000/v1/chat/completions"
            )
            target_url = resolve_exact_llm_target_url(raw_ep, protocol=proto) if raw_ep else default_target
            parsed_target = urllib.parse.urlsplit(target_url)
            if parsed_target.scheme and parsed_target.netloc:
                srv_u = f"{parsed_target.scheme}://{parsed_target.netloc}"
                chat_path = parsed_target.path or ("/v1/messages" if proto == "anthropic" else "/v1/chat/completions")
            else:
                srv_u = "http://model-gateway:4000"
                chat_path = "/v1/messages" if proto == "anthropic" else "/v1/chat/completions"
            query_params = [
                {"name": k, "in": "query", "required": False, "default": v}
                for k, v in urllib.parse.parse_qsl(parsed_target.query, keep_blank_values=True)
                if k
            ]
            up_model = str(node.get("upstream") or q_nid or "model")
            node_endpoints: list[dict[str, Any]] = [
                {
                    "operation_id": "chat_completions",
                    "method": "POST",
                    "path": chat_path,
                    "summary": f"发送对话请求 ({chat_path})",
                    **({"parameters": query_params} if query_params else {}),
                    "sample_body": {
                        "model": up_model,
                        "messages": [{"role": "user", "content": "你好，请用一句话做连通性自检。"}],
                        "temperature": 0.2,
                        "max_tokens": 128,
                        "stream": False,
                    },
                },
            ]
            if chat_path.lower().endswith("/chat/completions"):
                models_path = chat_path[: -len("/chat/completions")] + "/models"
                node_endpoints.append(
                    {
                        "operation_id": "list_models",
                        "method": "GET",
                        "path": models_path,
                        "summary": f"读取上游可用模型列表 ({models_path})",
                        **({"parameters": query_params} if query_params else {}),
                    }
                )
            initial_spec = build_single_service_openapi_spec(
                {
                    "id": q_nid,
                    "title": str(node.get("name") or q_nid),
                    "description": "在线发包调试模型节点（服务端自动注入已保存的密钥与自定义请求头）",
                    "urls": [srv_u],
                    "endpoints": node_endpoints,
                }
            )
        else:
            initial_spec = build_single_service_openapi_spec(
                {
                    "id": "http-debug",
                    "title": "在线接口调试台",
                    "urls": ["http://doc-service:8090"],
                    "health_path": "/healthz",
                }
            )

        boot_payload = json.dumps(
            {
                "scalarJsUrl": scalar_js_url,
                "proxyUrl": proxy_url,
                "serviceId": q_sid,
                "modelNodeId": q_nid,
                "autoOpenClient": auto_open,
                "initialSpec": initial_spec,
            },
            ensure_ascii=False,
        ).replace("</", "<\\/")
        html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN" translate="no" class="notranslate">
<head>
<meta charset="utf-8" />
<meta name="google" content="notranslate" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>在线接口调试台</title>
{_CHROME88_COMPAT_SHIM}
<style>
  html, body {{ margin: 0; padding: 0; height: 100%; min-height: 100vh; min-height: 100dvh; font-family: 'HarmonyOS Sans SC', 'PingFang SC', 'Microsoft YaHei UI', system-ui, sans-serif; }}
  :root {{ --scalar-color-accent: #006B5B; --full-height: 100vh; }}
  .scalar-app, .references-layout {{ min-height: 100vh; min-height: 100dvh; --full-height: 100vh !important; }}
  .scalar-app .h-dvh {{ height: 100vh; height: 100dvh; }}
  @supports (height: 100dvh) {{ :root {{ --full-height: 100dvh; }} .scalar-app, .references-layout {{ --full-height: 100dvh !important; }} }}
  .references-header, .t-doc__header {{ display: none !important; }}
</style>
</head>
<body>
<div id="app"></div>
<script src="{scalar_js_url}"></script>
<script>
(function() {{
  var BOOT = {boot_payload};
  var activeServiceId = BOOT.serviceId || "";
  var activeModelNodeId = BOOT.modelNodeId || "";
  var scalarApp = null;

  function resolveDark() {{
    try {{
      var qp = new URLSearchParams(window.location.search || "").get("theme");
      var st = qp || localStorage.getItem("dsh.ops.theme") || localStorage.getItem("dsh-theme") || "";
      return (st === "dark") || (st !== "light" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    }} catch (e) {{
      return false;
    }}
  }}

  function proxyFetch(input, init) {{
    var rawUrl = typeof input === "string" ? input : (input && input.url ? input.url : String(input));
    var opts = Object.assign({{}}, init || {{}});
    var hdrs = new Headers(opts.headers || (typeof input === "object" && input && input.headers ? input.headers : undefined) || {{}});
    if (activeServiceId) hdrs.set("X-DSH-Debug-Service-Id", activeServiceId);
    if (activeModelNodeId) hdrs.set("X-DSH-Debug-Model-Node-Id", activeModelNodeId);
    opts.headers = hdrs;
    opts.credentials = "same-origin";

    var finalUrl = rawUrl;
    var origin = window.location.origin;
    if (rawUrl.indexOf("scalar_url=") === -1 && rawUrl.indexOf(BOOT.proxyUrl) !== 0) {{
      if (/^https?:\\/\\//i.test(rawUrl) && rawUrl.indexOf(origin + "/") !== 0) {{
        finalUrl = BOOT.proxyUrl + "?scalar_url=" + encodeURIComponent(rawUrl);
      }}
    }}
    return window.fetch(finalUrl, opts);
  }}

  function mountSpec(specObj, autoOpen) {{
    var dark = resolveDark();
    try {{
      localStorage.setItem("isDark", dark ? "true" : "false");
    }} catch (e) {{}}
    document.body.classList.toggle("dark-mode", dark);
    document.body.classList.toggle("light-mode", !dark);
    var host = document.getElementById("app");
    host.innerHTML = "";
    if (typeof Scalar !== "undefined" && Scalar.createApiReference) {{
      scalarApp = Scalar.createApiReference("#app", {{
        content: specObj,
        proxyUrl: "",
        darkMode: dark,
        layout: "modern",
        withDefaultFonts: false,
        telemetry: false,
        showDeveloperTools: "never",
        hideDownloadButton: true,
        defaultOpenAllTags: true,
        agent: {{ disabled: true }},
        customFetch: proxyFetch
      }});
      if (autoOpen) {{
        setTimeout(function() {{
          var btn = document.querySelector(".show-api-client-button");
          if (btn && typeof btn.click === "function") btn.click();
        }}, 260);
      }}
    }}
  }}

  window.addEventListener("message", function(ev) {{
    if (ev.origin !== window.location.origin) return;
    var msg = ev.data || {{}};
    if (msg.type === "dsh:scalar-debug-spec" && msg.spec) {{
      if (typeof msg.serviceId === "string") activeServiceId = msg.serviceId;
      if (typeof msg.modelNodeId === "string") activeModelNodeId = msg.modelNodeId;
      mountSpec(msg.spec, msg.autoOpenClient !== false);
    }}
  }});

  mountSpec(BOOT.initialSpec, BOOT.autoOpenClient);
  if (window.parent && window.parent !== window) {{
    window.parent.postMessage({{ type: "dsh:scalar-frame-ready" }}, window.location.origin);
  }}
}})();
</script>
</body>
</html>"""
        return Response(
            content=html_doc.encode("utf-8"),
            status_code=200,
            media_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "frame-ancestors 'self'",
            },
        )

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
    app.add_api_route(
        prefix + "/api/admin/api-client/frame",
        get_admin_api_client_frame,
        methods=["GET"],
        include_in_schema=False,
    )
    app.add_api_route(
        prefix + "/api/public/extension-starter-kit.zip",
        get_extension_starter_kit_zip,
        methods=["GET"],
        include_in_schema=False,
    )
