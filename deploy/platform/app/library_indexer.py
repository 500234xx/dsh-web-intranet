"""资料库三层树状索引（L0 目录导览 / L1 文档大纲摘要 / L2 章节语义切块）与夜间空闲调度器（ADR 0010）。

设计原则：
1. 白天秒级结构就绪（0 大模型耗时）：按真实标题层级与完整 Markdown 表格切分，维护 `section_id` /
   `section_path` / `start_char` / `end_char` 与 `content_hash`；
2. 夜间低峰 / 手动急刷语义摘要：按 `/ops` 动态配置的时间窗、LLM 逻辑档位与并发数（默认 2），仅对
   `content_hash` 变更或未就绪文档生成 L1 文档摘要与章节要点（超长文档按一级章节分治提炼再汇总，
   严禁粗暴截断），随后自底向上刷新 L0 文件夹导览；
3. Fail-Loud：大模型调用异常时明确标红 `index_status='failed'` 与原因，严禁写入假摘要。
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import logging
import os
import re
import threading
from typing import Any

from sqlalchemy import text

from app.foundation import now_iso
from app.kb_bridge import SgccKbClient, is_within_night_window, load_collab_kb_settings

logger = logging.getLogger("dsh.platform.library_indexer")

_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$")
_CN_CHAPTER_RE = re.compile(r"^(第[一二三四五六七八九十百千0-9]+[章节篇部][\s：:、.]*.*)$")
_CN_NUM_HEADING_RE = re.compile(r"^([一二三四五六七八九十]+、.{1,80})$")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$")

LONG_DOC_THRESHOLD_CHARS = 6000
MAX_SECTION_INPUT_CHARS = 4500


def compute_content_hash(content_text: str) -> str:
    return hashlib.sha256(str(content_text or "").encode("utf-8")).hexdigest()


def folder_path_of(rel_path: str) -> str:
    s = str(rel_path or "").strip().strip("/").replace("\\", "/")
    if "/" not in s:
        return ""
    return s.rsplit("/", 1)[0]


def _detect_heading(line: str) -> tuple[int, str] | None:
    stripped = line.strip()
    if not stripped or _TABLE_LINE_RE.match(stripped):
        return None
    m = _MD_HEADING_RE.match(stripped)
    if m:
        return len(m.group(1)), m.group(2).strip()[:120]
    m_ch = _CN_CHAPTER_RE.match(stripped)
    if m_ch and len(stripped) <= 90:
        return 1, m_ch.group(1).strip()[:120]
    m_cn = _CN_NUM_HEADING_RE.match(stripped)
    if m_cn and len(stripped) <= 90:
        return 2, m_cn.group(1).strip()[:120]
    return None


def extract_sections_and_chunks(
    markdown_text: str,
    *,
    max_chars: int = 700,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按真实标题层级与完整表格切分文档，返回 `(outline, chunks)`，同时保留字符起止偏移。"""
    cleaned = str(markdown_text or "").strip()
    if not cleaned:
        return [], []

    raw_lines = cleaned.splitlines(keepends=True)
    # 1. 划定章节树（带精确 start_char / end_char 与面包屑 section_path）
    sections: list[dict[str, Any]] = []
    heading_stack: list[tuple[int, str]] = []
    cur_sec: dict[str, Any] | None = None
    offset = 0
    sec_seq = 0

    for raw_ln in raw_lines:
        ln_len = len(raw_ln)
        det = _detect_heading(raw_ln)
        if det is not None:
            lvl, h_title = det
            if cur_sec is not None:
                cur_sec["end_char"] = offset
                sections.append(cur_sec)
            while heading_stack and heading_stack[-1][0] >= lvl:
                heading_stack.pop()
            heading_stack.append((lvl, h_title))
            sec_seq += 1
            sec_path = " > ".join(t for _, t in heading_stack)
            cur_sec = {
                "section_id": f"sec_{sec_seq}",
                "level": lvl,
                "title": h_title,
                "section_path": sec_path,
                "start_char": offset,
                "end_char": offset + ln_len,
                "lines": [raw_ln.rstrip("\r\n")],
                "line_offsets": [(offset, offset + ln_len)],
            }
        else:
            if cur_sec is None:
                sec_seq += 1
                cur_sec = {
                    "section_id": f"sec_{sec_seq}",
                    "level": 1,
                    "title": "正文",
                    "section_path": "正文",
                    "start_char": offset,
                    "end_char": offset + ln_len,
                    "lines": [],
                    "line_offsets": [],
                }
            cur_sec["lines"].append(raw_ln.rstrip("\r\n"))
            cur_sec["line_offsets"].append((offset, offset + ln_len))
            cur_sec["end_char"] = offset + ln_len
        offset += ln_len

    if cur_sec is not None:
        cur_sec["end_char"] = len(cleaned)
        sections.append(cur_sec)

    outline: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []
    chunk_idx = 0

    for sec in sections:
        sec_text = "\n".join(sec["lines"]).strip()
        if not sec_text:
            continue
        first_body = re.sub(r"\s+", " ", sec_text).strip()
        outline.append(
            {
                "section_id": sec["section_id"],
                "level": sec["level"],
                "title": sec["title"],
                "section_path": sec["section_path"],
                "start_char": sec["start_char"],
                "end_char": sec["end_char"],
                "brief": first_body[:120],
            }
        )

        # 2. 按完整 Markdown 表格与段落边界切块（表格在 2*max_chars 内绝不拦腰截断）
        sec_images = list(dict.fromkeys(_MD_IMAGE_RE.findall(sec_text)))
        lines = sec["lines"]
        offsets = sec["line_offsets"]
        # 先将相邻表格行聚合为不可随意拆分单元
        units: list[tuple[str, int, int, bool]] = []
        i = 0
        while i < len(lines):
            if _TABLE_LINE_RE.match(lines[i]):
                t_start = offsets[i][0]
                t_lines = [lines[i]]
                t_end = offsets[i][1]
                i += 1
                while i < len(lines) and _TABLE_LINE_RE.match(lines[i]):
                    t_lines.append(lines[i])
                    t_end = offsets[i][1]
                    i += 1
                t_str = "\n".join(t_lines)
                if len(t_str) <= max_chars * 2 or len(t_lines) <= 3:
                    units.append((t_str, t_start, t_end, True))
                else:
                    # 超长表格按行分片并每片携带表头前两行
                    hdr = t_lines[:2]
                    buf_t = list(hdr)
                    buf_len = sum(len(x) + 1 for x in buf_t)
                    for row_ln in t_lines[2:]:
                        if buf_len + len(row_ln) > max_chars and len(buf_t) > 2:
                            units.append(("\n".join(buf_t), t_start, t_end, True))
                            buf_t = list(hdr)
                            buf_len = sum(len(x) + 1 for x in buf_t)
                        buf_t.append(row_ln)
                        buf_len += len(row_ln) + 1
                    if len(buf_t) > 2:
                        units.append(("\n".join(buf_t), t_start, t_end, True))
            else:
                units.append((lines[i], offsets[i][0], offsets[i][1], False))
                i += 1

        buf_parts: list[str] = []
        buf_len = 0
        buf_start: int | None = None
        buf_end: int = sec["start_char"]

        def _flush(cur_sec=sec, cur_imgs=sec_images, cur_end=buf_end) -> None:
            nonlocal chunk_idx, buf_parts, buf_len, buf_start
            block = "\n".join(buf_parts).strip()
            if block:
                if cur_imgs:
                    missing = [im for im in cur_imgs if im not in block]
                    if missing:
                        block = block + "\n\n" + "\n".join(missing)
                chunks.append(
                    {
                        "chunk_index": chunk_idx,
                        "section_id": cur_sec["section_id"],
                        "heading": cur_sec["title"][:160],
                        "section_path": cur_sec["section_path"][:320],
                        "start_char": buf_start if buf_start is not None else cur_sec["start_char"],
                        "end_char": cur_end,
                        "chunk_text": block,
                    }
                )
                chunk_idx += 1
            buf_parts = []
            buf_len = 0
            buf_start = None

        for u_text, u_s, u_e, is_tbl in units:
            stripped = u_text.strip()
            is_img_only = bool(stripped) and _MD_IMAGE_RE.sub("", stripped).strip() == ""
            limit = max_chars * 2 if is_tbl else max_chars
            if buf_parts and buf_len + len(u_text) > limit and not is_img_only:
                _flush(sec, sec_images, buf_end)
            if buf_start is None:
                buf_start = u_s
            buf_parts.append(u_text)
            buf_len += len(u_text) + 1
            buf_end = u_e
        if buf_parts:
            _flush(sec, sec_images, buf_end)

    return outline, chunks


