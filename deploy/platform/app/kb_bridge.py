"""公司级知识服务底座（sgcc-bdc v1.7.3）双层多令牌协议适配层与双模 RRF 融合器（ADR 0010）。

严格遵循《公司级知识服务底座接口服务说明（v1.7.3.20261112）》与职责解耦边界：
- 个人与共享草稿切片 100% 留存小信本地，不再向外部知识底座推送个人文件草稿；
- 双层多令牌只读消费机制：
  1) 平台公共多 Token 池（`/ops` 配置 1..N 个公共 Bearer Token 及可选内置演示制度库 `kb_mock_enabled`）；
  2) 员工个人多 Token 池（`user_kb_tokens` 表，基于 `DSH_PLATFORM_SECRET` 认证加密落库、按 `username` 严格隔离）；
- 自动按令牌探测在线知识空间（`2.3.1 spacePage` / `2.3.8 getRagList`，60s 内存 TTL 缓存），
  检索时按归属 Token 自动分组并发执行 `2.1.5 chunksQuery`（强制 `bool_return_document_info=False`、
  `rerank_flag=True`）与 `2.1.6 ragRecall`；
- 保留 `2.4.7 chunksBatchDelete` 发包前非空硬断言（严防「全空清空整库」）及 `2.2.7/2.2.8` 向量/重排槽位转发；
- 未启用或未配置知识底座时，所有检索平滑降级到本地 PostgreSQL FTS + RRF 融合。
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from typing import Any

import httpx
from sqlalchemy import text

from app.foundation import ConfigStore, now_iso

logger = logging.getLogger("dsh.platform.kb_bridge")

SETTINGS_CONFIG_KEY = "collab_kb_settings"
TOKEN_MASK = "******"
_WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")

_SPACE_CACHE_TTL_SEC = 60.0
_SPACE_CACHE_LOCK = threading.Lock()
_SPACE_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def invalidate_kb_space_cache() -> None:
    with _SPACE_CACHE_LOCK:
        _SPACE_CACHE.clear()


# ---- 基于 DSH_PLATFORM_SECRET 的标准库认证加密（Encrypt-then-MAC，零外部密码库依赖） ----


def _derive_token_keys() -> tuple[bytes, bytes]:
    master = (
        os.environ.get("DSH_PLATFORM_SECRET")
        or os.environ.get("DSH_PLATFORM_API_TOKEN")
        or "dsh-platform-kb-token-fallback-key"
    ).encode("utf-8")
    enc_key = hmac.digest(master, b"dsh-kb-token-enc-v1", "sha256")
    mac_key = hmac.digest(master, b"dsh-kb-token-mac-v1", "sha256")
    return enc_key, mac_key


def _xor_keystream(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hmac.digest(enc_key, nonce + counter.to_bytes(4, "big"), "sha256")
        chunk = data[pos : pos + 32]
        for i, b_val in enumerate(chunk):
            out[pos + i] = b_val ^ block[i]
        pos += len(chunk)
        counter += 1
    return bytes(out)


def encrypt_kb_token(raw_token: str) -> str:
    tok = str(raw_token or "").strip()
    if not tok:
        raise ValueError("Bearer Token 不能为空")
    enc_key, mac_key = _derive_token_keys()
    nonce = secrets.token_bytes(16)
    pt = tok.encode("utf-8")
    ct = _xor_keystream(enc_key, nonce, pt)
    tag = hmac.digest(mac_key, b"v1" + nonce + ct, "sha256")
    blob = base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")
    return f"v1${blob}"


def decrypt_kb_token(cipher_text: str) -> str:
    s = str(cipher_text or "").strip()
    if not s.startswith("v1$"):
        raise ValueError("知识令牌密文格式非法")
    raw = base64.urlsafe_b64decode(s[3:].encode("ascii"))
    if len(raw) < 49:
        raise ValueError("知识令牌密文长度损坏")
    nonce = raw[:16]
    ct = raw[16:-32]
    tag = raw[-32:]
    enc_key, mac_key = _derive_token_keys()
    expected_tag = hmac.digest(mac_key, b"v1" + nonce + ct, "sha256")
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("知识令牌签名校验失败（请检查 DSH_PLATFORM_SECRET 是否一致）")
    pt = _xor_keystream(enc_key, nonce, ct)
    return pt.decode("utf-8")


def mask_kb_token_preview(raw_token: str) -> str:
    s = str(raw_token or "").strip()
    if not s:
        return ""
    if len(s) <= 10:
        return TOKEN_MASK
    return f"{s[:3]}…{s[-4:]}"


# ---- 内置可选演示制度库（纯通用电力与企业办公规程，供云测试/演示环境开箱体验） ----

DEMO_KB_SPACES: tuple[dict[str, Any], ...] = (
    {
        "space_id": "demo_sp_safety_comm",
        "name": "电力安全与通信运维规程库",
        "doc_num": "128",
        "kb_num": "2",
        "synopsis": "涵盖迎峰度夏/度冬电力通信保障、光缆双路由倒换、变电站蓄电池核容与调度数据网运维规程。",
    },
    {
        "space_id": "demo_sp_eng_procure",
        "name": "工程建设与物资招投标制度库",
        "doc_num": "86",
        "kb_num": "1",
        "synopsis": "涵盖电网基建工程变更签证审批、退库物资技术鉴定再利用及供应商履约合规管理规定。",
    },
    {
        "space_id": "demo_sp_admin_gongwen",
        "name": "公司综合行政与公文规范制度库",
        "doc_num": "64",
        "kb_num": "1",
        "synopsis": "涵盖单位公文标准版式规范、专题会议纪要签发规范、涉密载体水印及内网终端信息安全制度。",
    },
)

DEMO_KB_ARTICLES: tuple[dict[str, Any], ...] = (
    {
        "space_id": "demo_sp_safety_comm",
        "doc_id": "demo_doc_comm_01",
        "title": "电力通信网迎峰度夏（冬）运行保障工作规程.pdf",
        "page_num": [12],
        "text": "第十二条 迎峰度夏与迎峰度冬保供期间，220kV 及以上变电站主干 OPGW 光缆必须保持物理双路由独立运行，保护倒换时延严格控制在 4ms 以内；每周开展一次光功率衰减比对，发现劣化超过 3dB 须在 15 分钟内上报通信调度值班台。",
    },
    {
        "space_id": "demo_sp_safety_comm",
        "doc_id": "demo_doc_comm_02",
        "title": "变电站通信电源与蓄电池组运维细则.pdf",
        "page_num": [27],
        "text": "第二十七条 通信高频开关电源须采用双路交流输入自动切换，蓄电池组每年开展一次全容量核对性放电试验，实测放电容量不得低于额定容量的 85%；投运满 6 年的阀控式密封铅酸蓄电池缩短至每半年核容一次。",
    },
    {
        "space_id": "demo_sp_safety_comm",
        "doc_id": "demo_doc_comm_03",
        "title": "电力调度数据网安全防护管理规定.pdf",
        "page_num": [8],
        "text": "第八条 电力调度数据网严格执行安全分区、网络专用、横向隔离、纵向认证原则，生产控制大区与管理信息大区之间必须部署经国家指定部门检测认证的电力专用横向单向安全隔离装置，严禁跨区直连。",
    },
    {
        "space_id": "demo_sp_eng_procure",
        "doc_id": "demo_doc_eng_01",
        "title": "电网工程设计变更与现场签证管理办法.pdf",
        "page_num": [15],
        "text": "第十五条 工程设计变更实行分级先批后建制度：单项变更估算金额在 10 万元以下的由建设管理单位审批；10 万元及以上至 50 万元的报省公司主管部门备案审批；严禁将重大变更拆分为多项一般签证规避审批。",
    },
    {
        "space_id": "demo_sp_eng_procure",
        "doc_id": "demo_doc_eng_02",
        "title": "逆向物资与退库设备再利用管理细则.pdf",
        "page_num": [19],
        "text": "第十九条 工程结余与退役拆旧物资退库前须由运检与物资部门联合出具《退库物资技术鉴定表》，明确可用、待修或报废等级；鉴定为可用的主设备应在 ERP 库存中优先平衡利库，退库审批需在拆旧后 15 个工作日内闭环。",
    },
    {
        "space_id": "demo_sp_admin_gongwen",
        "doc_id": "demo_doc_adm_01",
        "title": "公司机关公文处理与版式标准实施细则.pdf",
        "page_num": [6, 7],
        "text": "第六条 正式公文版式标准：纸张 A4，上边距 3.7 cm、下边距 3.5 cm、左边距 2.8 cm、右边距 2.6 cm，页眉 1.5 cm、页脚 2.5 cm；公文标题采用二号方正小标宋_GBK（居中不加粗、28 磅行距、后空 1 行）；正文与三/四级标题采用三号方正仿宋_GBK（不加粗、固定行距 29 磅、首行缩进 2 字符），一级标题三号方正黑体_GBK、二级标题三号方正楷体_GBK；表内四号方正仿宋_GBK 单倍行距、表头灰底加粗跨页重复；页码四号宋体一字线奇右偶左。",
    },
    {
        "space_id": "demo_sp_admin_gongwen",
        "doc_id": "demo_doc_adm_02",
        "title": "专题会议纪要编发与督办事项跟踪规范.pdf",
        "page_num": [11],
        "text": "第十一条 综合办公会议与专题协调会须在会后 2 个工作日内成稿签发会议纪要。纪要正文应列明会议议定事项、明确牵头部门、配合单位与完成时限，并同步提取结构化行动待办清单归档备查。",
    },
    {
        "space_id": "demo_sp_admin_gongwen",
        "doc_id": "demo_doc_adm_03",
        "title": "内部商密及工作秘密电子文档防泄密管理办法.pdf",
        "page_num": [14],
        "text": "第十四条 对外分发或跨部门流转的内部工作方案、评审材料 PDF 及 OFD 版式文件，须统一加盖包含经办单位或工号日期的斜向半透明防泄密文字水印，严禁通过公网即时通讯工具传输内部规章原件。",
    },
)


def _search_demo_kb(query: str, allowed_space_ids: set[str], top_k: int = 10) -> list[dict[str, Any]]:
    q = str(query or "").strip()
    if not q or not allowed_space_ids:
        return []
    raw_terms = [t for t in re.split(r"[\s,，。；;、/]+", q.lower()) if t]
    # 同时按 2-gram 滑窗提取中文双字特征，确保自然问句（如“迎峰度夏光缆要求”）高召回命中
    cjk_bigrams: list[str] = []
    compact = re.sub(r"\s+", "", q.lower())
    for i in range(len(compact) - 1):
        bg = compact[i : i + 2]
        if re.match(r"^[\u4e00-\u9fff0-9a-z]{2}$", bg):
            cjk_bigrams.append(bg)

    space_name_map = {s["space_id"]: s["name"] for s in DEMO_KB_SPACES}
    scored: list[tuple[float, dict[str, Any]]] = []
    for art in DEMO_KB_ARTICLES:
        sid = art["space_id"]
        if sid not in allowed_space_ids:
            continue
        hay = f"{art['title']} {art['text']}".lower()
        score = 0.0
        for t in raw_terms:
            if t in hay:
                score += 0.35
        matched_bg = sum(1 for bg in set(cjk_bigrams) if bg in hay)
        if cjk_bigrams:
            score += min(0.65, matched_bg / max(3, len(set(cjk_bigrams))) * 0.75)
        if score <= 0.08:
            continue
        norm_score = round(min(0.99, score), 4)
        pages = art.get("page_num") or []
        pg_lbl = ""
        if pages:
            pg_lbl = f"第 {pages[0]} 页" if len(pages) == 1 else f"第 {pages[0]}-{pages[-1]} 页"
        sp_name = space_name_map.get(sid, sid)
        scored.append(
            (
                norm_score,
                {
                    "source_type": "public_kb",
                    "scope": "public",
                    "token_label": "内置演示制度库",
                    "public_space_id": sid,
                    "public_space_name": sp_name,
                    "doc_id": art["doc_id"],
                    "title": art["title"],
                    "page_label": pg_lbl,
                    "snippet": art["text"],
                    "score": norm_score,
                    "citation": f"[公司公共知识库：{sp_name} · 《{art['title']}》{(' ' + pg_lbl) if pg_lbl else ''}]",
                },
            )
        )
    scored.sort(key=lambda kv: kv[0], reverse=True)
    return [item for _, item in scored[: max(1, top_k)]]


# ---- 员工个人多 Token 存储层（user_kb_tokens） ----


class UserKbTokenStore:
    """管理每名员工自助绑定的 1..N 个部门/项目专属知识服务底座 Token。"""

    def __init__(self, engine) -> None:
        self.engine = engine
        self._ensured = False
        self._lock = threading.Lock()

    def ensure(self) -> None:
        if self._ensured:
            return
        with self._lock:
            if self._ensured:
                return
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE TABLE IF NOT EXISTS user_kb_tokens ("
                        " id VARCHAR(64) PRIMARY KEY,"
                        " username VARCHAR(128) NOT NULL,"
                        " name VARCHAR(128) NOT NULL,"
                        " token_cipher TEXT NOT NULL,"
                        " enabled INTEGER NOT NULL DEFAULT 1,"
                        " created_at VARCHAR(64) NOT NULL DEFAULT '',"
                        " updated_at VARCHAR(64) NOT NULL DEFAULT ''"
                        ")"
                    )
                )
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_user_kb_tokens_username ON user_kb_tokens (username)")
                )
            self._ensured = True

    def list_tokens(self, username: str, *, include_secret: bool = False) -> list[dict[str, Any]]:
        self.ensure()
        u = str(username or "").strip()
        if not u:
            return []
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, username, name, token_cipher, enabled, created_at, updated_at"
                    " FROM user_kb_tokens WHERE username = :u ORDER BY created_at ASC, id ASC"
                ),
                {"u": u},
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            raw_tok = ""
            decrypt_ok = True
            try:
                raw_tok = decrypt_kb_token(r.token_cipher)
            except Exception as exc:
                decrypt_ok = False
                logger.warning("解密用户 %s 个人知识令牌 %s 失败: %s", u, r.id, exc)
            item: dict[str, Any] = {
                "id": str(r.id),
                "username": str(r.username),
                "name": str(r.name),
                "enabled": bool(int(r.enabled or 0)),
                "has_token": bool(raw_tok),
                "decrypt_ok": decrypt_ok,
                "token_preview": mask_kb_token_preview(raw_tok) if raw_tok else TOKEN_MASK,
                "created_at": str(r.created_at or ""),
                "updated_at": str(r.updated_at or ""),
            }
            if include_secret:
                item["token"] = raw_tok
            out.append(item)
        return out

    def create_token(
        self,
        username: str,
        *,
        name: str,
        raw_token: str,
        enabled: bool = True,
    ) -> dict[str, Any]:
        self.ensure()
        u = str(username or "").strip()
        if not u:
            raise ValueError("缺少有效登录用户")
        clean_name = str(name or "").strip()[:120]
        if not clean_name:
            raise ValueError("请填写令牌备注名称（如：运检部专库）")
        clean_tok = str(raw_token or "").strip()
        if not clean_tok or clean_tok == TOKEN_MASK:
            raise ValueError("请填写有效的知识底座 Bearer Token")
        existing = self.list_tokens(u, include_secret=False)
        if len(existing) >= 20:
            raise ValueError("单个账号最多绑定 20 个专属知识令牌")
        tid = f"ukbt_{secrets.token_hex(8)}"
        cipher = encrypt_kb_token(clean_tok)
        ts = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO user_kb_tokens (id, username, name, token_cipher, enabled, created_at, updated_at)"
                    " VALUES (:id, :u, :nm, :cp, :en, :ts, :ts)"
                ),
                {"id": tid, "u": u, "nm": clean_name, "cp": cipher, "en": 1 if enabled else 0, "ts": ts},
            )
        invalidate_kb_space_cache()
        return {
            "id": tid,
            "username": u,
            "name": clean_name,
            "enabled": bool(enabled),
            "has_token": True,
            "decrypt_ok": True,
            "token_preview": mask_kb_token_preview(clean_tok),
            "created_at": ts,
            "updated_at": ts,
        }

    def update_token(
        self,
        username: str,
        token_id: str,
        *,
        name: str | None = None,
        raw_token: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        self.ensure()
        u = str(username or "").strip()
        tid = str(token_id or "").strip()
        if not u or not tid:
            raise LookupError("专属 Token 不存在")
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, username, name, token_cipher, enabled, created_at"
                    " FROM user_kb_tokens WHERE id = :id AND username = :u"
                ),
                {"id": tid, "u": u},
            ).first()
        if row is None:
            raise LookupError("专属 Token 不存在或无权操作")
        next_name = str(name).strip()[:120] if name is not None else str(row.name)
        if not next_name:
            raise ValueError("令牌备注名称不能为空")
        next_cipher = str(row.token_cipher)
        if raw_token is not None:
            cand = str(raw_token).strip()
            if cand and cand != TOKEN_MASK:
                next_cipher = encrypt_kb_token(cand)
        next_enabled = (1 if enabled else 0) if enabled is not None else int(row.enabled or 0)
        ts = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE user_kb_tokens"
                    " SET name = :nm, token_cipher = :cp, enabled = :en, updated_at = :ts"
                    " WHERE id = :id AND username = :u"
                ),
                {"nm": next_name, "cp": next_cipher, "en": next_enabled, "ts": ts, "id": tid, "u": u},
            )
        invalidate_kb_space_cache()
        for item in self.list_tokens(u, include_secret=False):
            if item["id"] == tid:
                return item
        raise LookupError("专属 Token 不存在")

    def delete_token(self, username: str, token_id: str) -> bool:
        self.ensure()
        u = str(username or "").strip()
        tid = str(token_id or "").strip()
        if not u or not tid:
            return False
        with self.engine.begin() as conn:
            res = conn.execute(
                text("DELETE FROM user_kb_tokens WHERE id = :id AND username = :u"),
                {"id": tid, "u": u},
            )
            deleted = int(res.rowcount or 0) > 0
        if deleted:
            invalidate_kb_space_cache()
        return deleted


# ---- 平台配置归一化（支持 1..N 个公共 Token 池 + 兼容单字段读写） ----


def default_collab_kb_settings() -> dict[str, Any]:
    env_tok = (os.environ.get("DSH_SGCC_KB_TOKEN") or "").strip()
    pub_tokens = (
        [{"id": "pub-default", "name": "默认公共令牌", "token": env_tok, "enabled": True}]
        if env_tok
        else []
    )
    return {
        "kb_enabled": False,
        "kb_mock_enabled": False,
        "kb_base_url": (os.environ.get("DSH_SGCC_KB_BASE_URL") or "").strip().rstrip("/"),
        "kb_bearer_token": env_tok,
        "kb_public_tokens": pub_tokens,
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


def _decode_hosted_token_info(item: dict[str, Any]) -> tuple[str, str, bool]:
    """返回 (plain_token, preserved_cipher, decrypt_ok)。若密文无法解密则保留原密文并标 decrypt_ok=False，防保存时静默丢失。"""
    raw_plain = str(item.get("token") or "").strip()
    if raw_plain and raw_plain != TOKEN_MASK:
        return raw_plain, "", True
    cipher = str(item.get("token_cipher") or "").strip()
    if cipher:
        try:
            return decrypt_kb_token(cipher), cipher, True
        except Exception as exc:
            logger.warning("解密平台托管知识令牌 %s 失败: %s", item.get("id") or "", exc)
            return "", cipher, False
    return "", "", True


def normalize_public_tokens(
    raw_list: Any,
    *,
    prev_tokens: list[dict[str, Any]] | None = None,
    fallback_single_token: str = "",
) -> list[dict[str, Any]]:
    prev_by_id: dict[str, dict[str, Any]] = {}
    for x in prev_tokens or []:
        if isinstance(x, dict):
            pid = str(x.get("id") or "").strip()
            if pid:
                prev_by_id[pid] = x
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    if isinstance(raw_list, list):
        for idx, item in enumerate(raw_list, start=1):
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or f"pub-{idx}").strip()[:64] or f"pub-{idx}"
            if tid in seen_ids:
                tid = f"{tid}-{idx}"
            seen_ids.add(tid)
            prev = prev_by_id.get(tid) or {}
            name = str(item.get("name") or prev.get("name") or f"托管令牌 {idx}").strip()[:120] or f"托管令牌 {idx}"
            raw_tok, preserved_cipher, decrypt_ok = _decode_hosted_token_info(item)
            if not raw_tok and not preserved_cipher and not item.get("clear_token"):
                raw_tok, preserved_cipher, decrypt_ok = _decode_hosted_token_info(prev)
            if not raw_tok and not preserved_cipher:
                continue
            access_mode = str(item.get("access_mode") or prev.get("access_mode") or "all").strip().lower()
            if access_mode not in ("all", "assigned"):
                access_mode = "all"
            raw_allowed = item["allowed_users"] if "allowed_users" in item else prev.get("allowed_users")
            allowed_users = (
                sorted({str(u).strip() for u in (raw_allowed or []) if str(u or "").strip()})
                if access_mode == "assigned"
                else []
            )
            raw_depts = item["dept_labels"] if "dept_labels" in item else prev.get("dept_labels")
            dept_labels = (
                [str(d).strip()[:80] for d in (raw_depts or []) if str(d or "").strip()]
                if access_mode == "assigned"
                else []
            )
            raw_bound = item["bound_space_ids"] if "bound_space_ids" in item else prev.get("bound_space_ids")
            bound_space_ids = sorted({str(s).strip() for s in (raw_bound or []) if str(s or "").strip()})
            source_owner = str(
                item["source_owner"] if "source_owner" in item else (prev.get("source_owner") or "")
            ).strip()[:128]
            source_preset_id = str(
                item["source_preset_id"] if "source_preset_id" in item else (prev.get("source_preset_id") or "")
            ).strip()[:160]
            out.append(
                {
                    "id": tid,
                    "name": name,
                    "token": raw_tok,
                    "token_cipher": preserved_cipher if not raw_tok else "",
                    "decrypt_ok": decrypt_ok,
                    "enabled": bool(item.get("enabled", True)),
                    "access_mode": access_mode,
                    "allowed_users": allowed_users,
                    "dept_labels": dept_labels,
                    "bound_space_ids": bound_space_ids,
                    "source_owner": source_owner,
                    "source_preset_id": source_preset_id,
                }
            )
    if not out and fallback_single_token and fallback_single_token != TOKEN_MASK:
        out.append(
            {
                "id": "pub-default",
                "name": "默认公共令牌",
                "token": fallback_single_token,
                "token_cipher": "",
                "decrypt_ok": True,
                "enabled": True,
                "access_mode": "all",
                "allowed_users": [],
                "dept_labels": [],
                "bound_space_ids": [],
                "source_owner": "",
                "source_preset_id": "",
            }
        )
    return out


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
    cfg["kb_mock_enabled"] = bool(cfg.get("kb_mock_enabled"))
    cfg["kb_base_url"] = str(cfg.get("kb_base_url") or "").strip().rstrip("/")
    single_tok = ""
    if cfg.get("kb_bearer_token_cipher"):
        try:
            single_tok = decrypt_kb_token(str(cfg.get("kb_bearer_token_cipher")))
        except Exception as exc:
            logger.warning("解密平台主知识令牌失败: %s", exc)
    if not single_tok:
        raw_single = str(cfg.get("kb_bearer_token") or "").strip()
        single_tok = "" if raw_single == TOKEN_MASK else raw_single
    pub_tokens = normalize_public_tokens(
        cfg.get("kb_public_tokens"),
        fallback_single_token=single_tok,
    )
    cfg["kb_public_tokens"] = pub_tokens
    # 仅从全员公共（access_mode == "all"）令牌中选取平台默认令牌，严禁将定向授权令牌兜底暴露为公共令牌
    all_scope_tokens = [t for t in pub_tokens if (t.get("access_mode") or "all") == "all" and t.get("token")]
    active_first_tok = next((t["token"] for t in all_scope_tokens if t.get("enabled")), "")
    cfg["kb_bearer_token"] = active_first_tok or (all_scope_tokens[0]["token"] if all_scope_tokens else "")
    cfg.pop("kb_bearer_token_cipher", None)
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
        out["kb_public_tokens"] = [
            {
                "id": t["id"],
                "name": t["name"],
                "token": TOKEN_MASK if (t.get("token") or t.get("token_cipher")) else "",
                "has_token": bool(t.get("token") or t.get("token_cipher")),
                "decrypt_ok": bool(t.get("decrypt_ok", True)),
                "token_preview": mask_kb_token_preview(t.get("token") or ""),
                "enabled": bool(t.get("enabled", True)),
                "access_mode": t.get("access_mode") or "all",
                "allowed_users": list(t.get("allowed_users") or []),
                "dept_labels": list(t.get("dept_labels") or []),
                "bound_space_ids": list(t.get("bound_space_ids") or []),
                "source_owner": t.get("source_owner") or "",
                "source_preset_id": t.get("source_preset_id") or "",
            }
            for t in pub_tokens
        ]
        return out
    return cfg


def save_collab_kb_settings(engine, updates: dict[str, Any], *, actor: str = "") -> dict[str, Any]:
    if not isinstance(updates, dict):
        raise ValueError("配置项必须是 JSON 对象")
    cur = load_collab_kb_settings(engine, mask_secret=False)
    prev_pub_tokens = list(cur.get("kb_public_tokens") or [])
    merged = dict(cur)

    for key in (
        "kb_enabled",
        "kb_mock_enabled",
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

    if "kb_public_tokens" in updates:
        merged["kb_public_tokens"] = normalize_public_tokens(
            updates.get("kb_public_tokens"),
            prev_tokens=prev_pub_tokens,
        )
        all_scope = [
            t for t in merged["kb_public_tokens"] if (t.get("access_mode") or "all") == "all" and t.get("token")
        ]
        first_tok = next((t["token"] for t in all_scope if t.get("enabled")), all_scope[0]["token"] if all_scope else "")
        merged["kb_bearer_token"] = first_tok
    elif "kb_bearer_token" in updates:
        raw_tok = str(updates.get("kb_bearer_token") or "").strip()
        if raw_tok and raw_tok != TOKEN_MASK:
            merged["kb_bearer_token"] = raw_tok
            if not prev_pub_tokens:
                merged["kb_public_tokens"] = [
                    {"id": "pub-default", "name": "默认公共令牌", "token": raw_tok, "enabled": True}
                ]
            else:
                updated_list = [dict(t) for t in prev_pub_tokens]
                updated_list[0]["token"] = raw_tok
                merged["kb_public_tokens"] = updated_list
        elif raw_tok == "" and updates.get("clear_kb_token"):
            merged["kb_bearer_token"] = ""
            merged["kb_public_tokens"] = []

    win = str(merged.get("index_night_window") or "01:00-06:00").strip()
    if not _WINDOW_RE.match(win):
        raise ValueError("夜间空闲索引时间窗格式必须为 HH:MM-HH:MM（如 01:00-06:00）")

    merged["kb_enabled"] = bool(merged.get("kb_enabled"))
    merged["kb_mock_enabled"] = bool(merged.get("kb_mock_enabled"))
    merged["kb_base_url"] = str(merged.get("kb_base_url") or "").strip().rstrip("/")
    merged["univer_collab_url"] = str(merged.get("univer_collab_url") or "").strip().rstrip("/")
    env_collab_url = (os.environ.get("DSH_UNIVER_COLLAB_URL") or "").strip().rstrip("/")
    validate_collab = (
        "univer_collab_url" in updates
        and bool(merged["univer_collab_url"])
        and merged["univer_collab_url"] != env_collab_url
    )
    if merged["kb_base_url"] or validate_collab:
        from app.open_gateway import validate_upstream_service_url

        if merged["kb_base_url"]:
            merged["kb_base_url"] = validate_upstream_service_url(merged["kb_base_url"]).rstrip("/")
        if validate_collab:
            merged["univer_collab_url"] = validate_upstream_service_url(merged["univer_collab_url"]).rstrip("/")
    merged["kb_knowledge_base_id"] = str(merged.get("kb_knowledge_base_id") or "").strip()
    merged["kb_recall_num"] = _clamp_int(merged.get("kb_recall_num"), 1, 50, 10)
    merged["kb_rerank_score"] = _clamp_float(merged.get("kb_rerank_score"), 0.0, 1.0, 0.35)
    merged["kb_timeout_sec"] = _clamp_float(merged.get("kb_timeout_sec"), 3.0, 120.0, 15.0)
    merged["kb_public_spaces"] = normalize_public_spaces(merged.get("kb_public_spaces"))
    merged["index_night_enabled"] = bool(merged.get("index_night_enabled", True))
    merged["index_night_window"] = win
    merged["index_llm_tier"] = str(merged.get("index_llm_tier") or "dsh-fast").strip() or "dsh-fast"
    merged["index_max_concurrency"] = _clamp_int(merged.get("index_max_concurrency"), 1, 8, 2)

    # 平台托管令牌一律经服务端主密钥加密后落库（token_cipher），绝不明文存储 Bearer Token；解密失败的旧密文原样保留防误丢
    persisted_tokens: list[dict[str, Any]] = []
    for t in merged.get("kb_public_tokens") or []:
        raw_t = str(t.get("token") or "").strip()
        preserved_cipher = str(t.get("token_cipher") or "").strip()
        if not raw_t and not preserved_cipher:
            continue
        persisted_tokens.append(
            {
                "id": t["id"],
                "name": t["name"],
                "token_cipher": encrypt_kb_token(raw_t) if raw_t else preserved_cipher,
                "enabled": bool(t.get("enabled", True)),
                "access_mode": t.get("access_mode") or "all",
                "allowed_users": list(t.get("allowed_users") or []),
                "dept_labels": list(t.get("dept_labels") or []),
                "bound_space_ids": list(t.get("bound_space_ids") or []),
                "source_owner": t.get("source_owner") or "",
                "source_preset_id": t.get("source_preset_id") or "",
            }
        )
    persisted = dict(merged)
    persisted["kb_public_tokens"] = persisted_tokens
    first_plain = str(merged.get("kb_bearer_token") or "").strip()
    persisted["kb_bearer_token"] = ""
    persisted["kb_bearer_token_cipher"] = encrypt_kb_token(first_plain) if first_plain else ""

    cfg_store = ConfigStore(engine)
    cfg_store.set(actor or "admin", SETTINGS_CONFIG_KEY, json.dumps(persisted, ensure_ascii=False))
    cfg_store.set(actor or "admin", "univer_collab_url", merged["univer_collab_url"])
    invalidate_kb_space_cache()
    return load_collab_kb_settings(engine, mask_secret=True)


def promote_user_kb_tokens_for_preset(
    engine,
    *,
    owner_username: str,
    kb_space_ids: list[str] | None = None,
    explicit_token_ids: list[str] | None = None,
    preset_item: str,
    preset_title: str,
    visibility_mode: str = "public",
    allowed_users: list[str] | None = None,
    actor: str = "admin",
) -> list[dict[str, Any]]:
    """数字员工上架审批通过时，将发起人绑定的个人专属知识底座令牌自动安全托管进平台令牌池，实现同组获权同事零配置直接使用。"""
    owner = str(owner_username or "").strip()
    p_item = str(preset_item or "").strip()
    p_title = str(preset_title or p_item).strip() or "共享数字员工"
    req_spaces = [str(s).strip() for s in (kb_space_ids or []) if str(s or "").strip()]
    req_tok_ids = {str(t).strip() for t in (explicit_token_ids or []) if str(t or "").strip()}
    if not owner or not p_item or (not req_spaces and not req_tok_ids):
        return []

    personal_tokens = [
        t for t in UserKbTokenStore(engine).list_tokens(owner, include_secret=True) if t.get("enabled") and t.get("token")
    ]
    if not personal_tokens:
        return []

    cfg = load_collab_kb_settings(engine, mask_secret=False)
    base_url = cfg["kb_base_url"]
    timeout_sec = cfg["kb_timeout_sec"]

    # 先识别已被全员公共令牌覆盖的空间，避免对本来全员可见的空间重复托管个人令牌
    public_all_spaces: set[str] = set()
    if base_url:
        for pt in cfg.get("kb_public_tokens") or []:
            if pt.get("enabled") and pt.get("token") and str(pt.get("access_mode") or "all") == "all":
                try:
                    for sp in _fetch_spaces_for_token_cached(base_url, pt["token"], timeout_sec):
                        public_all_spaces.add(sp["space_id"])
                except Exception as exc:
                    logger.warning("上架托管探测全员公共令牌 [%s] 空间失败: %s", pt.get("name") or pt.get("id"), exc)

    req_space_set = set(req_spaces)
    uncovered_spaces = req_space_set - public_all_spaces

    matched: list[tuple[dict[str, Any], list[str]]] = []
    for ut in personal_tokens:
        is_explicit = ut["id"] in req_tok_ids
        owned_sids: list[str] = []
        if base_url and (uncovered_spaces or is_explicit):
            try:
                u_sps = _fetch_spaces_for_token_cached(base_url, ut["token"], timeout_sec)
                if req_space_set:
                    owned_sids = [sp["space_id"] for sp in u_sps if sp["space_id"] in req_space_set]
                else:
                    owned_sids = [sp["space_id"] for sp in u_sps]
            except Exception as exc:
                logger.warning("上架托管探测用户 %s 个人令牌 [%s] 失败: %s", owner, ut.get("name"), exc)
        if is_explicit or any(sid in uncovered_spaces for sid in owned_sids):
            bound = sorted(set(owned_sids)) if owned_sids else sorted(uncovered_spaces or req_space_set)
            if not bound:
                logger.warning(
                    "跳过托管用户 %s 个人知识令牌 [%s]：未绑定任何明确知识空间（最小权限护栏）",
                    owner,
                    ut.get("name"),
                )
                continue
            matched.append((ut, bound))

    if not matched:
        return []

    target_mode = "all" if str(visibility_mode or "public").strip().lower() in ("public", "all") else "assigned"
    target_users = (
        sorted({str(u).strip() for u in (allowed_users or []) if str(u or "").strip()})
        if target_mode == "assigned"
        else []
    )

    # 先剔除该数字员工历史版本遗留的已不再勾选的托管令牌，再写入本轮新托管集合
    next_hosted_ids = {
        "hosted-" + hashlib.sha256(f"{p_item}:{ut['id']}".encode("utf-8")).hexdigest()[:10]
        for ut, _ in matched
    }
    existing_tokens = [
        dict(t)
        for t in (cfg.get("kb_public_tokens") or [])
        if str(t.get("source_preset_id") or "").strip() != p_item or str(t.get("id") or "") in next_hosted_ids
    ]
    by_id = {str(t.get("id") or ""): idx for idx, t in enumerate(existing_tokens)}
    promoted_summary: list[dict[str, Any]] = []

    for ut, bound_sids in matched:
        fp = hashlib.sha256(f"{p_item}:{ut['id']}".encode("utf-8")).hexdigest()[:10]
        hosted_id = f"hosted-{fp}"
        entry = {
            "id": hosted_id,
            "name": f"{p_title} · {ut['name']}"[:120],
            "token": ut["token"],
            "enabled": True,
            "access_mode": target_mode,
            "allowed_users": list(target_users),
            "dept_labels": [],
            "bound_space_ids": bound_sids,
            "source_owner": owner,
            "source_preset_id": p_item,
        }
        if hosted_id in by_id:
            existing_tokens[by_id[hosted_id]] = entry
        else:
            by_id[hosted_id] = len(existing_tokens)
            existing_tokens.append(entry)
        promoted_summary.append(
            {
                "id": hosted_id,
                "name": entry["name"],
                "access_mode": target_mode,
                "bound_space_ids": bound_sids,
            }
        )

    updates: dict[str, Any] = {"kb_public_tokens": existing_tokens}
    if base_url and not cfg.get("kb_enabled"):
        updates["kb_enabled"] = True
    save_collab_kb_settings(engine, updates, actor=actor)
    return promoted_summary


def sync_hosted_kb_tokens_acl_for_preset(
    engine,
    preset_item: str,
    *,
    visibility_mode: str,
    allowed_users: list[str],
    actor: str = "admin",
) -> int:
    """当数字员工可见范围或定向授权人员变更时，同步更新由该数字员工上架托管的知识令牌 ACL。"""
    p_item = str(preset_item or "").strip()
    if not p_item:
        return 0
    cfg = load_collab_kb_settings(engine, mask_secret=False)
    tokens = [dict(t) for t in (cfg.get("kb_public_tokens") or [])]
    target_mode = "all" if str(visibility_mode or "public").strip().lower() in ("public", "all") else "assigned"
    target_users = (
        sorted({str(u).strip() for u in (allowed_users or []) if str(u or "").strip()})
        if target_mode == "assigned"
        else []
    )
    changed = 0
    for t in tokens:
        if str(t.get("source_preset_id") or "").strip() != p_item:
            continue
        if t.get("access_mode") != target_mode or list(t.get("allowed_users") or []) != target_users:
            t["access_mode"] = target_mode
            t["allowed_users"] = list(target_users)
            changed += 1
    if changed:
        save_collab_kb_settings(engine, {"kb_public_tokens": tokens}, actor=actor)
    return changed


def remove_hosted_kb_tokens_for_preset(
    engine,
    preset_item: str,
    *,
    actor: str = "admin",
) -> int:
    """当数字员工被下架/删除或移除全部个人知识空间绑定时，同步清除其上架托管的知识令牌，避免权限泄漏。"""
    p_item = str(preset_item or "").strip()
    if not p_item:
        return 0
    cfg = load_collab_kb_settings(engine, mask_secret=False)
    prev_tokens = list(cfg.get("kb_public_tokens") or [])
    kept = [dict(t) for t in prev_tokens if str(t.get("source_preset_id") or "").strip() != p_item]
    removed = len(prev_tokens) - len(kept)
    if removed > 0:
        save_collab_kb_settings(engine, {"kb_public_tokens": kept}, actor=actor)
    return removed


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

    # ---- 2.4.5 批量写入/更新切片（保留协议方法供专项调用，个人资料库不再外推） ----
    def batch_update_chunks(
        self,
        chunks: list[dict[str, Any]],
        *,
        knowledge_base_id: str = "",
        skip_judgment: bool = False,
    ) -> bool:
        kb_id = str(knowledge_base_id or self.knowledge_base_id).strip()
        if not kb_id:
            raise ValueError("缺少知识库 ID（knowledge_base_id）")
        if not chunks:
            return True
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
            raise ValueError("缺少知识库 ID（knowledge_base_id）")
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
            "bool_return_document_info": False,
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
            online = int(row.get("ONLINE_STATUS") if row.get("ONLINE_STATUS") is not None else 1)
            if online == 0:
                continue
            out.append(
                {
                    "space_id": sid,
                    "name": str(row.get("NAME") or row.get("name") or sid).strip(),
                    "doc_num": str(row.get("DOC_NUM") or "0"),
                    "kb_num": str(row.get("KNOWLEDGE_BASE_NUM") or "0"),
                    "synopsis": str(row.get("SPACE_SYNOPSIS") or "").strip(),
                    "online_status": online,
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
            "space_id": str(c.get("knowledge_space_id") or c.get("ARG1") or ""),
            "page_num": raw_pages if isinstance(raw_pages, list) else [],
            "page_label": page_label,
            "score": score_f,
        }


# ---- 双层多令牌空间探测与按归属 Token 分组并发检索 ----


def _fetch_spaces_for_token_cached(
    base_url: str,
    bearer_token: str,
    timeout_sec: float,
    *,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    tok = str(bearer_token or "").strip()
    b_url = str(base_url or "").strip().rstrip("/")
    if not b_url or not tok:
        return []
    tok_fp = hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16]
    cache_key = (b_url, tok_fp)
    now_m = time.monotonic()
    if not refresh:
        with _SPACE_CACHE_LOCK:
            hit = _SPACE_CACHE.get(cache_key)
            if hit is not None and (now_m - hit[0]) < _SPACE_CACHE_TTL_SEC:
                return [dict(x) for x in hit[1]]
    cli = SgccKbClient(b_url, tok, timeout_sec=timeout_sec)
    spaces = cli.list_spaces()
    with _SPACE_CACHE_LOCK:
        _SPACE_CACHE[cache_key] = (now_m, [dict(x) for x in spaces])
    return spaces


def _collect_resolved_spaces_for_user(
    engine,
    username: str,
    *,
    refresh: bool = False,
    override_token: str = "",
) -> list[dict[str, Any]]:
    """内部解析当前用户可见的全部知识空间及归属 Token（含 `_owner_token` 内部路由字段，外发前必须剥离）。"""
    cfg = load_collab_kb_settings(engine, mask_secret=False)
    base_url = cfg["kb_base_url"]
    timeout_sec = cfg["kb_timeout_sec"]
    u = str(username or "").strip()
    ov_tok = str(override_token or "").strip()

    explicit_acl_map = {sp["space_id"]: sp for sp in (cfg.get("kb_public_spaces") or [])}
    merged_by_id: dict[str, dict[str, Any]] = {}

    if ov_tok and base_url:
        try:
            for sp in _fetch_spaces_for_token_cached(base_url, ov_tok, timeout_sec, refresh=refresh):
                sid = sp["space_id"]
                merged_by_id[sid] = {
                    "space_id": sid,
                    "name": sp["name"],
                    "rag_id": "",
                    "synopsis": sp.get("synopsis", ""),
                    "doc_num": sp.get("doc_num", ""),
                    "source": "caller_token",
                    "token_label": "调用方令牌",
                    "_owner_token": ov_tok,
                }
        except Exception as exc:
            logger.warning("X-KB-Token 在线探测知识空间失败: %s", exc)
        return list(merged_by_id.values())

    # 1) 平台托管多 Token 池（支持全员公共 all 与场景/部门定向授权 assigned；当 kb_enabled 开启且配置了 Base URL）
    if cfg["kb_enabled"] and base_url:
        active_pub_tokens = [
            t for t in (cfg.get("kb_public_tokens") or []) if t.get("enabled") and t.get("token")
        ]
        # 优先处理全员公共令牌，再处理定向授权托管令牌
        ordered_pub_tokens = sorted(
            active_pub_tokens,
            key=lambda t: 0 if str(t.get("access_mode") or "all") == "all" else 1,
        )
        discovered_from_pub = False
        for pt in ordered_pub_tokens:
            tok_mode = str(pt.get("access_mode") or "all").strip().lower()
            tok_allowed = set(pt.get("allowed_users") or [])
            if tok_mode == "assigned" and (not u or u not in tok_allowed):
                continue
            bound_sids = {str(s).strip() for s in (pt.get("bound_space_ids") or []) if str(s or "").strip()}
            try:
                remote_sps = _fetch_spaces_for_token_cached(
                    base_url, pt["token"], timeout_sec, refresh=refresh
                )
                discovered_from_pub = True
            except Exception as exc:
                logger.warning("平台托管知识令牌 [%s] 探测 spacePage 失败: %s", pt.get("name"), exc)
                remote_sps = []

            for sp in remote_sps:
                sid = sp["space_id"]
                if bound_sids and sid not in bound_sids:
                    continue
                acl_ov = explicit_acl_map.get(sid)
                if acl_ov is not None:
                    if acl_ov.get("access_mode") == "assigned" and (
                        not u or u not in (acl_ov.get("allowed_users") or [])
                    ):
                        continue
                    rag_id = acl_ov.get("rag_id", "")
                    sp_name = acl_ov.get("name") or sp["name"]
                else:
                    # 旧版显式 kb_public_spaces 白名单仅约束未绑定空间的公共令牌，不拦截定向托管令牌
                    if explicit_acl_map and tok_mode == "all" and not bound_sids:
                        continue
                    rag_id = ""
                    sp_name = sp["name"]

                if sid not in merged_by_id:
                    merged_by_id[sid] = {
                        "space_id": sid,
                        "name": sp_name,
                        "rag_id": rag_id,
                        "synopsis": sp.get("synopsis", ""),
                        "doc_num": sp.get("doc_num", ""),
                        "source": "assigned" if tok_mode == "assigned" else "public",
                        "token_id": pt["id"],
                        "token_label": pt["name"],
                        "source_preset_id": pt.get("source_preset_id") or "",
                        "_owner_token": pt["token"],
                    }

        # 兜底：若显式登记了 kb_public_spaces 但在线探测未返回，仍按显式表与第一个激活全员公共 Token 暴露
        all_mode_tokens = [t for t in ordered_pub_tokens if str(t.get("access_mode") or "all") == "all"]
        if explicit_acl_map and all_mode_tokens and not discovered_from_pub:
            primary_tok = all_mode_tokens[0]
            for sid, sp_cfg in explicit_acl_map.items():
                if sp_cfg.get("access_mode") == "all" or (u and u in (sp_cfg.get("allowed_users") or [])):
                    merged_by_id.setdefault(
                        sid,
                        {
                            "space_id": sid,
                            "name": sp_cfg["name"],
                            "rag_id": sp_cfg.get("rag_id", ""),
                            "synopsis": sp_cfg.get("synopsis", ""),
                            "doc_num": sp_cfg.get("doc_num", ""),
                            "source": "public",
                            "token_id": primary_tok["id"],
                            "token_label": primary_tok["name"],
                            "_owner_token": primary_tok["token"],
                        },
                    )

    # 2) 员工个人专属多 Token 池（按登录用户严格隔离；只要配置了 kb_base_url 即可生效）
    if u and base_url:
        personal_tokens = [
            t
            for t in UserKbTokenStore(engine).list_tokens(u, include_secret=True)
            if t.get("enabled") and t.get("token")
        ]
        for ut in personal_tokens:
            try:
                u_spaces = _fetch_spaces_for_token_cached(
                    base_url, ut["token"], timeout_sec, refresh=refresh
                )
            except Exception as exc:
                logger.warning("用户 %s 专属知识令牌 [%s] 探测失败: %s", u, ut.get("name"), exc)
                u_spaces = []
            for sp in u_spaces:
                sid = sp["space_id"]
                if sid in merged_by_id:
                    continue
                merged_by_id[sid] = {
                    "space_id": sid,
                    "name": sp["name"],
                    "rag_id": "",
                    "synopsis": sp.get("synopsis", ""),
                    "doc_num": sp.get("doc_num", ""),
                    "source": "personal",
                    "token_id": ut["id"],
                    "token_label": ut["name"],
                    "_owner_token": ut["token"],
                }

    # 3) 内置可选演示制度规程库（供云测试环境与离线演示直接检索体验）
    if cfg.get("kb_mock_enabled"):
        for dsp in DEMO_KB_SPACES:
            sid = dsp["space_id"]
            merged_by_id.setdefault(
                sid,
                {
                    "space_id": sid,
                    "name": dsp["name"],
                    "rag_id": "",
                    "synopsis": dsp["synopsis"],
                    "doc_num": dsp["doc_num"],
                    "source": "public",
                    "token_label": "内置演示制度库",
                    "_owner_token": "__demo__",
                },
            )

    return list(merged_by_id.values())


def _strip_internal_space_fields(sp: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in sp.items() if not k.startswith("_")}


def list_merged_kb_spaces_for_user(
    engine,
    username: str,
    *,
    refresh: bool = False,
    override_token: str = "",
) -> list[dict[str, Any]]:
    """返回当前用户可见的平台公共知识空间 + 本人专属 Token 知识空间脱敏合并列表。"""
    resolved = _collect_resolved_spaces_for_user(
        engine, username, refresh=refresh, override_token=override_token
    )
    return [_strip_internal_space_fields(sp) for sp in resolved]


def get_enabled_public_spaces_for_user(engine, username: str) -> list[dict[str, Any]]:
    """兼容旧调用入口：返回当前用户可见的公共 + 个人专属知识空间列表。"""
    return list_merged_kb_spaces_for_user(engine, username)


def search_merged_kb_for_user(
    engine,
    username: str,
    query: str,
    *,
    space_ids: list[str] | None = None,
    top_k: int = 10,
    override_token: str = "",
) -> list[dict[str, Any]]:
    """按归属 Token 自动分组并发检索用户可见的公共知识空间与个人专属知识空间。"""
    q = str(query or "").strip()
    if not q:
        return []
    k_lim = max(1, min(30, int(top_k or 10)))
    cfg = load_collab_kb_settings(engine, mask_secret=False)
    resolved = _collect_resolved_spaces_for_user(engine, username, override_token=override_token)
    if not resolved:
        return []

    req_ids = {str(x).strip() for x in (space_ids or []) if str(x or "").strip()}
    if req_ids:
        targets = [sp for sp in resolved if sp["space_id"] in req_ids]
    else:
        targets = resolved
    if not targets:
        return []

    demo_ids = {sp["space_id"] for sp in targets if sp.get("_owner_token") == "__demo__"}
    all_hits: list[dict[str, Any]] = []
    if demo_ids:
        all_hits.extend(_search_demo_kb(q, demo_ids, top_k=k_lim))

    live_targets = [sp for sp in targets if sp.get("_owner_token") and sp.get("_owner_token") != "__demo__"]
    base_url = cfg["kb_base_url"]
    if not live_targets or not base_url:
        all_hits.sort(key=lambda h: float(h.get("score") or 0.0), reverse=True)
        return all_hits[:k_lim]

    sp_meta_by_id = {sp["space_id"]: sp for sp in live_targets}
    rag_jobs: list[dict[str, Any]] = []
    direct_groups: dict[str, list[dict[str, Any]]] = {}
    for sp in live_targets:
        if sp.get("rag_id"):
            rag_jobs.append(sp)
        else:
            direct_groups.setdefault(sp["_owner_token"], []).append(sp)

    def _format_kb_hit(ch: dict[str, Any], sp_meta: dict[str, Any] | None) -> dict[str, Any]:
        sp_id = (sp_meta or {}).get("space_id") or ch.get("space_id") or ""
        sp_name = (sp_meta or {}).get("name") or ""
        src_scope = (sp_meta or {}).get("source") or "public"
        tok_lbl = (sp_meta or {}).get("token_label") or ""
        title_p = ch.get("title") or sp_name or "公司制度文档"
        pg = f" {ch['page_label']}" if ch.get("page_label") else ""
        if src_scope == "personal":
            cite_prefix = f"专属知识库（{tok_lbl}）" if tok_lbl else "专属知识库"
            src_type = "personal_kb"
        elif src_scope == "assigned":
            cite_prefix = f"场景共享知识库（{tok_lbl}）" if tok_lbl else "场景共享知识库"
            src_type = "assigned_kb"
        else:
            cite_prefix = "公司公共知识库"
            src_type = "public_kb"
        sp_part = f"{sp_name} · " if sp_name else ""
        return {
            "source_type": src_type,
            "scope": src_scope,
            "token_label": tok_lbl,
            "public_space_id": sp_id,
            "public_space_name": sp_name,
            "doc_id": ch.get("doc_id", ""),
            "title": title_p,
            "page_label": ch.get("page_label", ""),
            "snippet": (ch.get("text") or "")[:800],
            "score": float(ch.get("score") or 0.0),
            "citation": f"[{cite_prefix}：{sp_part}《{title_p}》{pg}]",
        }

    tasks = []
    for r_sp in rag_jobs:
        tasks.append(("rag", r_sp["_owner_token"], [r_sp]))
    for tok_val, sp_list in direct_groups.items():
        tasks.append(("chunks", tok_val, sp_list))

    def _exec_task(kind: str, tok_val: str, sp_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cli = SgccKbClient(base_url, tok_val, timeout_sec=cfg["kb_timeout_sec"])
        out_local: list[dict[str, Any]] = []
        if kind == "rag":
            sp_cfg = sp_list[0]
            for ch in cli.rag_recall(q, sp_cfg["rag_id"]):
                out_local.append(_format_kb_hit(ch, sp_cfg))
        else:
            sids = [s["space_id"] for s in sp_list]
            fallback_meta = sp_list[0] if len(sp_list) == 1 else None
            for ch in cli.chunks_query(
                q,
                knowledge_space_id_list=sids,
                recall_num=max(k_lim, cfg["kb_recall_num"]),
                rerank_flag=True,
                rerank_score=cfg["kb_rerank_score"],
            ):
                matched_meta = sp_meta_by_id.get(ch.get("space_id") or "") or fallback_meta or sp_list[0]
                out_local.append(_format_kb_hit(ch, matched_meta))
        return out_local

    max_w = max(1, min(6, len(tasks)))
    with ThreadPoolExecutor(max_workers=max_w) as pool:
        futs = [pool.submit(_exec_task, k, t, sps) for k, t, sps in tasks]
        for fut in as_completed(futs):
            try:
                all_hits.extend(fut.result())
            except Exception as exc:
                logger.warning("多令牌知识空间并发检索子任务失败: %s", exc)

    # 按 (doc_id, title, snippet[:120]) 去重并按 score 降序排列
    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for h in sorted(all_hits, key=lambda x: float(x.get("score") or 0.0), reverse=True):
        k = (str(h.get("doc_id") or ""), str(h.get("title") or ""), str(h.get("snippet") or "")[:120])
        if k in seen_keys:
            continue
        seen_keys.add(k)
        deduped.append(h)
        if len(deduped) >= k_lim:
            break
    return deduped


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
