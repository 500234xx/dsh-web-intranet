"""个人资料库检索索引与内置 MCP 检索读取通道。

平台仅维护每用户严格隔离的个人资料库全文与分块检索索引（space_id = 'personal:<username>'），
不承载共享团队空间、模板中心或外部重量级文档服务；文件实体存放在用户独立工作空间卷内。
"""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import html as _html
import io
import json
import os
import re
import threading
import urllib.request

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from app.foundation import now_iso

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_BASE64_DATA_URI_RE = re.compile(r"data:[a-zA-Z0-9.+/-]+;base64,[A-Za-z0-9+/=\s]+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TEXT_EXTRACT_EXTS = {
    ".md",
    ".txt",
    ".json",
    ".py",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".sql",
    ".sh",
    ".log",
    ".tsv",
    ".xml",
    ".drawio",
    ".mm",
}


def strip_base64_noise(raw_text: str) -> str:
    """剥离内嵌 Base64 数据噪音，完整保留业务正文。"""
    return _BASE64_DATA_URI_RE.sub("[内嵌Base64媒体已剥离]", str(raw_text or ""))


def _any_safe_ext(title_or_path: str) -> str:
    _, ext = os.path.splitext(str(title_or_path or "").strip().lower())
    if ext and re.match(r"^\.[a-z0-9]{1,10}$", ext):
        return ".html" if ext == ".htm" else ext
    return ""


def _mime_of(ext: str) -> str:
    return {
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pdf": "application/pdf",
        ".html": "text/html; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".tsv": "text/tab-separated-values; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".json": "application/json; charset=utf-8",
    }.get((ext or "").lower(), "application/octet-stream")


def personal_space_id(username: str) -> str:
    uname = str(username or "").strip()
    if not uname:
        raise ValueError("username required")
    return f"personal:{uname}"


def normalize_personal_rel_path(raw_path: str) -> str:
    """归一化个人工作空间内的相对路径，严防 '..' 路径穿越或空路径。"""
    s = str(raw_path or "").strip().replace("\\", "/")
    s = s.lstrip("/")
    parts = [p.strip() for p in s.split("/") if p.strip() and p.strip() != "."]
    if not parts or ".." in parts or any("\x00" in p for p in parts):
        raise ValueError(f"非法的个人资料库相对路径: {raw_path}")
    norm = "/".join(parts)
    if len(norm) > 500:
        raise ValueError("个人资料库相对路径超出长度上限")
    return norm


def personal_doc_id(username: str, rel_path: str) -> str:
    digest = hashlib.sha256(f"{username}:{rel_path}".encode("utf-8")).hexdigest()[:24]
    return f"pdoc-{digest}"


_DOC_SERVICE_EXTRACT_EXTS = {
    ".ofd",
    ".doc",
    ".xls",
    ".ppt",
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
}


_DOC_SERVICE_RR_LOCK = threading.Lock()
_DOC_SERVICE_RR_CURSOR = 0


def _doc_service_timeout_sec() -> float:
    raw = (os.environ.get("DSH_LIBRARY_DOC_TIMEOUT_SEC") or "").strip()
    if raw:
        try:
            return max(5.0, min(300.0, float(raw)))
        except ValueError:
            pass
    return 45.0


def _extract_via_doc_service(
    ext: str,
    raw_bytes: bytes,
    *,
    doc_urls: list[str] | None = None,
    doc_token: str = "",
) -> str | None:
    """当已配置公共离线文档服务（doc-service）时，优先同源复用 /v1/extract 抽取（原生支持 .ofd/.doc/.xls/.ppt）。"""
    global _DOC_SERVICE_RR_CURSOR
    if not raw_bytes or ext not in _DOC_SERVICE_EXTRACT_EXTS:
        return None
    candidates = [str(u).strip().rstrip("/") for u in (doc_urls or []) if str(u or "").strip()]
    if not candidates:
        raw_urls = str(os.environ.get("DSH_DOC_SERVICE_URLS") or "").strip()
        candidates = [u.strip().rstrip("/") for u in raw_urls.split(",") if u.strip()]
    if not candidates:
        return None
    with _DOC_SERVICE_RR_LOCK:
        start = _DOC_SERVICE_RR_CURSOR % len(candidates)
        _DOC_SERVICE_RR_CURSOR += 1
    ordered = candidates[start:] + candidates[:start]
    eff_token = str(
        doc_token
        or os.environ.get("DSH_DOC_API_TOKEN")
        or os.environ.get("DSH_PLATFORM_API_TOKEN")
        or ""
    ).strip()
    headers = {"Content-Type": "application/json"}
    if eff_token:
        headers["Authorization"] = f"Bearer {eff_token}"
    timeout_sec = _doc_service_timeout_sec()
    payload = json.dumps(
        {
            "filename": f"document{ext}",
            "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
            "extract_tables": True,
        }
    ).encode("utf-8")
    for cand in ordered:
        try:
            req = urllib.request.Request(
                f"{cand}/v1/extract",
                data=payload,
                headers=headers,
                method="POST",
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=timeout_sec) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            md = strip_base64_noise(str(data.get("markdown") or data.get("text") or "")).strip()
            if md:
                return md
        except Exception:
            continue
    return None