def _extract_json_from_llm_text(raw: str) -> dict[str, Any]:
    txt = str(raw or "").strip()
    if not txt:
        raise ValueError("大模型返回内容为空")
    # 剥离 ```json ... ``` 围栏
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.S)
    cand = m.group(1) if m else txt
    start = cand.find("{")
    end = cand.rfind("}")
    if start >= 0 and end > start:
        cand = cand[start : end + 1]
    parsed = json.loads(cand)
    if not isinstance(parsed, dict):
        raise ValueError("大模型未返回 JSON 对象")
    return parsed


def summarize_document_l1(
    *,
    title: str,
    rel_path: str,
    content_text: str,
    outline: list[dict[str, Any]],
    llm_call_fn: Callable[[str, str], str],
    tier_id: str,
) -> dict[str, Any]:
    """生成 L1 文档摘要（150-300 字）、关键词与各章节要点；超长文档按一级章节分治提炼再汇总，严禁粗暴截断。"""
    clean = str(content_text or "").strip()
    if not clean:
        raise ValueError("文档正文为空，无法生成语义摘要")

    section_briefs: dict[str, str] = {}
    if len(clean) <= LONG_DOC_THRESHOLD_CHARS:
        outline_titles = "\n".join(
            f"- {s['section_id']}: {s['section_path']}" for s in (outline or [])[:30]
        )
        prompt = (
            f"请为以下企业文档生成精准的中文检索索引摘要，严格输出 JSON（不要输出其他解释文字）：\n"
            f'格式：{{"summary":"150-300字核心业务摘要","keywords":["关键词1","关键词2"],"section_briefs":{{"sec_1":"该节30-60字要点"}}}}\n\n'
            f"文档名：{title}\n路径：{rel_path}\n章节目录：\n{outline_titles}\n\n"
            f"文档正文：\n{clean}"
        )
        raw_reply = llm_call_fn(prompt, tier_id)
        data = _extract_json_from_llm_text(raw_reply)
        summary = str(data.get("summary") or "").strip()
        if not summary:
            raise ValueError("大模型未返回有效 summary 字段")
        keywords = [str(k).strip()[:40] for k in (data.get("keywords") or []) if str(k or "").strip()][:12]
        if isinstance(data.get("section_briefs"), dict):
            for k, v in data["section_briefs"].items():
                if str(v or "").strip():
                    section_briefs[str(k)] = str(v).strip()[:160]
        return {"summary": summary[:600], "keywords": keywords, "section_briefs": section_briefs}

    # 超长文档分治提炼：按章节分段总结，再统一汇总 L1 摘要与关键词
    sec_digests: list[str] = []
    if outline:
        # 归并成不超过 16 组顶层章节片段
        groups: list[tuple[str, str, str]] = []
        for s in outline:
            sc = int(s.get("start_char") or 0)
            ec = int(s.get("end_char") or len(clean))
            seg = clean[sc:ec].strip()
            if not seg:
                continue
            groups.append((str(s["section_id"]), str(s["section_path"]), seg))
        if not groups:
            groups = [("sec_1", "正文", clean)]
    else:
        groups = []
        for idx in range(0, len(clean), MAX_SECTION_INPUT_CHARS):
            groups.append((f"sec_{idx // MAX_SECTION_INPUT_CHARS + 1}", f"第 {idx // MAX_SECTION_INPUT_CHARS + 1} 段", clean[idx : idx + MAX_SECTION_INPUT_CHARS]))

    for sid, spath, seg in groups:
        # 若单章仍超长，按块切为多子段串联提炼，不截断尾部
        sub_parts: list[str] = []
        for pos in range(0, len(seg), MAX_SECTION_INPUT_CHARS):
            sub_chunk = seg[pos : pos + MAX_SECTION_INPUT_CHARS]
            p_sec = (
                f'请用 40-120 字概括该章节的核心要点，严格返回 JSON：{{"brief":"要点"}}\n'
                f"文档：{title}\n章节：{spath}\n内容：\n{sub_chunk}"
            )
            sub_data = _extract_json_from_llm_text(llm_call_fn(p_sec, tier_id))
            b_txt = str(sub_data.get("brief") or sub_data.get("summary") or "").strip()
            if not b_txt:
                raise ValueError(f"章节 {spath} 分治摘要为空")
            sub_parts.append(b_txt)
        merged_sec = "；".join(sub_parts)[:220]
        section_briefs[sid] = merged_sec
        sec_digests.append(f"[{sid} | {spath}] {merged_sec}")

    synth_prompt = (
        f"以下是长文档《{title}》（路径：{rel_path}）按章节分治提炼的全部要点。\n"
        f'请汇总生成 150-300 字全文核心业务摘要及 5-10 个检索关键词，严格返回 JSON：{{"summary":"...","keywords":["..."]}}\n\n'
        + "\n".join(sec_digests)
    )
    synth_data = _extract_json_from_llm_text(llm_call_fn(synth_prompt, tier_id))
    summary = str(synth_data.get("summary") or "").strip()
    if not summary:
        raise ValueError("超长文档分治汇总 summary 为空")
    keywords = [str(k).strip()[:40] for k in (synth_data.get("keywords") or []) if str(k or "").strip()][:12]
    return {"summary": summary[:600], "keywords": keywords, "section_briefs": section_briefs}


