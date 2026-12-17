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
import logging
import os
import re
import threading
import urllib.request

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from app.foundation import now_iso
from app.kb_bridge import (
    SgccKbClient,
    UserKbTokenStore,
    get_enabled_public_spaces_for_user,
    list_merged_kb_spaces_for_user,
    load_collab_kb_settings,
    rrf_fuse_hits,
    save_collab_kb_settings,
    search_merged_kb_for_user,
)
from app.library_indexer import (
    LibraryNightScheduler,
    compute_content_hash,
    extract_sections_and_chunks,
    folder_path_of,
)

logger = logging.getLogger("dsh.platform.library")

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


HIDDEN_DATABASE_SUFFIXES: tuple[str, ...] = (
    ".db",
    ".sqlite",
    ".sqlite3",
    ".db-wal",
    ".db-shm",
    ".db-journal",
    ".sqlite-wal",
    ".sqlite-shm",
    ".sqlite-journal",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".sqlite3-journal",
)


def is_hidden_database_file(path_or_title: str) -> bool:
    """判断是否为无法在线预览/全文检索的二进制 SQLite 数据库及 WAL 伴生文件。"""
    low = str(path_or_title or "").strip().lower()
    if not low:
        return False
    return low.endswith(HIDDEN_DATABASE_SUFFIXES)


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
    """个人与受控共享资料库三层索引与双模检索存储（personal:<username> + shared:<share_id>）。"""

    def __init__(
        self,
        engine,
        *,
        doc_service_resolver=None,
        shared_spaces_resolver=None,
        night_scheduler: LibraryNightScheduler | None = None,
    ):
        self.engine = engine
        self._ensured = False
        self._doc_service_resolver = doc_service_resolver
        self._shared_spaces_resolver = shared_spaces_resolver
        self.night_scheduler = night_scheduler or LibraryNightScheduler(engine)
        self._b64_hashes: dict[tuple[str, str], str] = {}
        self._b64_hashes_lock = threading.Lock()

    def set_shared_spaces_resolver(self, resolver) -> None:
        self._shared_spaces_resolver = resolver

    def _accessible_spaces(self, username: str, scope: str = "all") -> tuple[list[str], dict[str, dict]]:
        """返回调用者实时有权访问的 space_id 列表及元信息（个人 + 实时校验的共享空间）。"""
        sc = str(scope or "all").strip().lower()
        personal_sid = personal_space_id(username)
        space_meta: dict[str, dict] = {}
        space_ids: list[str] = []
        if sc in ("all", "personal"):
            space_ids.append(personal_sid)
            space_meta[personal_sid] = {"scope": "personal", "title": "我的资料", "role": "owner"}
        if sc in ("all", "shared") and callable(self._shared_spaces_resolver):
            try:
                for sh in self._shared_spaces_resolver(username) or []:
                    sid = str(sh.get("space_id") or "").strip()
                    if sid and sid not in space_meta:
                        space_ids.append(sid)
                        space_meta[sid] = {
                            "scope": "shared",
                            "share_id": sh.get("share_id", ""),
                            "title": sh.get("title", ""),
                            "role": sh.get("role", "viewer"),
                            "owner_username": sh.get("owner_username", ""),
                        }
            except Exception:
                pass
        return space_ids, space_meta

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
                    " chunk_text TEXT NOT NULL DEFAULT '',"
                    " section_id TEXT NOT NULL DEFAULT '',"
                    " section_path TEXT NOT NULL DEFAULT '',"
                    " start_char INTEGER NOT NULL DEFAULT 0,"
                    " end_char INTEGER NOT NULL DEFAULT 0)"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_folder_index ("
                    " space_id TEXT NOT NULL,"
                    " folder_path TEXT NOT NULL,"
                    " doc_count INTEGER NOT NULL DEFAULT 0,"
                    " summary TEXT NOT NULL DEFAULT '',"
                    " keywords_json TEXT NOT NULL DEFAULT '[]',"
                    " source_hash TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " PRIMARY KEY (space_id, folder_path))"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_doc_index ("
                    " doc_id TEXT PRIMARY KEY,"
                    " space_id TEXT NOT NULL DEFAULT '',"
                    " rel_path TEXT NOT NULL DEFAULT '',"
                    " folder_path TEXT NOT NULL DEFAULT '',"
                    " content_hash TEXT NOT NULL DEFAULT '',"
                    " index_status TEXT NOT NULL DEFAULT 'pending',"
                    " index_error TEXT NOT NULL DEFAULT '',"
                    " summary TEXT NOT NULL DEFAULT '',"
                    " keywords_json TEXT NOT NULL DEFAULT '[]',"
                    " outline_json TEXT NOT NULL DEFAULT '[]',"
                    " kb_synced_hash TEXT NOT NULL DEFAULT '',"
                    " indexed_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '')"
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
        chunk_cols = {c["name"] for c in inspect(self.engine).get_columns("library_doc_chunks")}
        for col_name, col_ddl in (
            ("section_id", "TEXT NOT NULL DEFAULT ''"),
            ("section_path", "TEXT NOT NULL DEFAULT ''"),
            ("start_char", "INTEGER NOT NULL DEFAULT 0"),
            ("end_char", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col_name not in chunk_cols:
                with self.engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE library_doc_chunks ADD COLUMN {col_name} {col_ddl}"))
        self._ensured = True

    def _reindex_doc_conn(
        self,
        conn,
        doc_id: str,
        space_id: str,
        rel_path: str,
        content_text: str,
        *,
        now_ts: str,
    ) -> tuple[list[dict], list[dict], str]:
        conn.execute(
            text("DELETE FROM library_doc_chunks WHERE doc_id = :did AND space_id = :sid"),
            {"did": doc_id, "sid": space_id},
        )
        outline, chunks = extract_sections_and_chunks(content_text)
        for ch in chunks:
            conn.execute(
                text(
                    "INSERT INTO library_doc_chunks"
                    " (doc_id, space_id, chunk_index, heading, chunk_text,"
                    "  section_id, section_path, start_char, end_char)"
                    " VALUES (:did, :sid, :idx, :hd, :txt, :secid, :secp, :sc, :ec)"
                ),
                {
                    "did": doc_id,
                    "sid": space_id,
                    "idx": ch["chunk_index"],
                    "hd": ch["heading"][:160],
                    "txt": ch["chunk_text"],
                    "secid": ch["section_id"],
                    "secp": ch["section_path"],
                    "sc": ch["start_char"],
                    "ec": ch["end_char"],
                },
            )
        c_hash = compute_content_hash(content_text)
        fp = folder_path_of(rel_path)
        prev_idx = conn.execute(
            text("SELECT content_hash, index_status FROM library_doc_index WHERE doc_id = :did"),
            {"did": doc_id},
        ).first()
        outline_str = json.dumps(outline, ensure_ascii=False)
        initial_status = "structural_ready" if str(content_text or "").strip() else "skipped"
        if (
            prev_idx is not None
            and str(prev_idx.content_hash or "") == c_hash
            and str(prev_idx.index_status or "") in ("ready", "skipped")
        ):
            conn.execute(
                text(
                    "UPDATE library_doc_index"
                    " SET space_id = :sid, rel_path = :rp, folder_path = :fp, updated_at = :ts"
                    " WHERE doc_id = :did"
                ),
                {"sid": space_id, "rp": rel_path, "fp": fp, "ts": now_ts, "did": doc_id},
            )
        else:
            conn.execute(
                text(
                    "INSERT INTO library_doc_index ("
                    " doc_id, space_id, rel_path, folder_path, content_hash, index_status,"
                    " index_error, summary, keywords_json, outline_json, kb_synced_hash, indexed_at, updated_at"
                    ") VALUES ("
                    " :did, :sid, :rp, :fp, :ch, :ist, '', '', '[]', :out, '', '', :ts"
                    ") ON CONFLICT (doc_id) DO UPDATE SET"
                    " space_id = EXCLUDED.space_id,"
                    " rel_path = EXCLUDED.rel_path,"
                    " folder_path = EXCLUDED.folder_path,"
                    " content_hash = EXCLUDED.content_hash,"
                    " index_status = EXCLUDED.index_status,"
                    " index_error = '',"
                    " outline_json = EXCLUDED.outline_json,"
                    " updated_at = EXCLUDED.updated_at"
                ),
                {"did": doc_id, "sid": space_id, "rp": rel_path, "fp": fp, "ch": c_hash, "ist": initial_status, "out": outline_str, "ts": now_ts},
            )
        return outline, chunks, c_hash

    def _refresh_folder_counts_conn(self, conn, space_id: str, now_ts: str) -> None:
        rows = conn.execute(
            text(
                "SELECT rel_path, title FROM library_docs"
                " WHERE space_id = :sid AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
            ),
            {"sid": space_id},
        ).fetchall()
        counts: dict[str, int] = {}
        for r in rows:
            fp = folder_path_of(r.rel_path or r.title or "")
            counts[fp] = counts.get(fp, 0) + 1
            if fp:
                counts[""] = counts.get("", 0) + 1
        existing_fps = {
            str(r.folder_path or "")
            for r in conn.execute(
                text("SELECT folder_path FROM library_folder_index WHERE space_id = :sid"),
                {"sid": space_id},
            ).fetchall()
        }
        for fp, cnt in counts.items():
            conn.execute(
                text(
                    "INSERT INTO library_folder_index (space_id, folder_path, doc_count, updated_at)"
                    " VALUES (:sid, :fp, :cnt, :ts)"
                    " ON CONFLICT (space_id, folder_path) DO UPDATE SET"
                    " doc_count = EXCLUDED.doc_count, updated_at = EXCLUDED.updated_at"
                ),
                {"sid": space_id, "fp": fp, "cnt": cnt, "ts": now_ts},
            )
        for stale_fp in existing_fps - set(counts.keys()):
            conn.execute(
                text("DELETE FROM library_folder_index WHERE space_id = :sid AND folder_path = :fp"),
                {"sid": space_id, "fp": stale_fp},
            )

    def sync_personal_items(
        self,
        username: str,
        items: list[dict],
        *,
        prune_missing: bool = False,
    ) -> dict:
        """批量幂等同步本人工作空间文件元数据与三层索引至 personal:<username>。"""
        return self.sync_space_items(
            personal_space_id(username),
            items,
            actor=username,
            prune_missing=prune_missing,
        )

    def sync_space_items(
        self,
        space_id: str,
        items: list[dict],
        *,
        actor: str = "",
        prune_missing: bool = False,
    ) -> dict:
        """个人空间（personal:<user>）与共享空间（shared:<share_id>）同源同步流水线。"""
        self.ensure()
        sid = str(space_id or "").strip()
        if not sid:
            raise ValueError("space_id required")
        if not isinstance(items, list):
            raise ValueError("items 必须为数组")
        if len(items) > 5000:
            raise ValueError("单次同步文件数量超出上限（5000）")

        actor_name = str(actor or (sid.split(":", 1)[1] if ":" in sid else sid))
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
            if is_hidden_database_file(rel_path):
                continue
            if sid.startswith("personal:"):
                doc_id = personal_doc_id(sid.split(":", 1)[1], rel_path)
            else:
                digest = hashlib.sha256(f"{sid}:{rel_path}".encode("utf-8")).hexdigest()[:24]
                doc_id = f"sdoc-{digest}"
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
                        "u": actor_name,
                        "cat": now,
                        "uat": row["updated_at"],
                    },
                )
                self._reindex_doc_conn(
                    conn,
                    row["doc_id"],
                    sid,
                    row["rel_path"],
                    row["content_text"],
                    now_ts=now,
                )

            if prune_missing:
                if seen_ids:
                    id_list = sorted(seen_ids)
                    ph = ", ".join(f":keep_{i}" for i in range(len(id_list)))
                    params = {"sid": sid, **{f"keep_{i}": did for i, did in enumerate(id_list)}}
                    conn.execute(
                        text(f"DELETE FROM library_doc_chunks WHERE space_id = :sid AND doc_id NOT IN ({ph})"),
                        params,
                    )
                    conn.execute(
                        text(f"DELETE FROM library_doc_index WHERE space_id = :sid AND doc_id NOT IN ({ph})"),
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
                    conn.execute(
                        text("DELETE FROM library_doc_index WHERE space_id = :sid"),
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

            self._refresh_folder_counts_conn(conn, sid, now)

        return {
            "ok": True,
            "synced": len(deduped_items),
            "skipped": skipped,
            "pruned": pruned,
            "kb_synced": 0,
        }

    def purge_space(self, space_id: str) -> int:
        """取消共享或清理空间时实时清除本地三层索引，绝不留僵尸索引。"""
        self.ensure()
        sid = str(space_id or "").strip()
        if not sid:
            return 0
        with self.engine.begin() as conn:
            doc_ids = [
                str(r.id)
                for r in conn.execute(text("SELECT id FROM library_docs WHERE space_id = :sid"), {"sid": sid}).fetchall()
            ]
            conn.execute(text("DELETE FROM library_doc_chunks WHERE space_id = :sid"), {"sid": sid})
            conn.execute(text("DELETE FROM library_doc_index WHERE space_id = :sid"), {"sid": sid})
            conn.execute(text("DELETE FROM library_folder_index WHERE space_id = :sid"), {"sid": sid})
            conn.execute(text("DELETE FROM library_docs WHERE space_id = :sid"), {"sid": sid})
        return len(doc_ids)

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
                        " ORDER BY updated_at DESC, id ASC"
                    ),
                    {"sid": sid},
                ).all()
                out_recent: list[dict] = []
                for r in rows:
                    rp = r.rel_path or r.title or ""
                    if is_hidden_database_file(rp) or is_hidden_database_file(r.title or ""):
                        continue
                    out_recent.append(
                        {
                            "doc_id": r.id,
                            "rel_path": rp,
                            "title": r.title,
                            "snippet": _extract_snippet(r.content_text or "", []),
                            "ext": r.ext or "",
                            "size_bytes": int(r.size_bytes or 0),
                            "updated_at": r.updated_at or "",
                        }
                    )
                    if len(out_recent) >= lim:
                        break
                return out_recent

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
            if is_hidden_database_file(r.rel_path or "") or is_hidden_database_file(r.title or ""):
                continue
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
        scope: str = "all",
    ) -> list[dict]:
        """MCP 分块全文检索（向后兼容签名，同步覆盖本人及实时有权访问的「与我共享」文档）。"""
        self.ensure()
        space_ids, space_meta = self._accessible_spaces(username, scope=scope)
        if not space_ids:
            return []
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
        sp_ph = ", ".join(f":sp_{i}" for i in range(len(space_ids)))
        sp_params = {f"sp_{i}": s for i, s in enumerate(space_ids)}

        with self.engine.connect() as conn:
            raw_docs = conn.execute(
                text(
                    "SELECT id, space_id, rel_path, title, ext, size_bytes, updated_at, content_text"
                    " FROM library_docs"
                    f" WHERE space_id IN ({sp_ph}) AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                ),
                sp_params,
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
                    "SELECT doc_id, space_id, chunk_index, heading, chunk_text, section_id, section_path"
                    " FROM library_doc_chunks"
                    f" WHERE space_id IN ({sp_ph})"
                    " ORDER BY doc_id ASC, chunk_index ASC"
                ),
                sp_params,
            ).all()

        scored: list[tuple[int, int, dict]] = []
        matched_docs: set[str] = set()
        for idx, cr in enumerate(chunk_rows):
            doc = docs.get(cr.doc_id)
            if doc is None:
                continue
            hay = f"{doc.title}\n{doc.rel_path}\n{cr.section_path or cr.heading}\n{cr.chunk_text}".lower()
            score = 0
            for t in terms:
                tl = t.lower()
                if tl in (cr.chunk_text or "").lower():
                    score += 6
                if tl in (cr.section_path or cr.heading or "").lower():
                    score += 4
                if tl in (doc.title or "").lower() or tl in (doc.rel_path or "").lower():
                    score += 3
                elif tl in hay:
                    score += 1
            if score <= 0:
                continue
            matched_docs.add(doc.id)
            rel_p = doc.rel_path or doc.title
            sec_p = cr.section_path or cr.heading or "正文"
            s_info = space_meta.get(doc.space_id, {"scope": "personal"})
            scored.append(
                (
                    score,
                    -idx,
                    {
                        "doc_id": doc.id,
                        "space_id": doc.space_id,
                        "scope": s_info.get("scope", "personal"),
                        "rel_path": rel_p,
                        "title": doc.title,
                        "section_id": cr.section_id or "",
                        "section_path": sec_p,
                        "heading": cr.heading or "正文",
                        "chunk_index": int(cr.chunk_index or 0),
                        "snippet": (cr.chunk_text or "")[:800],
                        "citation": f"[出处：《{doc.title}》（{rel_p}）· {sec_p}]",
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
                s_info = space_meta.get(doc.space_id, {"scope": "personal"})
                scored.append(
                    (
                        score,
                        0,
                        {
                            "doc_id": doc.id,
                            "space_id": doc.space_id,
                            "scope": s_info.get("scope", "personal"),
                            "rel_path": rel_p,
                            "title": doc.title,
                            "section_id": "",
                            "section_path": "文档摘要",
                            "heading": "文档摘要",
                            "chunk_index": 0,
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
        """按 doc_id 或 rel_path 读取调用者本人及实时有权共享空间中的文档全文（严禁越权读取）。"""
        self.ensure()
        space_ids, _ = self._accessible_spaces(username, scope="all")
        if not space_ids:
            return None
        clean_id = str(doc_id or "").strip()
        clean_rel = str(rel_path or "").strip()

        norm_rel = ""
        if clean_rel:
            norm_rel = normalize_personal_rel_path(clean_rel)
        elif clean_id and not clean_id.startswith(("pdoc-", "sdoc-")):
            try:
                norm_rel = normalize_personal_rel_path(clean_id)
            except ValueError:
                norm_rel = ""

        sp_ph = ", ".join(f":sp_{i}" for i in range(len(space_ids)))
        sp_params = {f"sp_{i}": s for i, s in enumerate(space_ids)}

        with self.engine.connect() as conn:
            row = None
            if clean_id:
                row = conn.execute(
                    text(
                        "SELECT id, space_id, rel_path, title, ext, size_bytes, updated_at, content_text"
                        " FROM library_docs"
                        f" WHERE id = :id AND space_id IN ({sp_ph})"
                        " AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                    ),
                    {"id": clean_id, **sp_params},
                ).first()
            if row is None and norm_rel:
                row = conn.execute(
                    text(
                        "SELECT id, space_id, rel_path, title, ext, size_bytes, updated_at, content_text"
                        " FROM library_docs"
                        f" WHERE space_id IN ({sp_ph}) AND rel_path = :rp"
                        " AND COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0"
                    ),
                    {"rp": norm_rel, **sp_params},
                ).first()
        if not row:
            return None
        return {
            "doc_id": row.id,
            "space_id": row.space_id,
            "rel_path": row.rel_path or row.title,
            "title": row.title,
            "ext": row.ext or "",
            "size_bytes": int(row.size_bytes or 0),
            "updated_at": row.updated_at or "",
            "content_text": row.content_text or "",
        }

    def browse_index(
        self,
        username: str,
        *,
        path_prefix: str = "",
        scope: str = "all",
        include_outline: bool = True,
    ) -> dict:
        """L0 目录导览 + L1 文档大纲卡片 + 已开放公司公共知识空间清单（毫秒级「先看地图」）。"""
        self.ensure()
        space_ids, space_meta = self._accessible_spaces(username, scope=scope)
        pref = str(path_prefix or "").strip().strip("/")
        folders_out: list[dict] = []
        docs_out: list[dict] = []

        if space_ids:
            sp_ph = ", ".join(f":sp_{i}" for i in range(len(space_ids)))
            sp_params = {f"sp_{i}": s for i, s in enumerate(space_ids)}
            with self.engine.connect() as conn:
                f_rows = conn.execute(
                    text(
                        "SELECT space_id, folder_path, doc_count, summary, keywords_json, updated_at"
                        " FROM library_folder_index"
                        f" WHERE space_id IN ({sp_ph})"
                        " ORDER BY space_id ASC, folder_path ASC"
                    ),
                    sp_params,
                ).fetchall()
                d_rows = conn.execute(
                    text(
                        "SELECT d.id, d.space_id, d.rel_path, d.title, d.ext, d.size_bytes, d.updated_at,"
                        " idx.index_status, idx.index_error, idx.summary, idx.keywords_json, idx.outline_json, idx.indexed_at"
                        " FROM library_docs d"
                        " LEFT JOIN library_doc_index idx ON idx.doc_id = d.id"
                        f" WHERE d.space_id IN ({sp_ph})"
                        "   AND COALESCE(d.is_folder, 0) = 0 AND COALESCE(d.is_deleted, 0) = 0"
                        " ORDER BY d.updated_at DESC"
                    ),
                    sp_params,
                ).fetchall()

            for fr in f_rows:
                fp = str(fr.folder_path or "")
                if pref and fp and not (fp == pref or fp.startswith(pref + "/")):
                    continue
                kws = []
                try:
                    kws = json.loads(fr.keywords_json or "[]")
                except Exception:
                    pass
                sm = space_meta.get(fr.space_id, {"scope": "personal", "title": ""})
                folders_out.append(
                    {
                        "space_id": fr.space_id,
                        "scope": sm.get("scope", "personal"),
                        "space_title": sm.get("title", ""),
                        "folder_path": fp or "根目录",
                        "doc_count": int(fr.doc_count or 0),
                        "summary": fr.summary or "",
                        "keywords": kws if isinstance(kws, list) else [],
                        "updated_at": fr.updated_at or "",
                    }
                )

            for dr in d_rows:
                rp = str(dr.rel_path or dr.title or "")
                if is_hidden_database_file(rp) or is_hidden_database_file(dr.title or ""):
                    continue
                if pref and not (rp == pref or rp.startswith(pref + "/")):
                    continue
                kws = []
                outline = []
                try:
                    kws = json.loads(dr.keywords_json or "[]")
                except Exception:
                    pass
                if include_outline:
                    try:
                        outline = json.loads(dr.outline_json or "[]")
                    except Exception:
                        pass
                sm = space_meta.get(dr.space_id, {"scope": "personal", "title": ""})
                card = {
                    "doc_id": dr.id,
                    "space_id": dr.space_id,
                    "scope": sm.get("scope", "personal"),
                    "space_title": sm.get("title", ""),
                    "rel_path": rp,
                    "folder_path": folder_path_of(rp),
                    "title": dr.title or rp,
                    "ext": dr.ext or "",
                    "index_status": dr.index_status or "structural_ready",
                    "index_error": dr.index_error or "",
                    "summary": dr.summary or "",
                    "keywords": kws if isinstance(kws, list) else [],
                    "indexed_at": dr.indexed_at or "",
                    "updated_at": dr.updated_at or "",
                }
                if include_outline:
                    card["outline"] = outline if isinstance(outline, list) else []
                docs_out.append(card)

        public_spaces = get_enabled_public_spaces_for_user(self.engine, username)
        return {
            "scope": scope,
            "path_prefix": pref,
            "folders": folders_out,
            "documents": docs_out,
            "public_knowledge_spaces": public_spaces,
        }

    def hybrid_search(
        self,
        username: str,
        query: str,
        *,
        path_prefix: str = "",
        doc_ids: list[str] | None = None,
        scope: str = "all",
        public_space_ids: list[str] | None = None,
        include_kb: bool = True,
        top_k: int = 10,
    ) -> dict:
        """双路精排检索：本地个人/共享词法召回 + 多令牌公司/专属 Token 知识空间（默认自动检索全部可见知识空间）。"""
        self.ensure()
        q = str(query or "").strip()
        if not q:
            return {"query": q, "mode": "empty", "hits": [], "public_hits": []}
        k_lim = max(1, min(int(top_k or 10), 30))
        space_ids, space_meta = self._accessible_spaces(username, scope=scope)

        # 1. 本地个人与共享词法召回（带实时 ACL、path_prefix 与 doc_ids 过滤，100% 留存小信本地）
        allowed_doc_filter = {str(d).strip() for d in (doc_ids or []) if str(d or "").strip()}
        lex_raw = self.search_chunks(username, q, limit=min(30, k_lim * 2), path_prefix=path_prefix, scope=scope)
        if allowed_doc_filter:
            lex_raw = [h for h in lex_raw if h.get("doc_id") in allowed_doc_filter]

        accessible_docs: dict[str, dict] = {}
        if space_ids:
            sp_ph = ", ".join(f":sp_{i}" for i in range(len(space_ids)))
            sp_params = {f"sp_{i}": s for i, s in enumerate(space_ids)}
            pref = str(path_prefix or "").strip().strip("/")
            with self.engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT d.id, d.space_id, d.rel_path, d.title, idx.summary"
                        " FROM library_docs d"
                        " LEFT JOIN library_doc_index idx ON idx.doc_id = d.id"
                        f" WHERE d.space_id IN ({sp_ph})"
                        "   AND COALESCE(d.is_folder, 0) = 0 AND COALESCE(d.is_deleted, 0) = 0"
                    ),
                    sp_params,
                ).fetchall()
            for r in rows:
                rp = str(r.rel_path or r.title or "")
                if pref and not (rp == pref or rp.startswith(pref + "/")):
                    continue
                if allowed_doc_filter and r.id not in allowed_doc_filter:
                    continue
                accessible_docs[r.id] = {
                    "doc_id": r.id,
                    "space_id": r.space_id,
                    "scope": space_meta.get(r.space_id, {}).get("scope", "personal"),
                    "rel_path": rp,
                    "title": r.title or rp,
                    "doc_summary": r.summary or "",
                }

        for h in lex_raw:
            h["retrieval_channel"] = "lexical"
            h["source_type"] = h.get("scope", "personal")
            meta_d = accessible_docs.get(h.get("doc_id", ""))
            if meta_d:
                h["doc_summary"] = meta_d["doc_summary"]

        fused = rrf_fuse_hits(lex_raw, [], top_k=k_lim)

        # 2. 双层多令牌公司/部门知识底座只读检索（未显式限定 public_space_ids 时默认检索当前用户可见全部公共+专属空间）
        cfg = load_collab_kb_settings(self.engine, mask_secret=False)
        public_hits: list[dict] = []
        kb_active = bool(cfg.get("kb_enabled") or cfg.get("kb_mock_enabled") or cfg.get("kb_base_url"))
        retrieval_mode = "sgcc_kb_hybrid" if (include_kb and kb_active) else "local_fts_fallback"
        if include_kb and kb_active and not allowed_doc_filter and not path_prefix:
            req_pub_ids = [str(x).strip() for x in (public_space_ids or []) if str(x or "").strip()]
            try:
                public_hits = search_merged_kb_for_user(
                    self.engine,
                    username,
                    q,
                    space_ids=req_pub_ids if req_pub_ids else None,
                    top_k=k_lim,
                )
            except Exception as exc:
                logger.warning("multi-token kb search failed, falling back to local FTS: %s", exc)
                retrieval_mode = "local_fts_degraded"
        elif include_kb and public_space_ids:
            req_pub_ids = [str(x).strip() for x in (public_space_ids or []) if str(x or "").strip()]
            if req_pub_ids:
                try:
                    public_hits = search_merged_kb_for_user(
                        self.engine,
                        username,
                        q,
                        space_ids=req_pub_ids,
                        top_k=k_lim,
                    )
                    retrieval_mode = "sgcc_kb_hybrid"
                except Exception as exc:
                    logger.warning("explicit space_ids kb search failed: %s", exc)
                    retrieval_mode = "local_fts_degraded"

        return {
            "query": q,
            "mode": retrieval_mode,
            "hits": fused,
            "public_hits": public_hits[:k_lim],
        }

    def read_section(self, username: str, *, doc_id: str, section_id: str) -> dict | None:
        """按 doc_id + section_id 精准读取命中章节完整正文（严格实时 ACL 隔离，避免整篇倒灌）。"""
        self.ensure()
        doc = self.read_personal_doc(username, doc_id=doc_id)
        if not doc:
            return None
        sid_target = str(section_id or "").strip()
        if not sid_target:
            return None

        with self.engine.connect() as conn:
            idx_row = conn.execute(
                text("SELECT summary, outline_json FROM library_doc_index WHERE doc_id = :did"),
                {"did": doc["doc_id"]},
            ).first()
            ch_rows = conn.execute(
                text(
                    "SELECT section_path, chunk_text, start_char, end_char"
                    " FROM library_doc_chunks"
                    " WHERE doc_id = :did AND section_id = :secid"
                    " ORDER BY chunk_index ASC"
                ),
                {"did": doc["doc_id"], "secid": sid_target},
            ).fetchall()

        outline = []
        if idx_row and idx_row.outline_json:
            try:
                outline = json.loads(idx_row.outline_json)
            except Exception:
                outline = []

        matched_sec = next((s for s in outline if isinstance(s, dict) and s.get("section_id") == sid_target), None)
        content_full = doc["content_text"] or ""
        section_content = ""
        section_path = ""

        if matched_sec is not None:
            sc = max(0, int(matched_sec.get("start_char") or 0))
            ec = min(len(content_full), int(matched_sec.get("end_char") or len(content_full)))
            section_content = content_full[sc:ec].strip()
            section_path = str(matched_sec.get("section_path") or matched_sec.get("title") or sid_target)
        elif ch_rows:
            section_content = "\n\n".join(str(r.chunk_text or "") for r in ch_rows).strip()
            section_path = str(ch_rows[0].section_path or sid_target)
        else:
            return None

        return {
            "doc_id": doc["doc_id"],
            "rel_path": doc["rel_path"],
            "title": doc["title"],
            "section_id": sid_target,
            "section_path": section_path,
            "section_content": section_content,
            "doc_summary": (idx_row.summary if idx_row else "") or "",
            "outline": outline,
            "citation": f"[出处：《{doc['title']}》（{doc['rel_path']}）· {section_path}]",
        }

    def get_user_index_status(self, username: str) -> list[dict]:
        """返回调用者个人与授权共享文档的索引状态列表（供资料库界面状态圆点与手动刷新使用）。"""
        self.ensure()
        space_ids, _ = self._accessible_spaces(username, scope="all")
        if not space_ids:
            return []
        sp_ph = ", ".join(f":sp_{i}" for i in range(len(space_ids)))
        sp_params = {f"sp_{i}": s for i, s in enumerate(space_ids)}
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT d.id, d.space_id, d.rel_path, d.title,"
                    " COALESCE(idx.index_status, 'structural_ready') AS index_status,"
                    " COALESCE(idx.index_error, '') AS index_error,"
                    " COALESCE(idx.summary, '') AS summary,"
                    " COALESCE(idx.indexed_at, '') AS indexed_at"
                    " FROM library_docs d"
                    " LEFT JOIN library_doc_index idx ON idx.doc_id = d.id"
                    f" WHERE d.space_id IN ({sp_ph})"
                    "   AND COALESCE(d.is_folder, 0) = 0 AND COALESCE(d.is_deleted, 0) = 0"
                ),
                sp_params,
            ).fetchall()
        return [
            {
                "doc_id": r.id,
                "space_id": r.space_id,
                "rel_path": r.rel_path or r.title,
                "title": r.title,
                "index_status": r.index_status,
                "index_error": r.index_error,
                "has_summary": bool(r.summary),
                "indexed_at": r.indexed_at,
            }
            for r in rows
        ]

    def get_user_doc_index_detail(
        self,
        username: str,
        *,
        rel_path: str = "",
        doc_id: str = "",
    ) -> dict | None:
        """读取单篇文档的 L0/L1/L2 三层树状索引完整详情（供资料库前端透明查看摘要、章节大纲树与切片正文）。"""
        self.ensure()
        doc = self.read_personal_doc(username, doc_id=doc_id, rel_path=rel_path)
        if not doc:
            return None

        did = doc["doc_id"]
        sid = doc.get("space_id") or personal_space_id(username)
        rp = str(doc.get("rel_path") or doc.get("title") or "").strip()
        fp = folder_path_of(rp)
        content_full = str(doc.get("content_text") or "")

        with self.engine.connect() as conn:
            idx_row = conn.execute(
                text(
                    "SELECT index_status, index_error, summary, keywords_json, outline_json, indexed_at, updated_at"
                    " FROM library_doc_index WHERE doc_id = :did"
                ),
                {"did": did},
            ).first()
            folder_row = conn.execute(
                text(
                    "SELECT summary, keywords_json, doc_count, updated_at"
                    " FROM library_folder_index WHERE space_id = :sid AND folder_path = :fp"
                ),
                {"sid": sid, "fp": fp},
            ).first()
            ch_rows = conn.execute(
                text(
                    "SELECT chunk_index, section_id, section_path, chunk_text, start_char, end_char"
                    " FROM library_doc_chunks WHERE doc_id = :did ORDER BY chunk_index ASC"
                ),
                {"did": did},
            ).fetchall()

        outline: list[dict] = []
        keywords: list[str] = []
        if idx_row and idx_row.outline_json:
            try:
                parsed_out = json.loads(idx_row.outline_json)
                if isinstance(parsed_out, list):
                    outline = parsed_out
            except Exception:
                outline = []
        if idx_row and idx_row.keywords_json:
            try:
                parsed_kw = json.loads(idx_row.keywords_json)
                if isinstance(parsed_kw, list):
                    keywords = [str(x).strip() for x in parsed_kw if str(x or "").strip()]
            except Exception:
                keywords = []

        live_chunks: list[dict] = []
        if ch_rows:
            for r in ch_rows:
                live_chunks.append(
                    {
                        "chunk_index": int(r.chunk_index or 0),
                        "section_id": str(r.section_id or ""),
                        "section_path": str(r.section_path or "正文"),
                        "chunk_text": str(r.chunk_text or ""),
                        "start_char": int(r.start_char or 0),
                        "end_char": int(r.end_char or 0),
                    }
                )

        if (not outline or not live_chunks) and content_full.strip():
            computed_outline, computed_chunks = extract_sections_and_chunks(content_full)
            if not outline:
                outline = [
                    {
                        "section_id": s.get("section_id", ""),
                        "level": int(s.get("level") or 1),
                        "title": s.get("title", ""),
                        "section_path": s.get("section_path", ""),
                        "start_char": int(s.get("start_char") or 0),
                        "end_char": int(s.get("end_char") or 0),
                        "brief": s.get("brief", ""),
                    }
                    for s in computed_outline
                ]
            if not live_chunks:
                live_chunks = [
                    {
                        "chunk_index": idx,
                        "section_id": c.get("section_id", ""),
                        "section_path": c.get("section_path", "正文"),
                        "chunk_text": c.get("chunk_text", c.get("text", "")),
                        "start_char": int(c.get("start_char") or 0),
                        "end_char": int(c.get("end_char") or 0),
                    }
                    for idx, c in enumerate(computed_chunks)
                ]

        clean_outline = [
            {
                "section_id": str(s.get("section_id") or ""),
                "level": int(s.get("level") or 1),
                "title": str(s.get("title") or ""),
                "section_path": str(s.get("section_path") or s.get("title") or ""),
                "start_char": int(s.get("start_char") or 0),
                "end_char": int(s.get("end_char") or 0),
                "brief": str(s.get("brief") or ""),
            }
            for s in outline
            if isinstance(s, dict)
        ]

        folder_guide = None
        if folder_row and (folder_row.summary or folder_row.doc_count):
            topics = []
            if folder_row.keywords_json:
                try:
                    t_parsed = json.loads(folder_row.keywords_json)
                    if isinstance(t_parsed, list):
                        topics = [str(x).strip() for x in t_parsed if str(x or "").strip()]
                except Exception:
                    topics = []
            folder_guide = {
                "folder_path": fp or "根目录",
                "summary": str(folder_row.summary or ""),
                "topics": topics,
                "doc_count": int(folder_row.doc_count or 0),
                "updated_at": str(folder_row.updated_at or ""),
            }

        status_val = str(
            (idx_row.index_status if idx_row and idx_row.index_status else "")
            or ("structural_ready" if content_full.strip() else "skipped")
        )
        return {
            "doc_id": did,
            "space_id": sid,
            "rel_path": rp,
            "folder_path": fp,
            "title": doc.get("title") or rp,
            "ext": doc.get("ext") or "",
            "char_count": len(content_full),
            "index_status": status_val,
            "index_error": str(idx_row.index_error if idx_row else ""),
            "indexed_at": str(idx_row.indexed_at if idx_row else ""),
            "updated_at": str((idx_row.updated_at if idx_row and idx_row.updated_at else doc.get("updated_at")) or ""),
            "summary": str(idx_row.summary if idx_row else ""),
            "keywords": keywords,
            "folder_guide": folder_guide,
            "outline": clean_outline,
            "total_chunks": len(live_chunks),
            "chunks": live_chunks[:80],
        }

    def get_global_index_status(self) -> dict:
        """供 /ops 管理员观测全平台资料库分层索引队列状态与失败原因。"""
        self.ensure()
        with self.engine.connect() as conn:
            total = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM library_docs WHERE COALESCE(is_folder, 0) = 0 AND COALESCE(is_deleted, 0) = 0")
                ).scalar()
                or 0
            )
            status_rows = conn.execute(
                text("SELECT index_status, COUNT(*) AS cnt FROM library_doc_index GROUP BY index_status")
            ).fetchall()
            folder_cnt = int(conn.execute(text("SELECT COUNT(*) FROM library_folder_index")).scalar() or 0)
            failed_rows = conn.execute(
                text(
                    "SELECT doc_id, space_id, rel_path, index_error, updated_at"
                    " FROM library_doc_index WHERE index_status = 'failed'"
                    " ORDER BY updated_at DESC LIMIT 20"
                )
            ).fetchall()
        counts = {"pending": 0, "structural_ready": 0, "indexing": 0, "ready": 0, "skipped": 0, "failed": 0}
        for r in status_rows:
            st = str(r.index_status or "pending")
            counts[st] = int(r.cnt or 0)
        return {
            "total_docs": total,
            "folder_summaries": folder_cnt,
            "counts": counts,
            "recent_failures": [
                {
                    "doc_id": r.doc_id,
                    "space_id": r.space_id,
                    "rel_path": r.rel_path,
                    "error": r.index_error,
                    "updated_at": r.updated_at,
                }
                for r in failed_rows
            ],
        }


# ---- 平台 MCP 资料库工具集定义（先看地图 → 双路精排 → 按章深读 + 兼容旧工具） ----

LIBRARY_MCP_TOOLS = [
    {
        "name": "library_browse_index",
        "description": "【先看地图】毫秒级读取本人与已授权「与我共享」的 L0 文件夹业务导览、L1 文档摘要与完整章节目录树，以及已开放的公司公共知识空间清单。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path_prefix": {"type": "string", "description": "可选文件夹路径前缀（不填则返回全部目录导览）"},
                "scope": {
                    "type": "string",
                    "enum": ["all", "personal", "shared"],
                    "description": "检索范围：all（个人+共享，默认）、personal（仅个人）、shared（仅共享）",
                },
                "include_outline": {"type": "boolean", "description": "是否返回每篇文档的章节目录树（默认 true）"},
            },
        },
    },
    {
        "name": "library_hybrid_search",
        "description": "【混合召回 + 多令牌知识库精排】并行执行本人/共享资料库精确词法检索与公司公共+员工专属知识空间 ReRank 召回（默认自动检索全部可见知识空间，传入 public_space_ids 可限定指定空间，无底座平滑降级）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索问题或关键词"},
                "path_prefix": {"type": "string", "description": "可选限定个人资料库文件夹相对路径前缀"},
                "doc_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选限定在指定 doc_id 列表内检索",
                },
                "scope": {"type": "string", "enum": ["all", "personal", "shared"]},
                "public_space_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选限定检索的公司公共或专属 Token 知识空间 ID 列表（不传则自动检索全部有权访问的知识空间）",
                },
                "include_kb": {"type": "boolean", "description": "是否同时检索公司与专属知识底座（默认 true）"},
                "top_k": {"type": "integer", "description": "返回最大命中条数（默认 10）"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "library_read_section",
        "description": "【按章精准深读】按 doc_id 与 section_id 精准读取命中章节的完整正文与所属文档摘要，避免将整篇超长文档倒灌上下文。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string", "description": "文档 ID"},
                "section_id": {"type": "string", "description": "章节 ID（如 sec_2，来自 browse_index 或 hybrid_search）"},
            },
            "required": ["doc_id", "section_id"],
        },
    },
    {
        "name": "library_search_chunks",
        "description": "在本人个人资料库及已授权「与我共享」资料中按关键词执行分块全文检索，返回包含 rel_path、title、section_path 与原文 snippet 的命中段落（向后兼容）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词或问题短语"},
                "path_prefix": {
                    "type": "string",
                    "description": "可选限定检索的文件夹相对路径前缀（如 办公助手 或 2026电网迎峰度冬）",
                },
                "limit": {"type": "integer", "description": "返回最大分块条数（默认 8）"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "library_read_document",
        "description": "按 doc_id 或 rel_path 读取本人个人资料库或已授权共享文档的完整正文内容与元信息（向后兼容）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string", "description": "检索结果返回的文档 ID（与 rel_path 二选一即可）"},
                "rel_path": {"type": "string", "description": "个人资料库内的相对路径（如 办公助手/通知.docx）"},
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
    """执行资料库 MCP 工具调用，严格按调用者个人空间 + 实时授权共享空间 + 开放公共空间隔离。"""
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if tool_name == "library_browse_index":
            prefix = str(args.get("path_prefix") or "").strip()
            scope = str(args.get("scope") or "all").strip()
            include_outline = bool(args.get("include_outline", True))
            res = library.browse_index(
                username,
                path_prefix=prefix,
                scope=scope,
                include_outline=include_outline,
            )
            audit.record(
                username,
                "library_search",
                f"browse:{prefix or 'all'}",
                {"folders": len(res["folders"]), "docs": len(res["documents"]), "public_spaces": len(res["public_knowledge_spaces"])},
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                "isError": False,
            }

        if tool_name == "library_hybrid_search":
            q = str(args.get("query") or "").strip()
            if not q:
                return {"content": [{"type": "text", "text": "错误：query 检索词不能为空"}], "isError": True}
            res = library.hybrid_search(
                username,
                q,
                path_prefix=str(args.get("path_prefix") or "").strip(),
                doc_ids=args.get("doc_ids") if isinstance(args.get("doc_ids"), list) else None,
                scope=str(args.get("scope") or "all").strip(),
                public_space_ids=args.get("public_space_ids") if isinstance(args.get("public_space_ids"), list) else None,
                include_kb=bool(args.get("include_kb", True)),
                top_k=int(args.get("top_k") or 10),
            )
            audit.record(
                username,
                "library_search",
                q[:200],
                {"mode": res["mode"], "hits": len(res["hits"]), "public_hits": len(res["public_hits"])},
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                "isError": False,
            }

        if tool_name == "library_read_section":
            doc_id = str(args.get("doc_id") or "").strip()
            section_id = str(args.get("section_id") or "").strip()
            if not doc_id or not section_id:
                return {"content": [{"type": "text", "text": "错误：请同时提供 doc_id 与 section_id"}], "isError": True}
            sec = library.read_section(username, doc_id=doc_id, section_id=section_id)
            if not sec:
                return {
                    "content": [{"type": "text", "text": f"未找到有权访问的文档章节: {doc_id} / {section_id}"}],
                    "isError": True,
                }
            audit.record(username, "library_read", f"{sec['rel_path']}#{section_id}", {"doc_id": doc_id})
            return {
                "content": [{"type": "text", "text": json.dumps(sec, ensure_ascii=False, indent=2)}],
                "isError": False,
            }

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
    require_admin=None,
    **_unused,
):
    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _caller(request: Request):
        name, source = identify(request)
        if not name or source not in ("instance", "browser"):
            return None, _err(401, "login required")
        return name, None

    def _admin(request: Request):
        if callable(require_admin):
            return require_admin(request)
        name, err = _caller(request)
        if err:
            return None, err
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

    def get_library_index_status(request: Request):
        name, err = _caller(request)
        if err:
            return err
        return {"ok": True, "items": library.get_user_index_status(name)}

    def get_library_index_detail(request: Request):
        name, err = _caller(request)
        if err:
            return err
        rel_path = str(request.query_params.get("rel_path") or "").strip()
        doc_id = str(request.query_params.get("doc_id") or "").strip()
        if not rel_path and not doc_id:
            return _err(400, "缺少 rel_path 或 doc_id 参数")
        detail = library.get_user_doc_index_detail(name, rel_path=rel_path, doc_id=doc_id)
        if not detail:
            return {
                "ok": True,
                "synced": False,
                "rel_path": rel_path,
                "index_status": "pending_sync",
                "summary": "",
                "keywords": [],
                "outline": [],
                "total_chunks": 0,
                "chunks": [],
            }
        return {"ok": True, "synced": True, **detail}

    async def post_library_index_trigger(request: Request):
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        body = {}
        try:
            raw_b = await request.body()
            if raw_b:
                body = json.loads(raw_b.decode("utf-8"))
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")

        space_ids, _ = await asyncio.to_thread(library._accessible_spaces, name, "all")
        req_space = str(body.get("space_id") or "").strip()
        if req_space:
            if req_space not in space_ids:
                return _err(403, "您无权触发该资料空间的索引更新")
            target_spaces = [req_space]
        else:
            target_spaces = space_ids

        doc_ids = None
        if body.get("doc_id"):
            doc_ids = [str(body["doc_id"]).strip()]
        elif isinstance(body.get("doc_ids"), list):
            doc_ids = [str(x).strip() for x in body["doc_ids"] if str(x or "").strip()]
        folder_prefix = str(body.get("folder_path") or body.get("rel_path") or "").strip()
        force = bool(body.get("force", True))

        res = await asyncio.to_thread(
            library.night_scheduler.run_incremental_scan,
            space_ids=target_spaces,
            doc_ids=doc_ids,
            folder_prefix=folder_prefix,
            force=force,
            reason=f"user:{name}",
        )
        await asyncio.to_thread(
            audit.record,
            name,
            "library_index_trigger",
            folder_prefix or ",".join(doc_ids or []) or "all",
            {"processed": res.get("processed", 0), "succeeded": res.get("succeeded", 0), "failed": res.get("failed", 0)},
        )
        return res

    user_kb_tokens = UserKbTokenStore(library.engine)

    def _reject_inspect_write(request: Request):
        if str(request.headers.get("x-dsh-inspect-readonly") or "").strip() == "1":
            return _err(403, "管理员只读轨迹巡检模式下禁止修改专属 Token")
        return None

    def get_library_public_spaces(request: Request):
        name, err = _caller(request)
        if err:
            return err
        refresh = str(request.query_params.get("refresh") or "").strip() in ("1", "true")
        cfg = load_collab_kb_settings(library.engine, mask_secret=True)
        spaces = list_merged_kb_spaces_for_user(library.engine, name, refresh=refresh)
        return {
            "ok": True,
            "spaces": spaces,
            "kb_configured": bool(cfg.get("kb_base_url") or cfg.get("kb_mock_enabled")),
            "kb_base_configured": bool(cfg.get("kb_base_url")),
            "kb_mock_enabled": bool(cfg.get("kb_mock_enabled")),
        }

    async def post_library_kb_search(request: Request):
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        q = str(body.get("query") or "").strip()
        if not q:
            return _err(400, "请输入检索问题或关键词")
        sp_ids = body.get("space_ids") if isinstance(body.get("space_ids"), list) else None
        top_k = max(1, min(30, int(body.get("top_k") or 10)))
        hits = await asyncio.to_thread(
            search_merged_kb_for_user,
            library.engine,
            name,
            q,
            space_ids=sp_ids,
            top_k=top_k,
        )
        return {"ok": True, "query": q, "hits": hits}

    async def get_user_kb_tokens(request: Request):
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        items = await asyncio.to_thread(user_kb_tokens.list_tokens, name, include_secret=False)
        cfg = await asyncio.to_thread(load_collab_kb_settings, library.engine, mask_secret=True)
        return {
            "ok": True,
            "tokens": items,
            "kb_base_configured": bool(cfg.get("kb_base_url")),
        }

    async def post_user_kb_token(request: Request):
        ro_err = _reject_inspect_write(request)
        if ro_err:
            return ro_err
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        try:
            created = await asyncio.to_thread(
                user_kb_tokens.create_token,
                name,
                name=str(body.get("name") or ""),
                raw_token=str(body.get("token") or ""),
                enabled=bool(body.get("enabled", True)),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        await asyncio.to_thread(
            audit.record,
            name,
            "user_kb_token_create",
            created["id"],
            {"label": created["name"]},
        )
        return {"ok": True, "token": created}

    async def put_user_kb_token(token_id: str, request: Request):
        ro_err = _reject_inspect_write(request)
        if ro_err:
            return ro_err
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        try:
            updated = await asyncio.to_thread(
                user_kb_tokens.update_token,
                name,
                token_id,
                name=body.get("name") if "name" in body else None,
                raw_token=body.get("token") if "token" in body else None,
                enabled=bool(body["enabled"]) if "enabled" in body else None,
            )
        except LookupError as exc:
            return _err(404, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        await asyncio.to_thread(
            audit.record,
            name,
            "user_kb_token_update",
            token_id,
            {"label": updated["name"], "enabled": updated["enabled"]},
        )
        return {"ok": True, "token": updated}

    async def delete_user_kb_token(token_id: str, request: Request):
        ro_err = _reject_inspect_write(request)
        if ro_err:
            return ro_err
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        removed = await asyncio.to_thread(user_kb_tokens.delete_token, name, token_id)
        if not removed:
            return _err(404, "专属 Token 不存在或无权删除")
        await asyncio.to_thread(audit.record, name, "user_kb_token_delete", token_id, {})
        return {"ok": True, "id": token_id}

    async def post_user_kb_token_test(request: Request):
        ro_err = _reject_inspect_write(request)
        if ro_err:
            return ro_err
        name, err = await asyncio.to_thread(_caller, request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        cfg = await asyncio.to_thread(load_collab_kb_settings, library.engine, mask_secret=False)
        base_url = cfg["kb_base_url"]
        if not base_url:
            return _err(400, "平台管理员尚未配置公司知识服务底座 Base URL")
        raw_tok = str(body.get("token") or "").strip()
        tid = str(body.get("token_id") or "").strip()
        if (not raw_tok or raw_tok == "******") and tid:
            rows = await asyncio.to_thread(user_kb_tokens.list_tokens, name, include_secret=True)
            found = next((x for x in rows if x["id"] == tid), None)
            if not found:
                return _err(404, "专属 Token 不存在或无权测试")
            raw_tok = str(found.get("token") or "")
        if not raw_tok or raw_tok == "******":
            return _err(400, "请填写待测试的 Bearer Token")
        cli = SgccKbClient(base_url, raw_tok, timeout_sec=cfg["kb_timeout_sec"])
        res = await asyncio.to_thread(cli.test_connection)
        return res

    # ---- /ops 协同文档与知识检索策略管理接口 ----

    def get_admin_collab_kb_settings(request: Request):
        _, err = _admin(request)
        if err:
            return err
        return {"ok": True, "settings": load_collab_kb_settings(library.engine, mask_secret=True)}

    async def put_admin_collab_kb_settings(request: Request):
        actor, err = await asyncio.to_thread(_admin, request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        try:
            saved = await asyncio.to_thread(save_collab_kb_settings, library.engine, body, actor=str(actor or "admin"))
        except ValueError as exc:
            return _err(400, str(exc))
        await asyncio.to_thread(
            audit.record,
            str(actor or "admin"),
            "collab_kb_settings_update",
            "collab_kb_settings",
            {
                "kb_enabled": saved["kb_enabled"],
                "kb_mock_enabled": saved.get("kb_mock_enabled", False),
                "public_tokens": len(saved.get("kb_public_tokens") or []),
                "night_window": saved["index_night_window"],
                "llm_tier": saved["index_llm_tier"],
            },
        )
        return {"ok": True, "settings": saved}

    async def post_admin_collab_kb_test(request: Request):
        _, err = await asyncio.to_thread(_admin, request)
        if err:
            return err
        body = {}
        try:
            raw_b = await request.body()
            if raw_b:
                body = json.loads(raw_b.decode("utf-8"))
        except Exception:
            pass
        cur = await asyncio.to_thread(load_collab_kb_settings, library.engine, mask_secret=False)
        base_url = str((body or {}).get("kb_base_url") or cur["kb_base_url"] or "").strip()
        raw_tok = str((body or {}).get("kb_bearer_token") or (body or {}).get("token") or "").strip()
        tok_id = str((body or {}).get("token_id") or "").strip()
        tok = ""
        if raw_tok and raw_tok != "******":
            tok = raw_tok
        elif tok_id:
            found = next((t for t in (cur.get("kb_public_tokens") or []) if t.get("id") == tok_id), None)
            if found:
                tok = str(found.get("token") or "")
            if not tok:
                return _err(400, "请先填写待测试的 Bearer Token")
        if not tok and not tok_id:
            tok = cur["kb_bearer_token"]
        kb_id = str((body or {}).get("kb_knowledge_base_id") or cur["kb_knowledge_base_id"] or "").strip()
        if not base_url:
            if cur.get("kb_mock_enabled") or bool((body or {}).get("kb_mock_enabled")):
                return {
                    "ok": True,
                    "latency_ms": 0.5,
                    "space_count": 3,
                    "rag_count": 0,
                    "mock_only": True,
                    "spaces": list_merged_kb_spaces_for_user(library.engine, ""),
                }
            return _err(400, "请先填写公司知识服务底座 Base URL")
        cli = SgccKbClient(base_url, tok, knowledge_base_id=kb_id, timeout_sec=cur["kb_timeout_sec"])
        res = await asyncio.to_thread(cli.test_connection)
        return res

    async def get_admin_collab_kb_remote_spaces(request: Request):
        _, err = await asyncio.to_thread(_admin, request)
        if err:
            return err
        cur = await asyncio.to_thread(load_collab_kb_settings, library.engine, mask_secret=False)
        if not cur["kb_base_url"]:
            return _err(400, "请先配置公司知识服务底座 Base URL 与 Bearer Token")
        cli = SgccKbClient(cur["kb_base_url"], cur["kb_bearer_token"], timeout_sec=cur["kb_timeout_sec"])
        q_name = (request.query_params.get("name") or "").strip()
        try:
            spaces = await asyncio.to_thread(cli.list_spaces, q_name)
        except Exception as exc:
            return _err(502, f"拉取知识空间列表失败：{exc}")
        rags = []
        try:
            rags = await asyncio.to_thread(cli.list_rag_strategies, 1, 50)
        except Exception:
            pass
        return {"ok": True, "spaces": spaces, "rags": rags}

    def get_admin_library_index_status(request: Request):
        _, err = _admin(request)
        if err:
            return err
        return {"ok": True, **library.get_global_index_status()}

    async def post_admin_library_index_scan(request: Request):
        actor, err = await asyncio.to_thread(_admin, request)
        if err:
            return err
        body = {}
        try:
            raw_b = await request.body()
            if raw_b:
                body = json.loads(raw_b.decode("utf-8"))
        except Exception:
            pass
        force = bool((body or {}).get("force", False))
        res = await asyncio.to_thread(
            library.night_scheduler.run_incremental_scan,
            force=force,
            reason=f"admin:{actor}",
        )
        await asyncio.to_thread(
            audit.record,
            str(actor or "admin"),
            "library_index_scan",
            "all",
            {"processed": res.get("processed", 0), "succeeded": res.get("succeeded", 0), "failed": res.get("failed", 0)},
        )
        return res

    app.add_api_route(prefix + "/api/library/personal/sync", post_personal_sync, methods=["POST"])
    app.add_api_route(prefix + "/api/library/personal/search", get_personal_search, methods=["GET"])
    app.add_api_route(prefix + "/api/library/index/status", get_library_index_status, methods=["GET"])
    app.add_api_route(prefix + "/api/library/index/detail", get_library_index_detail, methods=["GET"])
    app.add_api_route(prefix + "/api/library/index/trigger", post_library_index_trigger, methods=["POST"])
    app.add_api_route(prefix + "/api/library/public-spaces", get_library_public_spaces, methods=["GET"])
    app.add_api_route(prefix + "/api/library/kb/spaces", get_library_public_spaces, methods=["GET"])
    app.add_api_route(prefix + "/api/library/kb/search", post_library_kb_search, methods=["POST"])
    app.add_api_route(prefix + "/api/library/kb/tokens", get_user_kb_tokens, methods=["GET"])
    app.add_api_route(prefix + "/api/library/kb/tokens", post_user_kb_token, methods=["POST"])
    app.add_api_route(prefix + "/api/library/kb/tokens/test", post_user_kb_token_test, methods=["POST"])
    app.add_api_route(prefix + "/api/library/kb/tokens/{token_id}", put_user_kb_token, methods=["PUT"])
    app.add_api_route(prefix + "/api/library/kb/tokens/{token_id}", delete_user_kb_token, methods=["DELETE"])

    app.add_api_route(prefix + "/api/admin/collab-kb/settings", get_admin_collab_kb_settings, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/collab-kb/settings", put_admin_collab_kb_settings, methods=["PUT"])
    app.add_api_route(prefix + "/api/admin/collab-kb/test", post_admin_collab_kb_test, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/collab-kb/remote-spaces", get_admin_collab_kb_remote_spaces, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/collab-kb/index-status", get_admin_library_index_status, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/collab-kb/index-scan", post_admin_library_index_scan, methods=["POST"])