def extract_structured_markdown(
    ext: str,
    raw_bytes: bytes,
    text_fallback: str = "",
    *,
    doc_urls: list[str] | None = None,
    doc_token: str = "",
) -> str:
    """将常见办公文档字节流提取为结构化 Markdown，供个人资料库同步与全文检索使用。"""
    ext = (ext or "").lower()
    if ext in (".html", ".htm"):
        txt = raw_bytes.decode("utf-8", errors="replace") if raw_bytes else text_fallback
        txt = strip_base64_noise(txt)
        txt = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", txt)
        txt = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n", txt)
        txt = _HTML_TAG_RE.sub("", txt)
        return _html.unescape(txt).strip()

    if ext in _TEXT_EXTRACT_EXTS or (not raw_bytes and text_fallback):
        txt = raw_bytes.decode("utf-8", errors="replace") if raw_bytes else text_fallback
        return strip_base64_noise(txt).strip()

    doc_svc_md = _extract_via_doc_service(ext, raw_bytes, doc_urls=doc_urls, doc_token=doc_token)
    if doc_svc_md:
        return doc_svc_md

    if ext == ".csv":
        txt = raw_bytes.decode("utf-8-sig", errors="replace") if raw_bytes else text_fallback
        reader = list(csv.reader(io.StringIO(txt)))
        if not reader:
            return ""
        hdr = [c.strip() for c in reader[0]]
        lines = [
            "| " + " | ".join(hdr) + " |",
            "| " + " | ".join(["---"] * len(hdr)) + " |",
        ]
        for row in reader[1:500]:
            padded = (row + [""] * len(hdr))[: len(hdr)]
            lines.append("| " + " | ".join(c.strip().replace("\n", " ") for c in padded) + " |")
        return "\n".join(lines)

    if ext == ".docx" and raw_bytes:
        from docx import Document

        doc = Document(io.BytesIO(raw_bytes))
        parts: list[str] = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            st_name = (p.style.name if p.style else "").lower()
            if "heading 1" in st_name:
                parts.append(f"# {t}")
            elif "heading 2" in st_name:
                parts.append(f"## {t}")
            elif "heading 3" in st_name:
                parts.append(f"### {t}")
            else:
                parts.append(t)
        for tbl in doc.tables:
            rows = [[cell.text.strip().replace("\n", " ") for cell in r.cells] for r in tbl.rows]
            if rows:
                parts.append("| " + " | ".join(rows[0]) + " |")
                parts.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                for r in rows[1:]:
                    parts.append("| " + " | ".join(r) + " |")
        return "\n\n".join(parts).strip()

    if ext == ".xlsx" and raw_bytes:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        parts = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            parts.append(f"## 工作表：{sheet_name}")
            rows = []
            for row in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip().replace("\n", " ") for v in row]
                if any(vals):
                    rows.append(vals)
                if len(rows) >= 300:
                    break
            if rows:
                cols = max(len(r) for r in rows)
                norm = [r + [""] * (cols - len(r)) for r in rows]
                parts.append("| " + " | ".join(norm[0]) + " |")
                parts.append("| " + " | ".join(["---"] * cols) + " |")
                for r in norm[1:]:
                    parts.append("| " + " | ".join(r) + " |")
        return "\n\n".join(parts).strip()

    if ext == ".pptx" and raw_bytes:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(raw_bytes))
        parts = []
        for idx, slide in enumerate(prs.slides, start=1):
            slide_lines = [f"## 第 {idx} 页幻灯片"]
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                    if txt:
                        slide_lines.append(txt)
                if getattr(shape, "has_table", False):
                    rows = [
                        [c.text.strip().replace("\n", " ") for c in r.cells]
                        for r in shape.table.rows
                    ]
                    if rows:
                        slide_lines.append("| " + " | ".join(rows[0]) + " |")
                        slide_lines.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                        for r in rows[1:]:
                            slide_lines.append("| " + " | ".join(r) + " |")
            parts.append("\n".join(slide_lines))
        return "\n\n".join(parts).strip()

    if ext == ".pdf" and raw_bytes:
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            parts = []
            for idx, page in enumerate(reader.pages, start=1):
                t = (page.extract_text() or "").strip()
                if t:
                    parts.append(f"## 第 {idx} 页\n{t}")
            return "\n\n".join(parts).strip()
        except Exception:
            return strip_base64_noise(text_fallback).strip()

    return strip_base64_noise(text_fallback).strip()