def summarize_folder_l0(
    *,
    folder_path: str,
    doc_cards: list[dict[str, Any]],
    llm_call_fn: Callable[[str, str], str],
    tier_id: str,
) -> dict[str, Any]:
    """自底向上生成 L0 文件夹业务主题导览（200-400 字）与关键词。"""
    if not doc_cards:
        return {"summary": "", "keywords": []}
    lines = []
    for d in doc_cards[:40]:
        kws = "、".join((d.get("keywords") or [])[:6])
        lines.append(f"- 《{d['title']}》：{d.get('summary') or d.get('fallback_brief') or ''}（关键词：{kws}）")
    folder_label = folder_path or "根目录"
    prompt = (
        f"请根据文件夹「{folder_label}」下共 {len(doc_cards)} 份文档的摘要，生成 200-400 字的文件夹业务主题导览与核心关键词，\n"
        f'严格输出 JSON：{{"summary":"200-400字导览","keywords":["关键词1","关键词2"]}}\n\n'
        + "\n".join(lines)
    )
    data = _extract_json_from_llm_text(llm_call_fn(prompt, tier_id))
    summary = str(data.get("summary") or "").strip()
    if not summary:
        raise ValueError("文件夹导览摘要为空")
    keywords = [str(k).strip()[:40] for k in (data.get("keywords") or []) if str(k or "").strip()][:12]
    return {"summary": summary[:800], "keywords": keywords}


