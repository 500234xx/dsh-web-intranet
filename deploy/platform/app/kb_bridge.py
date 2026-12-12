"""公司级知识服务底座（sgcc-bdc v1.7.3）精确协议适配层与双模 RRF 融合器（ADR 0010）。

严格遵循《公司级知识服务底座接口服务说明（v1.7.3.20261112）》：
- 统一单一永久鉴权头 `Authorization: Bearer ${TOKEN}`（无需 SM2/SM4 个人加密头）；
- `2.4.5 batchUpdateChunks`：POST `/api/sgcc-bdc/service` 批量写入/覆盖切片（带 ARG1~ARG4 过滤属性）；
- `2.4.7 chunksBatchDelete`：POST `/api/sgcc-bdc/service` 精准删除旧切片，发包前强制断言
  `document_ids` 或 `ids` 为非空列表（严防手册第 58 页「全空清空整库」事故！）；
- `2.1.5 chunksQuery`：POST `/api/sgcc-bdc/service` 强制 `bool_return_document_info=False`、
  `rerank_flag=True`、`document_ids` 逗号拼接与实时 ACL 二次校验；
- `2.1.6 ragRecall` / `2.3.1 spacePage` (GET `/api/sgcc-bdc/doHttpService`) / `2.3.8 getRagList`；
- `2.2.7 EmbeddingChunk` / `2.2.8 RerankChunk` 供能力槽兼容转发；
- 未启用或未配置知识底座时，所有检索自动平滑降级到本地 PostgreSQL FTS + 可选槽位 RRF 融合。
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

import httpx

from app.foundation import ConfigStore

logger = logging.getLogger("dsh.platform.kb_bridge")

SETTINGS_CONFIG_KEY = "collab_kb_settings"
TOKEN_MASK = "******"
_WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")


def default_collab_kb_settings() -> dict[str, Any]:
    return {
        "kb_enabled": False,
        "kb_base_url": (os.environ.get("DSH_SGCC_KB_BASE_URL") or "").strip().rstrip("/"),
        "kb_bearer_token": (os.environ.get("DSH_SGCC_KB_TOKEN") or "").strip(),
        "kb_knowledge_base_id": (os.environ.get("DSH_SGCC_KB_ID") or "").strip(),
        "kb_recall_num": 10,
        "kb_rerank_score": 0.35,
        "kb_timeout_sec": 15.0,
        "kb_public_spaces": [],
        "index_night_enabled": True,
        "index_night_window": (os.environ.get("DSH_LIBRARY_NIGHT_WINDOW") or "01:00-06:00").strip(),
        "index_llm_tier": (os.environ.get("DSH_LIBRARY_INDEX_TIER") or "dsh-fast").strip(),
        "index_max_concurrency": 2,
        "univer_collab_url": (os.environ.get("DSH_UNIVER_COLLAB_URL") or "http://univer-collab:8095").strip().rstrip("/"),
    }


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return default


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        return max(lo, min(hi, float(val)))
    except (TypeError, ValueError):
        return default


def normalize_public_spaces(raw_list: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_list, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("space_id") or item.get("ID") or "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        access_mode = str(item.get("access_mode") or "all").strip().lower()
        if access_mode not in ("all", "assigned"):
            access_mode = "all"
        allowed_users = sorted(
            {
                str(u).strip()
                for u in (item.get("allowed_users") or [])
                if str(u or "").strip()
            }
        )
        dept_labels = [
            str(d).strip()
            for d in (item.get("dept_labels") or [])
            if str(d or "").strip()
        ]
        out.append(
            {
                "space_id": sid,
                "name": str(item.get("name") or item.get("NAME") or sid).strip()[:160],
                "rag_id": str(item.get("rag_id") or "").strip()[:128],
                "synopsis": str(item.get("synopsis") or item.get("SPACE_SYNOPSIS") or "").strip()[:400],
                "doc_num": str(item.get("doc_num") or item.get("DOC_NUM") or "").strip()[:32],
                "access_mode": access_mode,
                "allowed_users": allowed_users,
                "dept_labels": dept_labels,
            }
        )
    return out


def load_collab_kb_settings(engine, *, mask_secret: bool = False) -> dict[str, Any]:
    cfg = default_collab_kb_settings()
    try:
        raw = ConfigStore(engine).get_all().get(SETTINGS_CONFIG_KEY) or ""
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                cfg.update(parsed)
    except Exception as exc:
        logger.warning("读取 collab_kb_settings 失败，回退默认值: %s", exc)

    cfg["kb_enabled"] = bool(cfg.get("kb_enabled"))
    cfg["kb_base_url"] = str(cfg.get("kb_base_url") or "").strip().rstrip("/")
    cfg["kb_bearer_token"] = str(cfg.get("kb_bearer_token") or "").strip()
    cfg["kb_knowledge_base_id"] = str(cfg.get("kb_knowledge_base_id") or "").strip()
    cfg["kb_recall_num"] = _clamp_int(cfg.get("kb_recall_num"), 1, 50, 10)
    cfg["kb_rerank_score"] = _clamp_float(cfg.get("kb_rerank_score"), 0.0, 1.0, 0.35)
    cfg["kb_timeout_sec"] = _clamp_float(cfg.get("kb_timeout_sec"), 3.0, 120.0, 15.0)
    cfg["kb_public_spaces"] = normalize_public_spaces(cfg.get("kb_public_spaces"))
    cfg["index_night_enabled"] = bool(cfg.get("index_night_enabled", True))
    win = str(cfg.get("index_night_window") or "01:00-06:00").strip()
    cfg["index_night_window"] = win if _WINDOW_RE.match(win) else "01:00-06:00"
    cfg["index_llm_tier"] = str(cfg.get("index_llm_tier") or "dsh-fast").strip() or "dsh-fast"
    cfg["index_max_concurrency"] = _clamp_int(cfg.get("index_max_concurrency"), 1, 8, 2)
    cfg["univer_collab_url"] = str(
        cfg.get("univer_collab_url")
        or os.environ.get("DSH_UNIVER_COLLAB_URL")
        or "http://univer-collab:8095"
    ).strip().rstrip("/")

    if mask_secret:
        has_tok = bool(cfg["kb_bearer_token"])
        out = dict(cfg)
        out["kb_bearer_token"] = TOKEN_MASK if has_tok else ""
        out["kb_has_token"] = has_tok
        return out
    return cfg


def save_collab_kb_settings(engine, updates: dict[str, Any], *, actor: str = "") -> dict[str, Any]:
    if not isinstance(updates, dict):
        raise ValueError("配置项必须是 JSON 对象")
    cur = load_collab_kb_settings(engine, mask_secret=False)
    merged = dict(cur)

    for key in (
        "kb_enabled",
        "kb_base_url",
        "kb_knowledge_base_id",
        "kb_recall_num",
        "kb_rerank_score",
        "kb_timeout_sec",
        "kb_public_spaces",
        "index_night_enabled",
        "index_night_window",
        "index_llm_tier",
        "index_max_concurrency",
        "univer_collab_url",
    ):
        if key in updates:
            merged[key] = updates[key]

    if "kb_bearer_token" in updates:
        raw_tok = str(updates.get("kb_bearer_token") or "").strip()
        if raw_tok and raw_tok != TOKEN_MASK:
            merged["kb_bearer_token"] = raw_tok
        elif raw_tok == "" and updates.get("clear_kb_token"):
            merged["kb_bearer_token"] = ""

    win = str(merged.get("index_night_window") or "01:00-06:00").strip()
    if not _WINDOW_RE.match(win):
        raise ValueError("夜间空闲索引时间窗格式必须为 HH:MM-HH:MM（如 01:00-06:00）")

    merged["kb_enabled"] = bool(merged.get("kb_enabled"))
    merged["kb_base_url"] = str(merged.get("kb_base_url") or "").strip().rstrip("/")
    merged["kb_knowledge_base_id"] = str(merged.get("kb_knowledge_base_id") or "").strip()
    merged["kb_recall_num"] = _clamp_int(merged.get("kb_recall_num"), 1, 50, 10)
    merged["kb_rerank_score"] = _clamp_float(merged.get("kb_rerank_score"), 0.0, 1.0, 0.35)
    merged["kb_timeout_sec"] = _clamp_float(merged.get("kb_timeout_sec"), 3.0, 120.0, 15.0)
    merged["kb_public_spaces"] = normalize_public_spaces(merged.get("kb_public_spaces"))
    merged["index_night_enabled"] = bool(merged.get("index_night_enabled", True))
    merged["index_night_window"] = win
    merged["index_llm_tier"] = str(merged.get("index_llm_tier") or "dsh-fast").strip() or "dsh-fast"
    merged["index_max_concurrency"] = _clamp_int(merged.get("index_max_concurrency"), 1, 8, 2)
    merged["univer_collab_url"] = str(merged.get("univer_collab_url") or "").strip().rstrip("/")

    cfg_store = ConfigStore(engine)
    cfg_store.set(actor or "admin", SETTINGS_CONFIG_KEY, json.dumps(merged, ensure_ascii=False))
    cfg_store.set(actor or "admin", "univer_collab_url", merged["univer_collab_url"])
    return load_collab_kb_settings(engine, mask_secret=True)


def get_enabled_public_spaces_for_user(engine, username: str) -> list[dict[str, Any]]:
    """返回当前登录用户可见的已开放公司公共知识空间（实时按 access_mode/allowed_users 过滤）。"""
    cfg = load_collab_kb_settings(engine, mask_secret=False)
    if not cfg["kb_enabled"] or not cfg["kb_base_url"]:
        return []
    u = str(username or "").strip()
    visible: list[dict[str, Any]] = []
    for sp in cfg["kb_public_spaces"]:
        if sp.get("access_mode") == "all" or (u and u in (sp.get("allowed_users") or [])):
            visible.append(
                {
                    "space_id": sp["space_id"],
                    "name": sp["name"],
                    "rag_id": sp.get("rag_id", ""),
                    "synopsis": sp.get("synopsis", ""),
                    "doc_num": sp.get("doc_num", ""),
                }
            )
    return visible


def is_within_night_window(window_str: str, *, now_hhmm: str | None = None) -> bool:
    """判断东八区当前时间是否处于配置的夜间空闲时间窗（支持跨午夜如 23:00-06:00）。"""
    m = _WINDOW_RE.match(str(window_str or "").strip())
    if not m:
        return False
    sh, sm, eh, em = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    if now_hhmm:
        parts = now_hhmm.split(":")
        cur_m = int(parts[0]) * 60 + int(parts[1])
    else:
        import datetime

        dt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
        cur_m = dt.hour * 60 + dt.minute
    if start_m == end_m:
        return True
    if start_m < end_m:
        return start_m <= cur_m < end_m
    return cur_m >= start_m or cur_m < end_m


def _parse_json_or_ndjson(raw_text: str) -> dict[str, Any]:
    s = (raw_text or "").strip()
    if not s:
        return {}
    try:
        parsed = json.loads(s)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"code": 200, "data": parsed}
    except json.JSONDecodeError:
        pass
    # 兼容手册 2.3.1 标注的 NDJSON 响应行
    items: list[Any] = []
    for line in s.splitlines():
        ln = line.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("data"), list):
            items.extend(obj["data"])
        else:
            items.append(obj)
    if not items:
        raise RuntimeError(f"知识服务底座返回非 JSON 响应: {s[:200]}")
    return {"code": 200, "data": items}


class SgccKbClient:
    """公司级知识服务底座（sgcc-bdc v1.7.3）同步/异步 HTTP 适配客户端。"""

    def __init__(
        self,
        base_url: str,
        bearer_token: str,
        *,
        knowledge_base_id: str = "",
        timeout_sec: float = 15.0,
    ) -> None:
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.bearer_token = str(bearer_token or "").strip()
        self.knowledge_base_id = str(knowledge_base_id or "").strip()
        self.timeout_sec = max(2.0, float(timeout_sec or 15.0))

    @classmethod
    def from_engine(cls, engine) -> SgccKbClient | None:
        cfg = load_collab_kb_settings(engine, mask_secret=False)
        if not cfg["kb_enabled"] or not cfg["kb_base_url"]:
            return None
        return cls(
            cfg["kb_base_url"],
            cfg["kb_bearer_token"],
            knowledge_base_id=cfg["kb_knowledge_base_id"],
            timeout_sec=cfg["kb_timeout_sec"],
        )

    def _headers(self) -> dict[str, str]:
        hdrs = {"Content-Type": "application/json"}
        if self.bearer_token:
            hdrs["Authorization"] = f"Bearer {self.bearer_token}"
        return hdrs

    def _post_service(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.base_url:
            raise ValueError("未配置公司知识服务底座 Base URL")
        url = f"{self.base_url}/api/sgcc-bdc/service"
        with httpx.Client(timeout=self.timeout_sec, trust_env=False) as cli:
            resp = cli.post(url, json=payload, headers=self._headers())
            resp.raise_for_status()
            data = _parse_json_or_ndjson(resp.text)
        code = data.get("code")
        if code is not None and int(code) not in (200, 0):
            raise RuntimeError(f"知识底座返回业务异常 code={code}: {data.get('msg') or data.get('message') or ''}")
        return data

    def _get_http_service(self, params: dict[str, Any]) -> dict[str, Any]:
        if not self.base_url:
            raise ValueError("未配置公司知识服务底座 Base URL")
        url = f"{self.base_url}/api/sgcc-bdc/doHttpService"
        with httpx.Client(timeout=self.timeout_sec, trust_env=False) as cli:
            resp = cli.get(url, params=params, headers=self._headers())
            resp.raise_for_status()
            data = _parse_json_or_ndjson(resp.text)
        code = data.get("code")
        if code is not None and int(code) not in (200, 0):
            raise RuntimeError(f"知识底座返回业务异常 code={code}: {data.get('msg') or data.get('message') or ''}")
        return data

    # ---- 2.4.5 批量写入/更新切片 ----
    def batch_update_chunks(
        self,
        chunks: list[dict[str, Any]],
        *,
        knowledge_base_id: str = "",
        skip_judgment: bool = False,
    ) -> bool:
        kb_id = str(knowledge_base_id or self.knowledge_base_id).strip()
        if not kb_id:
            raise ValueError("缺少 DSH 专用知识库 ID（knowledge_base_id）")
        if not chunks:
            return True
        # 分批提交（每批最多 64 条，避免单包过大）
        for i in range(0, len(chunks), 64):
            batch = chunks[i : i + 64]
            self._post_service(
                {
                    "interface_name": "batchUpdateChunks",
                    "knowledge_base_id": kb_id,
                    "skip_judgment": bool(skip_judgment),
                    "chunks": batch,
                }
            )
        return True

    # ---- 2.4.7 批量精准删除切片（安全红线：严禁全空清空整库！） ----
    def delete_chunks(
        self,
        *,
        document_ids: list[str] | None = None,
        ids: list[str] | None = None,
        knowledge_base_id: str = "",
    ) -> dict[str, Any]:
        clean_doc_ids = [str(x).strip() for x in (document_ids or []) if str(x or "").strip()]
        clean_ids = [str(x).strip() for x in (ids or []) if str(x or "").strip()]
        if not clean_doc_ids and not clean_ids:
            raise ValueError(
                "安全硬拦截：chunksBatchDelete 的 document_ids 与 ids 不可同时为空，严防清空整个知识库！"
            )
        kb_id = str(knowledge_base_id or self.knowledge_base_id).strip()
        if not kb_id:
            raise ValueError("缺少 DSH 专用知识库 ID（knowledge_base_id）")
        payload: dict[str, Any] = {
            "interface_name": "chunksBatchDelete",
            "knowledge_base_id": kb_id,
        }
        if clean_doc_ids:
            payload["document_ids"] = clean_doc_ids
        if clean_ids:
            payload["ids"] = clean_ids
        return self._post_service(payload)

    # ---- 2.1.5 切片召回 + ReRank 精排（强制 bool_return_document_info=False） ----
    def chunks_query(
        self,
        query: str,
        *,
        knowledge_base_id: str = "",
        knowledge_space_id: str = "",
        knowledge_base_id_list: list[str] | None = None,
        knowledge_space_id_list: list[str] | None = None,
        document_ids: list[str] | str | None = None,
        args: dict[str, Any] | list[dict[str, Any]] | None = None,
        recall_num: int = 10,
        rerank_flag: bool = True,
        rerank_score: float | None = None,
    ) -> list[dict[str, Any]]:
        q = str(query or "").strip()
        if not q:
            return []
        payload: dict[str, Any] = {
            "interface_name": "chunksQuery",
            "query": q,
            "recall_num": max(1, min(50, int(recall_num or 10))),
            "rerank_flag": bool(rerank_flag),
            "bool_return_document_info": False,  # 手册第 2 页硬性能红线：必须为 False
        }
        if rerank_score is not None:
            payload["rerank_score"] = float(rerank_score)

        kb_id = str(knowledge_base_id or "").strip()
        sp_id = str(knowledge_space_id or "").strip()
        kb_list = [str(x).strip() for x in (knowledge_base_id_list or []) if str(x or "").strip()]
        sp_list = [str(x).strip() for x in (knowledge_space_id_list or []) if str(x or "").strip()]
        if kb_id:
            payload["knowledge_base_id"] = kb_id
        if sp_id:
            payload["knowledge_space_id"] = sp_id
        if kb_list:
            payload["knowledge_base_id_list"] = kb_list
        if sp_list:
            payload["knowledge_space_id_list"] = sp_list
        if not (kb_id or sp_id or kb_list or sp_list):
            if not self.knowledge_base_id:
                raise ValueError("chunksQuery 至少需指定一个知识库或知识空间 ID")
            payload["knowledge_base_id"] = self.knowledge_base_id

        if document_ids:
            if isinstance(document_ids, str):
                joined = ",".join(p.strip() for p in document_ids.split(",") if p.strip())
            else:
                joined = ",".join(str(x).strip() for x in document_ids if str(x or "").strip())
            if joined:
                payload["document_ids"] = joined
        if args:
            payload["args"] = args

        res = self._post_service(payload)
        raw_chunks = []
        if isinstance(res.get("data"), dict) and isinstance(res["data"].get("chunks"), list):
            raw_chunks = res["data"]["chunks"]
        elif isinstance(res.get("chunks"), list):
            raw_chunks = res["chunks"]
        return [self._normalize_hit(c) for c in raw_chunks if isinstance(c, dict)]

    # ---- 2.1.6 RAG 策略召回 ----
    def rag_recall(
        self,
        query: str,
        rag_id: str,
        *,
        business_system_name: str = "yudian-xiaoxin",
        business_system_subpage: str = "library",
    ) -> list[dict[str, Any]]:
        q = str(query or "").strip()
        rid = str(rag_id or "").strip()
        if not q or not rid:
            return []
        res = self._post_service(
            {
                "interface_name": "ragRecall",
                "query": q,
                "rag_id": rid,
                "only_end": 1,
                "business_system_name": business_system_name,
                "business_system_subpage": business_system_subpage,
            }
        )
        raw_chunks = []
        if isinstance(res.get("chunks"), list):
            raw_chunks = res["chunks"]
        elif isinstance(res.get("data"), dict) and isinstance(res["data"].get("chunks"), list):
            raw_chunks = res["data"]["chunks"]
        elif isinstance(res.get("data"), list):
            raw_chunks = res["data"]
        return [self._normalize_hit(c) for c in raw_chunks if isinstance(c, dict)]

    # ---- 2.3.1 公司既有在线知识空间列表 ----
    def list_spaces(self, name: str = "") -> list[dict[str, Any]]:
        params: dict[str, Any] = {"interface_name": "spacePage"}
        if str(name or "").strip():
            params["name"] = str(name).strip()
        res = self._get_http_service(params)
        raw_list = res.get("data") if isinstance(res.get("data"), list) else []
        out: list[dict[str, Any]] = []
        for row in raw_list:
            if not isinstance(row, dict):
                continue
            sid = str(row.get("ID") or row.get("id") or "").strip()
            if not sid:
                continue
            out.append(
                {
                    "space_id": sid,
                    "name": str(row.get("NAME") or row.get("name") or sid).strip(),
                    "doc_num": str(row.get("DOC_NUM") or "0"),
                    "kb_num": str(row.get("KNOWLEDGE_BASE_NUM") or "0"),
                    "synopsis": str(row.get("SPACE_SYNOPSIS") or "").strip(),
                    "online_status": int(row.get("ONLINE_STATUS") if row.get("ONLINE_STATUS") is not None else 1),
                    "update_date": str(row.get("UPDATE_DATE") or ""),
                }
            )
        return out

    # ---- 2.3.8 RAG 策略列表 ----
    def list_rag_strategies(self, page_num: int = 1, page_size: int = 50) -> list[dict[str, Any]]:
        res = self._post_service(
            {
                "interface_name": "getRagList",
                "page_num": max(1, int(page_num or 1)),
                "page_size": max(1, min(100, int(page_size or 50))),
            }
        )
        raw_list = res.get("data") if isinstance(res.get("data"), list) else []
        out: list[dict[str, Any]] = []
        for row in raw_list:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("ID") or row.get("id") or "").strip()
            if not rid:
                continue
            out.append(
                {
                    "rag_id": rid,
                    "name": str(row.get("NAME") or row.get("name") or rid).strip(),
                    "description": str(row.get("DESCRIPTION") or "").strip(),
                    "use_status": row.get("USE_STATUS"),
                    "update_time": str(row.get("UPDATA_TIME") or row.get("UPDATE_TIME") or ""),
                }
            )
        return out

    # ---- 2.2.7 向量对外服务 & 2.2.8 重排序对外服务 ----
    def embedding_chunks(
        self,
        embedding_model_id: str,
        documents: list[str],
        *,
        user: str = "dsh-platform",
    ) -> list[list[float]]:
        res = self._post_service(
            {
                "interface_name": "EmbeddingChunk",
                "embedding_model_id": str(embedding_model_id or "").strip(),
                "documents": [str(d) for d in (documents or [])],
                "user": str(user or "dsh-platform"),
            }
        )
        data = res.get("data")
        return data if isinstance(data, list) else []

    def rerank_chunks(
        self,
        rerank_model_id: str,
        query: str,
        documents: list[str],
        *,
        user: str = "dsh-platform",
    ) -> list[Any]:
        res = self._post_service(
            {
                "interface_name": "RerankChunk",
                "rerank_model_id": str(rerank_model_id or "").strip(),
                "query": str(query or ""),
                "documents": [str(d) for d in (documents or [])],
                "user": str(user or "dsh-platform"),
            }
        )
        data = res.get("data")
        return data if isinstance(data, list) else []

    def test_connection(self) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            spaces = self.list_spaces()
            rags = []
            rag_warning = ""
            try:
                rags = self.list_rag_strategies(page_num=1, page_size=20)
            except Exception as rag_exc:
                rag_warning = str(rag_exc)
                logger.warning("sgcc-bdc getRagList 探测失败（不阻断主连通性）: %s", rag_exc)
            return {
                "ok": True,
                "latency_ms": round((time.monotonic() - t0) * 1000, 1),
                "space_count": len(spaces),
                "rag_count": len(rags),
                "spaces": spaces[:20],
                "rags": rags[:20],
                "rag_warning": rag_warning,
            }
        except Exception as exc:
            return {
                "ok": False,
                "latency_ms": round((time.monotonic() - t0) * 1000, 1),
                "error": str(exc),
                "space_count": 0,
                "rag_count": 0,
            }

    @staticmethod
    def _normalize_hit(c: dict[str, Any]) -> dict[str, Any]:
        raw_pages = c.get("page_num")
        page_label = ""
        if isinstance(raw_pages, list) and raw_pages:
            uniq_p = sorted({int(p) for p in raw_pages if str(p).isdigit()})
            if uniq_p:
                page_label = f"第 {uniq_p[0]} 页" if len(uniq_p) == 1 else f"第 {uniq_p[0]}-{uniq_p[-1]} 页"
        elif isinstance(raw_pages, (int, str)) and str(raw_pages).strip():
            page_label = f"第 {raw_pages} 页"

        score = c.get("score")
        if score is None:
            score = c.get("_score", 0.0)
        try:
            score_f = float(score)
        except (TypeError, ValueError):
            score_f = 0.0

        doc_name = str(c.get("title") or c.get("document_name") or c.get("NAME") or "").strip()
        return {
            "chunk_id": str(c.get("ID") or ""),
            "knowledge_base_id": str(c.get("knowledge_base_id") or ""),
            "doc_id": str(c.get("document_id") or ""),
            "chunk_index": int(c.get("chunk_index") or 0),
            "text": str(c.get("text") or ""),
            "title": doc_name,
            "rel_path": str(c.get("rel_path") or doc_name),
            "section_id": str(c.get("ARG3") or c.get("section_id") or ""),
            "section_path": str(c.get("section_path") or ""),
            "space_id": str(c.get("ARG1") or ""),
            "page_num": raw_pages if isinstance(raw_pages, list) else [],
            "page_label": page_label,
            "score": score_f,
        }


def rrf_fuse_hits(
    lex_hits: list[dict[str, Any]],
    vec_hits: list[dict[str, Any]],
    *,
    k: int = 60,
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion：合并词法召回与向量/ReRank 精排结果，去重并保留最高信息密度字段。"""
    scores: dict[tuple[str, str, int], float] = {}
    items: dict[tuple[str, str, int], dict[str, Any]] = {}

    def _key_of(h: dict[str, Any]) -> tuple[str, str, int]:
        return (
            str(h.get("doc_id") or h.get("rel_path") or ""),
            str(h.get("section_id") or h.get("heading") or ""),
            int(h.get("chunk_index") or 0),
        )

    for rank, h in enumerate(lex_hits or [], start=1):
        key = _key_of(h)
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
        items.setdefault(key, dict(h))

    for rank, h in enumerate(vec_hits or [], start=1):
        key = _key_of(h)
        scores[key] = scores.get(key, 0.0) + 1.15 / (k + rank)
        if key in items:
            merged = dict(items[key])
            if h.get("score") is not None:
                merged["rerank_score"] = h.get("score")
            if h.get("page_label") and not merged.get("page_label"):
                merged["page_label"] = h["page_label"]
            merged["retrieval_channel"] = "hybrid"
            items[key] = merged
        else:
            copy_h = dict(h)
            copy_h.setdefault("retrieval_channel", "semantic")
            items[key] = copy_h

    ranked = sorted(items.items(), key=lambda kv: scores.get(kv[0], 0.0), reverse=True)
    out: list[dict[str, Any]] = []
    for key, val in ranked[: max(1, int(top_k or 10))]:
        val["rrf_score"] = round(scores.get(key, 0.0), 6)
        out.append(val)
    return out