def split_into_chunks(markdown_text: str, max_chars: int = 560) -> list[tuple[str, str]]:
    """按标题章节切分为结构化检索分块，返回 [(heading, chunk_content), ...]。"""
    cleaned = strip_base64_noise(markdown_text).strip()
    if not cleaned:
        return []

    sections: list[tuple[str, list[str]]] = []
    cur_heading = "正文"
    cur_lines: list[str] = []
    for line in cleaned.splitlines():
        stripped = line.strip()
        if re.match(r"^#{1,4}\s+", stripped) or re.match(r"^[一二三四五六七八九十]+、", stripped):
            if cur_lines:
                sections.append((cur_heading, cur_lines))
            cur_heading = re.sub(r"^#{1,4}\s+", "", stripped)[:120]
            cur_lines = [stripped]
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_heading, cur_lines))

    chunks: list[tuple[str, str]] = []
    for heading, lines in sections:
        sec_text = "\n".join(lines).strip()
        if not sec_text:
            continue
        sec_images = list(dict.fromkeys(_MD_IMAGE_RE.findall(sec_text)))
        sec_chunks: list[str] = []
        buf: list[str] = []
        buf_len = 0
        for line in lines:
            stripped = line.strip()
            is_img_only = bool(stripped) and _MD_IMAGE_RE.sub("", stripped).strip() == ""
            if buf_len + len(line) > max_chars and buf and not is_img_only:
                block = "\n".join(buf).strip()
                if block:
                    sec_chunks.append(block)
                buf = []
                buf_len = 0
            buf.append(line)
            buf_len += len(line) + 1
        if buf:
            block = "\n".join(buf).strip()
            if block:
                sec_chunks.append(block)
        for ch in sec_chunks:
            if sec_images:
                missing = [im for im in sec_images if im not in ch]
                if missing:
                    ch = ch + "\n\n" + "\n".join(missing)
            chunks.append((heading, ch))
    return chunks


def _extract_snippet(text_val: str, terms: list[str], max_len: int = 220) -> str:
    raw = re.sub(r"\s+", " ", str(text_val or "")).strip()
    if not raw:
        return ""
    if not terms:
        return raw[:max_len]
    lower = raw.lower()
    pos = -1
    for t in terms:
        idx = lower.find(t.lower())
        if idx >= 0:
            pos = idx
            break
    if pos < 0:
        return raw[:max_len]
    start = max(0, pos - 48)
    end = min(len(raw), start + max_len)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(raw) else ""
    return f"{prefix}{raw[start:end]}{suffix}"