def sync_doc_chunks_to_sgcc_kb(
    engine,
    *,
    doc_id: str,
    space_id: str,
    rel_path: str,
    folder_path: str,
    title: str,
    ext: str,
    content_hash: str,
    chunks: list[dict[str, Any]],
) -> bool:
    """增量推送单个文档的结构化切片至公司知识底座（2.4.5 batchUpdateChunks），按 content_hash 去重。"""
    client = SgccKbClient.from_engine(engine)
    if client is None or not client.knowledge_base_id:
        return False
    # 先清理该 doc_id 的旧切片（带非空硬保护），避免编辑变短后残留尾部幽灵切片
    try:
        client.delete_chunks(document_ids=[doc_id])
    except Exception as exc:
        logger.debug("sgcc kb pre-delete for %s skipped/warn: %s", doc_id, exc)

    if not chunks:
        return True
    kb_chunks = []
    for ch in chunks:
        cidx = int(ch.get("chunk_index") or 0)
        spath = str(ch.get("section_path") or ch.get("heading") or "正文")
        sid = str(ch.get("section_id") or "")
        text_body = f"《{title}》[{spath}]\n{ch.get('chunk_text') or ''}"
        kb_chunks.append(
            {
                "ID": f"{doc_id}_{cidx}",
                "text": text_body,
                "document_id": doc_id,
                "chunk_index": cidx,
                "ARG1": space_id,
                "ARG2": folder_path,
                "ARG3": sid,
                "ARG4": ext,
                "rel_path": rel_path,
                "title": title,
                "section_path": spath,
            }
        )
    client.batch_update_chunks(kb_chunks)
    ts = now_iso()
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE library_doc_index SET kb_synced_hash = :h, updated_at = :ts WHERE doc_id = :did"),
            {"h": content_hash, "ts": ts, "did": doc_id},
        )
    return True