class LibraryStore:
    """纯个人资料库检索索引存储（严格按 space_id='personal:<username>' 隔离）。"""

    def __init__(self, engine, *, doc_service_resolver=None):
        self.engine = engine
        self._ensured = False
        self._doc_service_resolver = doc_service_resolver
        self._b64_hashes: dict[tuple[str, str], str] = {}
        self._b64_hashes_lock = threading.Lock()

    def _resolve_doc_service_config(self) -> tuple[list[str], str]:
        if callable(self._doc_service_resolver):
            try:
                res = self._doc_service_resolver()
                if isinstance(res, tuple) and len(res) == 2:
                    urls, tok = res
                    clean_urls = [str(u).strip().rstrip("/") for u in (urls or []) if str(u or "").strip()]
                    return clean_urls, str(tok or "").strip()
            except Exception:
                pass
        return [], ""

    def ensure(self) -> None:
        if self._ensured:
            return
        is_sqlite = self.engine.dialect.name == "sqlite"
        chunk_pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_docs ("
                    " id TEXT PRIMARY KEY,"
                    " space_id TEXT NOT NULL,"
                    " rel_path TEXT NOT NULL DEFAULT '',"
                    " is_folder INTEGER NOT NULL DEFAULT 0,"
                    " title TEXT NOT NULL DEFAULT '',"
                    " ext TEXT NOT NULL DEFAULT '',"
                    " mime_type TEXT NOT NULL DEFAULT '',"
                    " size_bytes INTEGER NOT NULL DEFAULT 0,"
                    " content_text TEXT NOT NULL DEFAULT '',"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " updated_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " is_deleted INTEGER NOT NULL DEFAULT 0)"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS library_doc_chunks ("
                    f" id {chunk_pk},"
                    " doc_id TEXT NOT NULL,"
                    " space_id TEXT NOT NULL,"
                    " chunk_index INTEGER NOT NULL DEFAULT 0,"
                    " heading TEXT NOT NULL DEFAULT '',"
                    " chunk_text TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_library_docs_space"
                    " ON library_docs (space_id)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_library_chunks_space_doc"
                    " ON library_doc_chunks (space_id, doc_id)"
                )
            )
        insp = inspect(self.engine)
        existing_cols = {c["name"] for c in insp.get_columns("library_docs")}
        if "rel_path" not in existing_cols:
            with self.engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE library_docs ADD COLUMN rel_path TEXT NOT NULL DEFAULT ''")
                )
        chunk_cols = {c["name"] for c in insp.get_columns("library_doc_chunks")}
        if "content" in chunk_cols and "chunk_text" not in chunk_cols:
            with self.engine.begin() as conn:
                if not is_sqlite:
                    conn.execute(text("DROP INDEX IF EXISTS ix_library_doc_chunks_fts"))
                conn.execute(
                    text("ALTER TABLE library_doc_chunks RENAME COLUMN content TO chunk_text")
                )
                if not is_sqlite:
                    conn.execute(
                        text("ALTER TABLE library_doc_chunks ALTER COLUMN chunk_text SET DEFAULT ''")
                    )
                    conn.execute(
                        text(
                            "CREATE INDEX IF NOT EXISTS ix_library_doc_chunks_fts"
                            " ON library_doc_chunks USING GIN"
                            " (to_tsvector('simple', coalesce(heading, '') || ' ' || coalesce(chunk_text, '')))"
                        )
                    )
        elif "content" in chunk_cols and "chunk_text" in chunk_cols:
            with self.engine.begin() as conn:
                if not is_sqlite:
                    conn.execute(text("DROP INDEX IF EXISTS ix_library_doc_chunks_fts"))
                conn.execute(
                    text(
                        "UPDATE library_doc_chunks"
                        " SET chunk_text = content"
                        " WHERE (chunk_text IS NULL OR chunk_text = '')"
                        "   AND content IS NOT NULL AND content != ''"
                    )
                )
                conn.execute(text("ALTER TABLE library_doc_chunks DROP COLUMN content"))
                if not is_sqlite:
                    conn.execute(
                        text(
                            "CREATE INDEX IF NOT EXISTS ix_library_doc_chunks_fts"
                            " ON library_doc_chunks USING GIN"
                            " (to_tsvector('simple', coalesce(heading, '') || ' ' || coalesce(chunk_text, '')))"
                        )
                    )
        elif "chunk_text" not in chunk_cols:
            with self.engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE library_doc_chunks ADD COLUMN chunk_text TEXT NOT NULL DEFAULT ''")
                )
        self._ensured = True

    def _reindex_doc_conn(self, conn, doc_id: str, space_id: str, content_text: str) -> None:
        conn.execute(
            text("DELETE FROM library_doc_chunks WHERE doc_id = :did AND space_id = :sid"),
            {"did": doc_id, "sid": space_id},
        )
        chunks = split_into_chunks(content_text)
        for idx, (heading, ctext) in enumerate(chunks):
            conn.execute(
                text(
                    "INSERT INTO library_doc_chunks"
                    " (doc_id, space_id, chunk_index, heading, chunk_text)"
                    " VALUES (:did, :sid, :idx, :hd, :txt)"
                ),
                {
                    "did": doc_id,
                    "sid": space_id,
                    "idx": idx,
                    "hd": heading[:160],
                    "txt": ctext,
                },
            )

    def sync_personal_items(
        self,
        username: str,
        items: list[dict],
        *,
        prune_missing: bool = False,
    ) -> dict:
        """批量幂等同步本人工作空间文件元数据与分块全文至 personal:<username>。"""
        self.ensure()
        sid = personal_space_id(username)
        if not isinstance(items, list):
            raise ValueError("items 必须为数组")
        if len(items) > 5000:
            raise ValueError("单次同步文件数量超出上限（5000）")

        now = now_iso()
        existing_map: dict[str, dict] = {}
        with self.engine.connect() as conn:
            for r in conn.execute(
                text(
                    "SELECT id, title, ext, size_bytes, updated_at, content_text, is_deleted"
                    " FROM library_docs WHERE space_id = :sid"
                ),
                {"sid": sid},
            ):
                existing_map[str(r.id)] = {
                    "title": str(r.title or ""),
                    "ext": str(r.ext or ""),
                    "size_bytes": int(r.size_bytes or 0),
                    "updated_at": str(r.updated_at or ""),
                    "content_text": str(r.content_text or ""),
                    "is_deleted": int(r.is_deleted or 0),
                }

        deduped_items: list[tuple[str, str, dict]] = []
        seen_ids: set[str] = set()
        for raw_item in items:
            if not isinstance(raw_item, dict):
                raise ValueError("items 元素必须为对象")
            rel_path = normalize_personal_rel_path(str(raw_item.get("rel_path") or ""))
            doc_id = personal_doc_id(username, rel_path)
            if doc_id in seen_ids:
                deduped_items = [pair for pair in deduped_items if pair[0] != doc_id]
            seen_ids.add(doc_id)
            deduped_items.append((doc_id, rel_path, raw_item))

        doc_urls, doc_token = self._resolve_doc_service_config()
        changed_rows: list[dict] = []
        skipped = 0
        for doc_id, rel_path, raw_item in deduped_items:
            default_title = os.path.basename(rel_path) or rel_path
            title = str(raw_item.get("title") or default_title).strip()[:240] or default_title
            ext = str(
                raw_item.get("ext") or _any_safe_ext(rel_path) or _any_safe_ext(title)
            ).strip().lower()[:16]
            if ext and not ext.startswith("."):
                ext = "." + ext
            try:
                size_bytes = max(0, int(raw_item.get("size_bytes") or 0))
            except (TypeError, ValueError):
                size_bytes = 0
            raw_updated_at = str(raw_item.get("updated_at") or "").strip()[:64]
            updated_at = raw_updated_at or now

            raw_text = str(raw_item.get("content_text") or "")
            raw_b64 = str(raw_item.get("content_b64") or "")
            prev = existing_map.get(doc_id)
            meta_same = (
                prev is not None
                and prev["is_deleted"] == 0
                and prev["title"] == title
                and prev["ext"] == ext
                and prev["size_bytes"] == size_bytes
            )

            if meta_same and not raw_text and raw_b64:
                b64_hash = hashlib.sha256(raw_b64.encode("ascii", errors="ignore")).hexdigest()
                with self._b64_hashes_lock:
                    prev_hash = self._b64_hashes.get((sid, doc_id))
                mtime_same = bool(raw_updated_at and raw_updated_at == prev["updated_at"])
                hash_same = bool(prev_hash and prev_hash == b64_hash)
                if prev["content_text"] and (mtime_same or hash_same):
                    skipped += 1
                    continue
                try:
                    raw_bytes = base64.b64decode(raw_b64, validate=False)
                    raw_text = extract_structured_markdown(
                        ext,
                        raw_bytes,
                        doc_urls=doc_urls,
                        doc_token=doc_token,
                    )
                except Exception:
                    raw_text = ""
                with self._b64_hashes_lock:
                    if len(self._b64_hashes) > 10000:
                        self._b64_hashes.clear()
                    self._b64_hashes[(sid, doc_id)] = b64_hash
            elif not raw_text and raw_b64:
                b64_hash = hashlib.sha256(raw_b64.encode("ascii", errors="ignore")).hexdigest()
                try:
                    raw_bytes = base64.b64decode(raw_b64, validate=False)
                    raw_text = extract_structured_markdown(
                        ext,
                        raw_bytes,
                        doc_urls=doc_urls,
                        doc_token=doc_token,
                    )
                except Exception:
                    raw_text = ""
                with self._b64_hashes_lock:
                    if len(self._b64_hashes) > 10000:
                        self._b64_hashes.clear()
                    self._b64_hashes[(sid, doc_id)] = b64_hash

            content_text = strip_base64_noise(raw_text).strip()
            if (
                meta_same
                and content_text == prev["content_text"]
                and (not raw_updated_at or raw_updated_at == prev["updated_at"])
            ):
                skipped += 1
                continue

            changed_rows.append(
                {
                    "doc_id": doc_id,
                    "rel_path": rel_path,
                    "title": title,
                    "ext": ext,
                    "mime_type": _mime_of(ext),
                    "size_bytes": size_bytes,
                    "updated_at": updated_at,
                    "content_text": content_text,
                }
            )

        pruned = 0
        with self.engine.begin() as conn:
            for row in changed_rows:
                conn.execute(
                    text(
                        "INSERT INTO library_docs"
                        " (id, space_id, rel_path, is_folder, title, ext, mime_type,"
                        "  size_bytes, content_text, created_by, updated_by, created_at, updated_at, is_deleted)"
                        " VALUES (:id, :sid, :rp, 0, :title, :ext, :mime,"
                        "  :sz, :txt, :u, :u, :cat, :uat, 0)"
                        " ON CONFLICT (id) DO UPDATE SET"
                        " space_id = EXCLUDED.space_id,"
                        " rel_path = EXCLUDED.rel_path,"
                        " is_folder = 0,"
                        " title = EXCLUDED.title,"
                        " ext = EXCLUDED.ext,"
                        " mime_type = EXCLUDED.mime_type,"
                        " size_bytes = EXCLUDED.size_bytes,"
                        " content_text = EXCLUDED.content_text,"
                        " updated_by = EXCLUDED.updated_by,"
                        " updated_at = EXCLUDED.updated_at,"
                        " is_deleted = 0"
                    ),
                    {
                        "id": row["doc_id"],
                        "sid": sid,
                        "rp": row["rel_path"],
                        "title": row["title"],
                        "ext": row["ext"],
                        "mime": row["mime_type"],
                        "sz": row["size_bytes"],
                        "txt": row["content_text"],
                        "u": username,
                        "cat": now,
                        "uat": row["updated_at"],
                    },
                )
                self._reindex_doc_conn(conn, row["doc_id"], sid, row["content_text"])

            if prune_missing:
                if seen_ids:
                    id_list = sorted(seen_ids)
                    ph = ", ".join(f":keep_{i}" for i in range(len(id_list)))
                    params = {"sid": sid, **{f"keep_{i}": did for i, did in enumerate(id_list)}}
                    conn.execute(
                        text(f"DELETE FROM library_doc_chunks WHERE space_id = :sid AND doc_id NOT IN ({ph})"),
                        params,
                    )
                    del_res = conn.execute(
                        text(f"DELETE FROM library_docs WHERE space_id = :sid AND id NOT IN ({ph})"),
                        params,
                    )
                    pruned = int(del_res.rowcount or 0)
                else:
                    conn.execute(
                        text("DELETE FROM library_doc_chunks WHERE space_id = :sid"),
                        {"sid": sid},
                    )
                    del_res = conn.execute(
                        text("DELETE FROM library_docs WHERE space_id = :sid"),
                        {"sid": sid},
                    )
                    pruned = int(del_res.rowcount or 0)
                with self._b64_hashes_lock:
                    for key in [k for k in list(self._b64_hashes.keys()) if k[0] == sid and k[1] not in seen_ids]:
                        self._b64_hashes.pop(key, None)

        return {"ok": True, "synced": len(deduped_items), "skipped": skipped, "pruned": pruned}

    def search_personal(self, username: str, query: str = "", *, limit: int = 20) -> list[dict]:
        """在调用者本人的 personal:<username> 空间内检索文档标题、路径与正文分块。"""
        self.ensure()
        sid = personal_space_id(username)
        lim = max(1, min(int(limit or 20), 100))
        q = str(query or "").strip()
        terms = [t for t in re.split(r"\s+", q) if t][:6]

        with self.engine.connect() as conn:
            if not terms:
                rows = conn.execute(
                    text(
                        "SELECT id, rel_path, title, ext, size_bytes, updated_at, content_text"
                        " FROM library_docs"
                        " WHERE space_id = :sid AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                        " ORDER BY updated_at DESC, id ASC LIMIT :lim"
                    ),
                    {"sid": sid, "lim": lim},
                ).all()
                return [
                    {
                        "doc_id": r.id,
                        "rel_path": r.rel_path or r.title,
                        "title": r.title,
                        "snippet": _extract_snippet(r.content_text or "", []),
                        "ext": r.ext or "",
                        "size_bytes": int(r.size_bytes or 0),
                        "updated_at": r.updated_at or "",
                    }
                    for r in rows
                ]

            doc_rows = conn.execute(
                text(
                    "SELECT id, rel_path, title, ext, size_bytes, updated_at, content_text"
                    " FROM library_docs"
                    " WHERE space_id = :sid AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                ),
                {"sid": sid},
            ).all()
            chunk_rows = conn.execute(
                text(
                    "SELECT doc_id, heading, chunk_text"
                    " FROM library_doc_chunks"
                    " WHERE space_id = :sid"
                    " ORDER BY chunk_index ASC"
                ),
                {"sid": sid},
            ).all()

        chunks_by_doc: dict[str, list[tuple[str, str]]] = {}
        for cr in chunk_rows:
            chunks_by_doc.setdefault(cr.doc_id, []).append((cr.heading or "", cr.chunk_text or ""))

        scored: list[tuple[int, str, dict]] = []
        for r in doc_rows:
            title_l = (r.title or "").lower()
            rel_l = (r.rel_path or "").lower()
            body_l = (r.content_text or "").lower()
            score = 0
            best_snippet = ""

            for t in terms:
                tl = t.lower()
                if tl in title_l:
                    score += 10
                if tl in rel_l:
                    score += 6
                if tl in body_l:
                    score += 3

            for heading, ctext in chunks_by_doc.get(r.id, []):
                cl = f"{heading}\n{ctext}".lower()
                hit_cnt = sum(1 for t in terms if t.lower() in cl)
                if hit_cnt > 0:
                    score += hit_cnt * 4
                    if not best_snippet:
                        best_snippet = _extract_snippet(ctext, terms)

            if score <= 0:
                continue
            if not best_snippet:
                best_snippet = _extract_snippet(r.content_text or r.title or "", terms)

            scored.append(
                (
                    score,
                    r.updated_at or "",
                    {
                        "doc_id": r.id,
                        "rel_path": r.rel_path or r.title,
                        "title": r.title,
                        "snippet": best_snippet,
                        "ext": r.ext or "",
                        "size_bytes": int(r.size_bytes or 0),
                        "updated_at": r.updated_at or "",
                    },
                )
            )

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item for _, _, item in scored[:lim]]

    def search_chunks(
        self,
        username: str,
        query: str,
        *,
        limit: int = 8,
        path_prefix: str = "",
    ) -> list[dict]:
        """MCP 分块全文检索：严格限定在调用者本人的 personal:<username> 空间内，可选限定子目录前缀。"""
        self.ensure()
        sid = personal_space_id(username)
        lim = max(1, min(int(limit or 8), 30))
        q = str(query or "").strip()
        if not q:
            return []
        norm_prefix = ""
        if str(path_prefix or "").strip():
            try:
                norm_prefix = normalize_personal_rel_path(str(path_prefix).strip())
            except ValueError:
                norm_prefix = ""
        terms = [t for t in re.split(r"\s+", q) if t][:6]

        with self.engine.connect() as conn:
            raw_docs = conn.execute(
                text(
                    "SELECT id, rel_path, title, ext, size_bytes, updated_at, content_text"
                    " FROM library_docs"
                    " WHERE space_id = :sid AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                ),
                {"sid": sid},
            ).all()
            docs = {
                r.id: r
                for r in raw_docs
                if not norm_prefix
                or (r.rel_path or "") == norm_prefix
                or (r.rel_path or "").startswith(f"{norm_prefix}/")
            }
            if not docs:
                return []
            chunk_rows = conn.execute(
                text(
                    "SELECT doc_id, chunk_index, heading, chunk_text"
                    " FROM library_doc_chunks"
                    " WHERE space_id = :sid"
                    " ORDER BY doc_id ASC, chunk_index ASC"
                ),
                {"sid": sid},
            ).all()

        scored: list[tuple[int, int, dict]] = []
        matched_docs: set[str] = set()
        for idx, cr in enumerate(chunk_rows):
            doc = docs.get(cr.doc_id)
            if doc is None:
                continue
            hay = f"{doc.title}\n{doc.rel_path}\n{cr.heading}\n{cr.chunk_text}".lower()
            score = 0
            for t in terms:
                tl = t.lower()
                if tl in (cr.chunk_text or "").lower():
                    score += 6
                if tl in (cr.heading or "").lower():
                    score += 4
                if tl in (doc.title or "").lower() or tl in (doc.rel_path or "").lower():
                    score += 3
                elif tl in hay:
                    score += 1
            if score <= 0:
                continue
            matched_docs.add(doc.id)
            rel_p = doc.rel_path or doc.title
            heading = cr.heading or "正文"
            scored.append(
                (
                    score,
                    -idx,
                    {
                        "doc_id": doc.id,
                        "rel_path": rel_p,
                        "title": doc.title,
                        "heading": heading,
                        "snippet": (cr.chunk_text or "")[:800],
                        "citation": f"[出处：《{doc.title}》（{rel_p}）· {heading}]",
                    },
                )
            )

        for doc in docs.values():
            if doc.id in matched_docs:
                continue
            hay = f"{doc.title}\n{doc.rel_path}\n{doc.content_text}".lower()
            score = sum(5 for t in terms if t.lower() in hay)
            if score > 0:
                rel_p = doc.rel_path or doc.title
                scored.append(
                    (
                        score,
                        0,
                        {
                            "doc_id": doc.id,
                            "rel_path": rel_p,
                            "title": doc.title,
                            "heading": "文档摘要",
                            "snippet": _extract_snippet(doc.content_text or doc.title, terms, max_len=500),
                            "citation": f"[出处：《{doc.title}》（{rel_p}）]",
                        },
                    )
                )

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item for _, _, item in scored[:lim]]

    def read_personal_doc(
        self,
        username: str,
        *,
        doc_id: str = "",
        rel_path: str = "",
    ) -> dict | None:
        """按 doc_id 或 rel_path 读取调用者本人个人资料库中的文档全文（严格禁止跨人读取）。"""
        self.ensure()
        sid = personal_space_id(username)
        clean_id = str(doc_id or "").strip()
        clean_rel = str(rel_path or "").strip()

        norm_rel = ""
        if clean_rel:
            norm_rel = normalize_personal_rel_path(clean_rel)
        elif clean_id and not clean_id.startswith("pdoc-"):
            try:
                norm_rel = normalize_personal_rel_path(clean_id)
            except ValueError:
                norm_rel = ""

        with self.engine.connect() as conn:
            row = None
            if clean_id:
                row = conn.execute(
                    text(
                        "SELECT id, rel_path, title, ext, size_bytes, updated_at, content_text"
                        " FROM library_docs"
                        " WHERE id = :id AND space_id = :sid"
                        " AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                    ),
                    {"id": clean_id, "sid": sid},
                ).first()
            if row is None and norm_rel:
                row = conn.execute(
                    text(
                        "SELECT id, rel_path, title, ext, size_bytes, updated_at, content_text"
                        " FROM library_docs"
                        " WHERE space_id = :sid AND rel_path = :rp"
                        " AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                    ),
                    {"sid": sid, "rp": norm_rel},
                ).first()
        if not row:
            return None
        return {
            "doc_id": row.id,
            "rel_path": row.rel_path or row.title,
            "title": row.title,
            "ext": row.ext or "",
            "size_bytes": int(row.size_bytes or 0),
            "updated_at": row.updated_at or "",
            "content_text": row.content_text or "",
        }


# ---- 平台 MCP 个人资料库工具集定义 ----

LIBRARY_MCP_TOOLS = [
    {
        "name": "library_search_chunks",
        "description": "在当前员工本人的个人资料库中按关键词执行分块全文检索，返回包含 rel_path、title 与原文 snippet 的命中段落。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词或问题短语"},
                "path_prefix": {
                    "type": "string",
                    "description": "可选限定检索的文件夹相对路径前缀（如 通用助手 或 2026电网迎峰度冬）",
                },
                "limit": {"type": "integer", "description": "返回最大分块条数（默认 8）"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "library_read_document",
        "description": "按 doc_id 或 rel_path 读取当前员工个人资料库中某篇文档的完整正文内容与元信息。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string", "description": "检索结果返回的文档 ID（与 rel_path 二选一即可）"},
                "rel_path": {"type": "string", "description": "个人资料库内的相对路径（如 通用助手/通知.docx）"},
            },
        },
    },
]


def handle_library_mcp_call(
    library: LibraryStore,
    audit,
    username: str,
    tool_name: str,
    arguments: dict,
) -> dict:
    """执行个人资料库 MCP 工具调用，严格按实例令牌属主本人空间隔离（即使管理员亦不跨人读取）。"""
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if tool_name == "library_search_chunks":
            q = str(args.get("query") or "").strip()
            if not q:
                return {"content": [{"type": "text", "text": "错误：query 检索词不能为空"}], "isError": True}
            prefix = str(args.get("path_prefix") or "").strip()
            hits = library.search_chunks(
                username,
                q,
                limit=int(args.get("limit") or 8),
                path_prefix=prefix,
            )
            audit.record(username, "library_search", q[:200], {"hits": len(hits), "path_prefix": prefix})
            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps({"query": q, "hits": hits}, ensure_ascii=False, indent=2),
                    }
                ],
                "isError": False,
            }

        if tool_name == "library_read_document":
            doc_id = str(args.get("doc_id") or "").strip()
            rel_path = str(args.get("rel_path") or "").strip()
            if not doc_id and not rel_path:
                return {
                    "content": [{"type": "text", "text": "错误：请提供 doc_id 或 rel_path"}],
                    "isError": True,
                }
            doc = library.read_personal_doc(username, doc_id=doc_id, rel_path=rel_path)
            if not doc:
                target_label = rel_path or doc_id
                return {
                    "content": [{"type": "text", "text": f"未在本人个人资料库中找到文档: {target_label}"}],
                    "isError": True,
                }
            audit.record(
                username,
                "library_read",
                doc["rel_path"],
                {"doc_id": doc["doc_id"], "size_bytes": doc["size_bytes"]},
            )
            payload = {
                "doc_id": doc["doc_id"],
                "rel_path": doc["rel_path"],
                "title": doc["title"],
                "ext": doc["ext"],
                "size_bytes": doc["size_bytes"],
                "updated_at": doc["updated_at"],
                "content_markdown": doc["content_text"],
            }
            return {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                "isError": False,
            }
    except ValueError as exc:
        return {"content": [{"type": "text", "text": f"参数错误：{exc}"}], "isError": True}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"个人资料库工具调用异常：{exc}"}], "isError": True}
    return {"content": [{"type": "text", "text": f"未知工具：{tool_name}"}], "isError": True}