def delete_docs_from_sgcc_kb(engine, document_ids: list[str]) -> bool:
    """文档删除、移入回收站或取消共享时，实时删除公司知识底座远端切片（严格非空防线）。"""
    clean_ids = [str(d).strip() for d in (document_ids or []) if str(d or "").strip()]
    if not clean_ids:
        return False
    client = SgccKbClient.from_engine(engine)
    if client is None or not client.knowledge_base_id:
        return False
    client.delete_chunks(document_ids=clean_ids)
    return True


class LibraryNightScheduler:
    """资料库夜间低峰 / 手动触发三层语义索引调度器（基于 APScheduler）。"""

    def __init__(self, engine, llm_call_fn: Callable[[str, str], str] | None = None) -> None:
        self.engine = engine
        self._llm_call_fn = llm_call_fn
        self._run_lock = threading.Lock()
        self._scheduler = None

    def set_llm_call_fn(self, fn: Callable[[str, str], str]) -> None:
        self._llm_call_fn = fn

    def start(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("DSH_DISABLE_SCHEDULER") == "1":
            return
        if self._scheduler is not None:
            return
        try:
            from apscheduler.schedulers.background import BackgroundScheduler

            sched = BackgroundScheduler(timezone="Asia/Shanghai")
            sched.add_job(
                self._tick_night_window,
                trigger="interval",
                minutes=15,
                id="dsh_library_night_index",
                replace_existing=True,
                max_instances=1,
            )
            sched.start()
            self._scheduler = sched
            logger.info("library night index scheduler started (15m window check)")
        except Exception as exc:
            logger.warning("failed to start library night scheduler: %s", exc)

    def stop(self) -> None:
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._scheduler = None

    def _tick_night_window(self) -> None:
        cfg = load_collab_kb_settings(self.engine, mask_secret=False)
        if not cfg["index_night_enabled"]:
            return
        if not is_within_night_window(cfg["index_night_window"]):
            return
        self.run_incremental_scan(reason="night_window")

    def run_incremental_scan(
        self,
        *,
        space_ids: list[str] | None = None,
        doc_ids: list[str] | None = None,
        folder_prefix: str = "",
        force: bool = False,
        llm_call_fn: Callable[[str, str], str] | None = None,
        reason: str = "manual",
    ) -> dict[str, Any]:
        """执行增量 L1/L0 语义索引（并发受限、content_hash 去重、失败 Fail-Loud 标红）。"""
        if not self._run_lock.acquire(blocking=False):
            return {"ok": True, "skipped": True, "reason": "已有索引扫描任务正在运行"}
        try:
            fn = llm_call_fn or self._llm_call_fn
            cfg = load_collab_kb_settings(self.engine, mask_secret=False)
            tier_id = cfg["index_llm_tier"]
            concurrency = max(1, min(8, int(cfg["index_max_concurrency"] or 2)))

            with self.engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT d.id, d.space_id, d.rel_path, d.title, d.ext, d.content_text,"
                        " idx.content_hash AS idx_hash, idx.index_status, idx.outline_json, idx.kb_synced_hash"
                        " FROM library_docs d"
                        " LEFT JOIN library_doc_index idx ON idx.doc_id = d.id"
                        " WHERE COALESCE(d.is_folder, 0) = 0 AND COALESCE(d.is_deleted, 0) = 0"
                    )
                ).fetchall()

            space_filter = set(space_ids) if space_ids else None
            doc_filter = set(doc_ids) if doc_ids else None
            f_pref = str(folder_prefix or "").strip().strip("/")

            targets: list[dict[str, Any]] = []
            for r in rows:
                if space_filter is not None and r.space_id not in space_filter:
                    continue
                if doc_filter is not None and r.id not in doc_filter:
                    continue
                rp = str(r.rel_path or r.title or "")
                fp = folder_path_of(rp)
                if f_pref and not (rp == f_pref or rp.startswith(f_pref + "/") or fp == f_pref or fp.startswith(f_pref + "/")):
                    continue
                c_hash = compute_content_hash(r.content_text or "")
                status = str(r.index_status or "pending")
                if not force and status in ("ready", "skipped") and str(r.idx_hash or "") == c_hash:
                    # 仅补齐知识底座切片同步（若之前未推）
                    if status == "ready" and cfg["kb_enabled"] and cfg["kb_knowledge_base_id"] and str(r.kb_synced_hash or "") != c_hash:
                        pass
                    else:
                        continue
                targets.append(
                    {
                        "doc_id": r.id,
                        "space_id": r.space_id,
                        "rel_path": rp,
                        "folder_path": fp,
                        "title": r.title or rp,
                        "ext": r.ext or "",
                        "content_text": r.content_text or "",
                        "content_hash": c_hash,
                        "outline_json": r.outline_json or "[]",
                        "status": status,
                        "kb_synced_hash": str(r.kb_synced_hash or ""),
                    }
                )

            processed = 0
            succeeded = 0
            skipped = 0
            failed = 0
            affected_folders: set[tuple[str, str]] = set()

            def _index_one(item: dict[str, Any]) -> tuple[str, tuple[str, str]]:
                did = item["doc_id"]
                sid = item["space_id"]
                fp = item["folder_path"]
                ts_start = now_iso()
                clean_text = str(item["content_text"] or "").strip()
                if not clean_text:
                    # 纯图片或无提取正文的非文本附件标记为 skipped，避免误报红点失败
                    with self.engine.begin() as conn:
                        conn.execute(
                            text(
                                "INSERT INTO library_doc_index ("
                                " doc_id, space_id, rel_path, folder_path, content_hash, index_status,"
                                " index_error, summary, keywords_json, outline_json, updated_at"
                                ") VALUES (:did, :sid, :rp, :fp, :ch, 'skipped', '', '', '[]', '[]', :ts)"
                                " ON CONFLICT (doc_id) DO UPDATE SET"
                                " space_id = EXCLUDED.space_id, rel_path = EXCLUDED.rel_path,"
                                " folder_path = EXCLUDED.folder_path, content_hash = EXCLUDED.content_hash,"
                                " index_status = 'skipped', index_error = '', summary = '',"
                                " keywords_json = '[]', outline_json = '[]', updated_at = EXCLUDED.updated_at"
                            ),
                            {"did": did, "sid": sid, "rp": item["rel_path"], "fp": fp, "ch": item["content_hash"], "ts": ts_start},
                        )
                    return "skipped", (sid, fp)
                with self.engine.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO library_doc_index ("
                            " doc_id, space_id, rel_path, folder_path, content_hash, index_status, index_error, updated_at"
                            ") VALUES (:did, :sid, :rp, :fp, :ch, 'indexing', '', :ts)"
                            " ON CONFLICT (doc_id) DO UPDATE SET"
                            " index_status = 'indexing', index_error = '', content_hash = :ch, updated_at = :ts"
                        ),
                        {"did": did, "sid": sid, "rp": item["rel_path"], "fp": fp, "ch": item["content_hash"], "ts": ts_start},
                    )
                try:
                    outline, chunks = extract_sections_and_chunks(item["content_text"])
                    if cfg["kb_enabled"] and cfg["kb_knowledge_base_id"] and item["kb_synced_hash"] != item["content_hash"]:
                        sync_doc_chunks_to_sgcc_kb(
                            self.engine,
                            doc_id=did,
                            space_id=sid,
                            rel_path=item["rel_path"],
                            folder_path=fp,
                            title=item["title"],
                            ext=item["ext"],
                            content_hash=item["content_hash"],
                            chunks=chunks,
                        )
                    if fn is None:
                        raise RuntimeError("未配置索引摘要大模型调用器，请先在 /ops 配置推理模型档位")
                    l1 = summarize_document_l1(
                        title=item["title"],
                        rel_path=item["rel_path"],
                        content_text=item["content_text"],
                        outline=outline,
                        llm_call_fn=fn,
                        tier_id=tier_id,
                    )
                    briefs = l1.get("section_briefs") or {}
                    for s_obj in outline:
                        if s_obj["section_id"] in briefs:
                            s_obj["brief"] = briefs[s_obj["section_id"]]
                    ts_done = now_iso()
                    with self.engine.begin() as conn:
                        conn.execute(
                            text(
                                "UPDATE library_doc_index"
                                " SET index_status = 'ready', index_error = '',"
                                "     summary = :sum, keywords_json = :kws, outline_json = :out,"
                                "     indexed_at = :ts, updated_at = :ts"
                                " WHERE doc_id = :did"
                            ),
                            {
                                "sum": l1["summary"],
                                "kws": json.dumps(l1["keywords"], ensure_ascii=False),
                                "out": json.dumps(outline, ensure_ascii=False),
                                "ts": ts_done,
                                "did": did,
                            },
                        )
                    return "ready", (sid, fp)
                except Exception as exc:
                    ts_err = now_iso()
                    err_msg = str(exc)[:500]
                    with self.engine.begin() as conn:
                        conn.execute(
                            text(
                                "UPDATE library_doc_index"
                                " SET index_status = 'failed', index_error = :err, updated_at = :ts"
                                " WHERE doc_id = :did"
                            ),
                            {"err": err_msg, "ts": ts_err, "did": did},
                        )
                    return "failed", (sid, fp)

            if targets:
                with ThreadPoolExecutor(max_workers=concurrency) as pool:
                    futs = [pool.submit(_index_one, t) for t in targets]
                    for fut in as_completed(futs):
                        processed += 1
                        outcome, fkey = fut.result()
                        if outcome == "ready":
                            succeeded += 1
                            affected_folders.add(fkey)
                        elif outcome == "skipped":
                            skipped += 1
                        else:
                            failed += 1

            # 自底向上刷新受影响文件夹的 L0 导览摘要
            folders_updated = 0
            if fn is not None and affected_folders:
                for sid, fp in sorted(affected_folders, key=lambda x: len(x[1]), reverse=True):
                    if self._refresh_folder_l0(sid, fp, fn, tier_id):
                        folders_updated += 1

            return {
                "ok": True,
                "reason": reason,
                "processed": processed,
                "succeeded": succeeded,
                "skipped": skipped,
                "failed": failed,
                "folders_updated": folders_updated,
            }
        finally:
            self._run_lock.release()

    def _refresh_folder_l0(
        self,
        space_id: str,
        folder_path: str,
        llm_call_fn: Callable[[str, str], str],
        tier_id: str,
    ) -> bool:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT d.id, d.title, d.rel_path, idx.content_hash, idx.summary, idx.keywords_json"
                    " FROM library_docs d"
                    " LEFT JOIN library_doc_index idx ON idx.doc_id = d.id"
                    " WHERE d.space_id = :sid AND COALESCE(d.is_folder, 0) = 0 AND COALESCE(d.is_deleted, 0) = 0"
                ),
                {"sid": space_id},
            ).fetchall()
            prev = conn.execute(
                text("SELECT source_hash FROM library_folder_index WHERE space_id = :sid AND folder_path = :fp"),
                {"sid": space_id, "fp": folder_path},
            ).first()

        cards = []
        hash_parts = []
        for r in rows:
            fp = folder_path_of(r.rel_path or r.title or "")
            if folder_path:
                if fp != folder_path and not fp.startswith(folder_path + "/"):
                    continue
            kws = []
            try:
                kws = json.loads(r.keywords_json or "[]")
            except (TypeError, ValueError, json.JSONDecodeError):
                kws = []
            cards.append(
                {
                    "doc_id": r.id,
                    "title": r.title or r.rel_path,
                    "summary": r.summary or "",
                    "keywords": kws if isinstance(kws, list) else [],
                }
            )
            hash_parts.append(f"{r.id}:{r.content_hash or ''}")

        src_hash = hashlib.sha256("|".join(sorted(hash_parts)).encode("utf-8")).hexdigest()
        if prev is not None and str(prev.source_hash or "") == src_hash:
            return False

        ts = now_iso()
        if not cards:
            with self.engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM library_folder_index WHERE space_id = :sid AND folder_path = :fp"),
                    {"sid": space_id, "fp": folder_path},
                )
            return True

        try:
            l0 = summarize_folder_l0(
                folder_path=folder_path,
                doc_cards=cards,
                llm_call_fn=llm_call_fn,
                tier_id=tier_id,
            )
        except Exception as exc:
            logger.warning("L0 folder summary failed for %s/%s: %s", space_id, folder_path, exc)
            return False

        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_folder_index ("
                    " space_id, folder_path, doc_count, summary, keywords_json, source_hash, updated_at"
                    ") VALUES (:sid, :fp, :cnt, :sum, :kws, :sh, :ts)"
                    " ON CONFLICT (space_id, folder_path) DO UPDATE SET"
                    " doc_count = EXCLUDED.doc_count,"
                    " summary = EXCLUDED.summary,"
                    " keywords_json = EXCLUDED.keywords_json,"
                    " source_hash = EXCLUDED.source_hash,"
                    " updated_at = EXCLUDED.updated_at"
                ),
                {
                    "sid": space_id,
                    "fp": folder_path,
                    "cnt": len(cards),
                    "sum": l0["summary"],
                    "kws": json.dumps(l0["keywords"], ensure_ascii=False),
                    "sh": src_hash,
                    "ts": ts,
                },
            )
        return True