def register_library_routes(
    app,
    prefix: str,
    *,
    library: LibraryStore,
    audit,
    identify,
    **_unused,
):
    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _caller(request: Request):
        name, source = identify(request)
        if not name or source not in ("instance", "browser"):
            return None, _err(401, "login required")
        return name, None

    async def post_personal_sync(request: Request):
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        raw_items = body.get("items")
        if raw_items is None:
            raw_items = []
        prune_missing = bool(body.get("prune_missing", False))
        try:
            res = await asyncio.to_thread(
                library.sync_personal_items,
                name,
                raw_items,
                prune_missing=prune_missing,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        await asyncio.to_thread(
            audit.record,
            name,
            "library_sync",
            f"personal:{name}",
            {
                "synced": res["synced"],
                "skipped": res.get("skipped", 0),
                "pruned": res["pruned"],
                "prune_missing": prune_missing,
            },
        )
        return {"ok": True, "synced": res["synced"], "pruned": res["pruned"]}

    def get_personal_search(request: Request):
        name, err = _caller(request)
        if err:
            return err
        q = (request.query_params.get("q") or "").strip()
        try:
            limit = int(request.query_params.get("limit", "20") or 20)
        except ValueError:
            limit = 20
        items = library.search_personal(name, q, limit=limit)
        if q:
            audit.record(name, "library_search", q[:200], {"hits": len(items)})
        return {"items": items}

    app.add_api_route(prefix + "/api/library/personal/sync", post_personal_sync, methods=["POST"])
    app.add_api_route(prefix + "/api/library/personal/search", get_personal_search, methods=["GET"])
