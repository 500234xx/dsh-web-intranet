"""无状态公共离线文档处理服务（doc-service）。

优先复用成熟开源能力：
- LibreOffice Headless（soffice）：旧版 .doc/.xls/.ppt 与现代 Office 高保真版式互转及转 PDF
- PyMuPDF（fitz）/ pdfplumber / poppler：PDF 逐页高清 PNG 光栅化与跨页表格/文本精确抽取
- python-docx / openpyxl / xlrd / python-pptx：结构化 Markdown 与表格 JSON 提取
- 7-Zip（含 RAR4/RAR5 解码器）：.rar / .7z / .zip 统一列表探测与防炸弹流式限额提取

安全与隔离不变式：
- 全程以非 root 用户运行，零持久卷，每次请求使用独立临时目录并在 finally 块无条件销毁（零业务文件留存）；
- asyncio.Semaphore 并发护栏防并发挤爆内存，独立进程组超时强杀（os.killpg）；
- 损坏、加密或超限文件严格 Fail-Loud 返回明确 HTTP 4xx/5xx JSON 错误，严禁静默返回假正文。
"""

from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
from contextlib import asynccontextmanager
import csv
import hashlib
import hmac
import html as _html
import io
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.parse
import zipfile

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response

RUNTIME_DIR = Path(os.environ.get("DSH_DOC_RUNTIME_DIR", "/opt/dsh-runtime"))
MAX_CONCURRENCY = max(1, int(os.environ.get("DSH_DOC_MAX_CONCURRENCY", "4")))
MAX_FILE_MB = max(1, int(os.environ.get("DSH_DOC_MAX_FILE_MB", "100")))
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_EXTRACT_BYTES = max(1024 * 1024, int(os.environ.get("DSH_DOC_MAX_EXTRACT_BYTES", str(200 * 1024 * 1024))))
CMD_TIMEOUT_SEC = max(10, int(os.environ.get("DSH_DOC_TIMEOUT_SEC", "90")))
QUEUE_TIMEOUT_SEC = max(0.05, float(os.environ.get("DSH_DOC_QUEUE_TIMEOUT_SEC", "60") or 60))
CACHE_MAX_ENTRIES = max(0, int(os.environ.get("DSH_DOC_CACHE_MAX_ENTRIES", "64") or 64))
CACHE_MAX_BYTES = max(1024 * 1024, int(os.environ.get("DSH_DOC_CACHE_MAX_BYTES", str(256 * 1024 * 1024))))
CACHE_MAX_ITEM_BYTES = max(1024 * 1024, int(os.environ.get("DSH_DOC_CACHE_MAX_ITEM_BYTES", str(32 * 1024 * 1024))))
TMP_ORPHAN_AGE_SEC = max(60.0, float(os.environ.get("DSH_DOC_TMP_MAX_AGE_SEC", "3600") or 3600))
MAX_RENDER_PAGES = max(1, int(os.environ.get("DSH_DOC_MAX_RENDER_PAGES", "60") or 60))


def _resolve_java_xmx() -> str:
    raw = (os.environ.get("DSH_DOC_JAVA_XMX") or "1536m").strip()
    if re.fullmatch(r"\d+[kKmMgG]", raw):
        return raw
    return "1536m"


JAVA_XMX = _resolve_java_xmx()

_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENCY)
_INFLIGHT = 0
_OPTIONAL_FILE = File(default=None)
_CACHE_LOCK = threading.Lock()
_FONT_HOME_LOCK = threading.Lock()
_RESULT_CACHE: OrderedDict[tuple, tuple[object, int]] = OrderedDict()
_CACHE_TOTAL_BYTES = 0


def _effective_max_render_pages() -> int:
    raw = os.environ.get("DSH_DOC_MAX_RENDER_PAGES")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(1, int(str(raw).strip()))
        except ValueError:
            return MAX_RENDER_PAGES
    return MAX_RENDER_PAGES


def _parse_int_param(raw, default: int, name: str) -> int:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return default
    if isinstance(raw, bool):
        raise ValueError(f"参数 {name} 必须为有效整数")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"参数 {name} 必须为有效整数") from exc


def _check_render_page_cap(selected: list[int], total_pages: int) -> None:
    cap = _effective_max_render_pages()
    if len(selected) > cap:
        raise ValueError(
            f"单次最多渲染 {cap} 页（当前请求 {len(selected)} 页 / 共 {total_pages} 页），"
            f"请通过 pages 参数分段指定页码（如 1-{cap}）"
        )


def _effective_cache_max_entries() -> int:
    raw = os.environ.get("DSH_DOC_CACHE_MAX_ENTRIES")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0, int(str(raw).strip()))
        except ValueError:
            return CACHE_MAX_ENTRIES
    return CACHE_MAX_ENTRIES


def _effective_queue_timeout_sec() -> float:
    raw = os.environ.get("DSH_DOC_QUEUE_TIMEOUT_SEC")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0.05, float(str(raw).strip()))
        except ValueError:
            return QUEUE_TIMEOUT_SEC
    return QUEUE_TIMEOUT_SEC


def _cache_get(key: tuple):
    max_entries = _effective_cache_max_entries()
    if max_entries <= 0:
        return None
    with _CACHE_LOCK:
        entry = _RESULT_CACHE.get(key)
        if entry is None:
            return None
        _RESULT_CACHE.move_to_end(key)
        return entry[0]


def _cache_put(key: tuple, value: object, approx_bytes: int) -> None:
    global _CACHE_TOTAL_BYTES
    max_entries = _effective_cache_max_entries()
    if max_entries <= 0 or approx_bytes <= 0 or approx_bytes > CACHE_MAX_ITEM_BYTES:
        return
    with _CACHE_LOCK:
        old = _RESULT_CACHE.pop(key, None)
        if old is not None:
            _CACHE_TOTAL_BYTES = max(0, _CACHE_TOTAL_BYTES - old[1])
        while _RESULT_CACHE and (
            len(_RESULT_CACHE) >= max_entries or (_CACHE_TOTAL_BYTES + approx_bytes) > CACHE_MAX_BYTES
        ):
            _, evicted = _RESULT_CACHE.popitem(last=False)
            _CACHE_TOTAL_BYTES = max(0, _CACHE_TOTAL_BYTES - evicted[1])
        _RESULT_CACHE[key] = (value, approx_bytes)
        _CACHE_TOTAL_BYTES += approx_bytes


def _cache_clear() -> None:
    global _CACHE_TOTAL_BYTES
    with _CACHE_LOCK:
        _RESULT_CACHE.clear()
        _CACHE_TOTAL_BYTES = 0


def _cleanup_orphaned_tempdirs(tmp_root: Path | None = None, *, min_age_sec: float = 0.0) -> int:
    """清扫异常中断残留的 /tmp/dsh-docsvc-* 临时目录（启动时全清，运行期定期清理超龄目录）。"""
    root = tmp_root if tmp_root is not None else Path(tempfile.gettempdir())
    if not root.is_dir():
        return 0
    now = time.time()
    removed = 0
    try:
        entries = list(root.iterdir())
    except OSError:
        return 0
    for entry in entries:
        if not entry.name.startswith("dsh-docsvc-"):
            continue
        try:
            if not entry.is_dir() or entry.is_symlink():
                continue
            if min_age_sec > 0.0:
                age = now - entry.stat().st_mtime
                if age < min_age_sec:
                    continue
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
        except OSError:
            continue
    return removed


async def _acquire_doc_slot() -> bool:
    try:
        await asyncio.wait_for(_SEMAPHORE.acquire(), timeout=_effective_queue_timeout_sec())
        return True
    except asyncio.TimeoutError:
        return False


def _busy_response() -> JSONResponse:
    return JSONResponse(
        {"error": "公共文档服务当前并发繁忙，排队等待超时，请稍后重试"},
        status_code=503,
    )


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    await asyncio.to_thread(_cleanup_orphaned_tempdirs, None, min_age_sec=0.0)
    stop_evt = asyncio.Event()

    async def _periodic_sweeper() -> None:
        while not stop_evt.is_set():
            try:
                await asyncio.wait_for(stop_evt.wait(), timeout=1800.0)
                break
            except asyncio.TimeoutError:
                await asyncio.to_thread(_cleanup_orphaned_tempdirs, None, min_age_sec=TMP_ORPHAN_AGE_SEC)

    sweeper_task = asyncio.create_task(_periodic_sweeper())
    try:
        yield
    finally:
        stop_evt.set()
        sweeper_task.cancel()
        try:
            await sweeper_task
        except asyncio.CancelledError:
            pass


CONVERT_TARGETS = {"pdf", "docx", "xlsx", "pptx", "png_pages"}
DIRECT_SOFFICE_EXTS = {
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".rtf",
    ".odt",
    ".ods",
    ".odp",
    ".csv",
    ".tsv",
    ".txt",
    ".md",
    ".html",
    ".htm",
}
MIME_MAP = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "zip": "application/zip",
}

app = FastAPI(title="dsh-web-doc-service", docs_url=None, redoc_url=None, lifespan=_lifespan)


def _resolve_bin(rel_runtime: str, fallback_names: tuple[str, ...]) -> str:
    cand = RUNTIME_DIR / rel_runtime
    if cand.is_file() and os.access(cand, os.X_OK):
        return str(cand)
    for name in fallback_names:
        found = shutil.which(name)
        if found:
            return found
    return ""


def _resolve_ofd_renderer_jar() -> str:
    env_jar = (os.environ.get("DSH_OFD_RENDERER_JAR") or "").strip()
    for cand in (
        Path(env_jar) if env_jar else None,
        RUNTIME_DIR / "ofdrw-renderer.jar",
        Path(__file__).resolve().parent / "vendor" / "ofdrw-renderer.jar",
    ):
        if cand is not None and cand.is_file():
            return str(cand)
    return ""


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1] if tag else ""


def _parse_ofd_box_mm(raw_box: str | None, default: tuple[float, float] = (210.0, 297.0)) -> tuple[float, float]:
    if not raw_box:
        return default
    parts = [p for p in str(raw_box).replace(",", " ").split() if p]
    if len(parts) >= 4:
        try:
            w = float(parts[2])
            h = float(parts[3])
            if w > 1.0 and h > 1.0:
                return w, h
        except ValueError:
            pass
    return default


def _extract_ofd_xml_pages(raw_bytes: bytes, max_pages: int = 200) -> list[dict]:
    """校验国标 GB/T 33190 OFD ZIP 包结构并解析各页毫米幅面与 TextObject 坐标文本。"""
    import xml.etree.ElementTree as ET

    if not zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        raise ValueError("非法的 OFD 文件（文件不是合法的 OFD/ZIP 容器或已损坏）")
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = set(zf.namelist())
        ofd_entry = next((n for n in names if n.lower() == "ofd.xml"), "")
        if not ofd_entry:
            raise ValueError("非法的 OFD 文件（缺少根入口 OFD.xml）")
        try:
            ofd_root = ET.fromstring(zf.read(ofd_entry))
        except Exception as exc:
            raise ValueError(f"OFD.xml 解析失败：{exc}") from exc

        doc_roots: list[str] = []
        for elem in ofd_root.iter():
            if _xml_local_name(elem.tag) == "DocRoot" and (elem.text or "").strip():
                doc_roots.append((elem.text or "").strip().lstrip("/"))
        if not doc_roots:
            doc_roots = [n for n in sorted(names) if n.lower().endswith("document.xml")]
        if not doc_roots:
            raise ValueError("OFD 文件缺少 Document.xml 文档描述结构")

        pages_out: list[dict] = []
        for doc_rel in doc_roots:
            matched_doc = next((n for n in names if n == doc_rel or n.lower() == doc_rel.lower()), "")
            if not matched_doc:
                continue
            doc_dir = str(Path(matched_doc).parent).replace("\\", "/")
            if doc_dir == ".":
                doc_dir = ""
            doc_xml = ET.fromstring(zf.read(matched_doc))
            doc_w, doc_h = (210.0, 297.0)
            page_locs: list[str] = []
            for elem in doc_xml.iter():
                lname = _xml_local_name(elem.tag)
                if lname == "PhysicalBox" and (elem.text or "").strip():
                    doc_w, doc_h = _parse_ofd_box_mm(elem.text, (doc_w, doc_h))
                elif lname == "Page":
                    base_loc = elem.attrib.get("BaseLoc") or ""
                    if base_loc:
                        rel_p = base_loc.lstrip("/")
                        if doc_dir and not rel_p.startswith(doc_dir + "/"):
                            cand_p = f"{doc_dir}/{rel_p}"
                            if cand_p in names:
                                rel_p = cand_p
                        page_locs.append(rel_p)

            for p_loc in page_locs:
                if len(pages_out) >= max_pages:
                    break
                matched_page = next((n for n in names if n == p_loc or n.lower() == p_loc.lower()), "")
                pw, ph = doc_w, doc_h
                spans: list[dict] = []
                if matched_page:
                    try:
                        p_xml = ET.fromstring(zf.read(matched_page))
                        for elem in p_xml.iter():
                            lname = _xml_local_name(elem.tag)
                            if lname == "PhysicalBox" and (elem.text or "").strip():
                                pw, ph = _parse_ofd_box_mm(elem.text, (pw, ph))
                            elif lname == "TextObject":
                                b_raw = (elem.attrib.get("Boundary") or "0 0 0 0").replace(",", " ").split()
                                try:
                                    bx = float(b_raw[0]) if len(b_raw) > 0 else 0.0
                                    by = float(b_raw[1]) if len(b_raw) > 1 else 0.0
                                    bh = float(b_raw[3]) if len(b_raw) > 3 else 4.2
                                except ValueError:
                                    bx, by, bh = 0.0, 0.0, 4.2
                                try:
                                    fsize_mm = float(elem.attrib.get("Size") or "4.2")
                                except ValueError:
                                    fsize_mm = 4.2
                                for tc in elem.iter():
                                    if _xml_local_name(tc.tag) == "TextCode":
                                        txt_val = "".join(tc.itertext()).strip()
                                        if not txt_val:
                                            continue
                                        try:
                                            tx = bx + float((tc.attrib.get("X") or "0").split()[0])
                                        except ValueError:
                                            tx = bx
                                        try:
                                            ty = by + float((tc.attrib.get("Y") or "0").split()[0])
                                        except ValueError:
                                            ty = by + bh
                                        spans.append(
                                            {
                                                "x_mm": max(0.0, tx),
                                                "y_mm": max(0.0, ty),
                                                "size_mm": max(2.0, min(fsize_mm, 36.0)),
                                                "text": txt_val,
                                            }
                                        )
                    except Exception:
                        pass
                spans.sort(key=lambda s: (round(s["y_mm"] / 2.0), s["x_mm"]))
                lines_grouped: list[str] = []
                cur_bucket: int | None = None
                cur_parts: list[str] = []
                for sp in spans:
                    bkt = int(round(sp["y_mm"] / 2.2))
                    if cur_bucket is None or bkt == cur_bucket:
                        cur_bucket = bkt
                        cur_parts.append(sp["text"])
                    else:
                        lines_grouped.append("".join(cur_parts))
                        cur_bucket = bkt
                        cur_parts = [sp["text"]]
                if cur_parts:
                    lines_grouped.append("".join(cur_parts))
                pages_out.append(
                    {
                        "page": len(pages_out) + 1,
                        "width_mm": pw,
                        "height_mm": ph,
                        "spans": spans,
                        "text": "\n".join(lines_grouped).strip(),
                    }
                )
        if not pages_out:
            raise ValueError("OFD 文档未包含任何有效页面")
        return pages_out


def _prepare_ofdrw_font_home() -> str | None:
    """确保 ofdrw-renderer FontLoader（不跟随目录软链、扫描 /usr/local/share/fonts 与 ${user.home}/.fonts）能读取 /opt/dsh-fonts。"""
    mounted_local = Path("/usr/local/share/fonts/dsh-sgcc")
    if mounted_local.is_dir() and any(mounted_local.iterdir()):
        return None
    src = Path(os.environ.get("DSH_FONTS_DIR") or "/opt/dsh-fonts")
    if not src.is_dir():
        return None
    font_files = [
        f for f in src.iterdir() if f.is_file() and f.suffix.lower() in {".ttf", ".otf", ".ttc"}
    ]
    if not font_files:
        return None
    home_dir = Path(tempfile.gettempdir()) / "dsh-ofdrw-font-home"
    dot_fonts = home_dir / ".fonts"
    with _FONT_HOME_LOCK:
        dot_fonts.mkdir(parents=True, exist_ok=True)
        for f in font_files:
            dest = dot_fonts / f.name
            if dest.exists():
                continue
            try:
                os.link(f, dest)
            except FileExistsError:
                continue
            except OSError:
                tmp_dest = dot_fonts / f".{f.name}.{os.getpid()}.{threading.get_ident()}.tmp"
                try:
                    shutil.copy2(f, tmp_dest)
                    os.replace(tmp_dest, dest)
                finally:
                    if tmp_dest.exists():
                        try:
                            tmp_dest.unlink()
                        except OSError:
                            pass
    return str(home_dir)


def _invoke_ofdrw_renderer(ofd_path: Path, out_dir: Path, max_pages: int = 200) -> None:
    """调用内置 ofdrw-renderer.jar 渲染含电子签章（StampAnnot）的高清 PNG 与逐页文本。"""
    java_bin = _resolve_bin("java/bin/java", ("java",))
    if not java_bin:
        raise FileNotFoundError("当前文档服务缺少 Java 运行时（java），无法执行 OFD 含章版式渲染")
    jar_path = _resolve_ofd_renderer_jar()
    if not jar_path:
        raise FileNotFoundError("当前文档服务未找到 ofdrw-renderer.jar（/opt/dsh-runtime/ofdrw-renderer.jar）")
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [java_bin, f"-Xmx{_resolve_java_xmx()}", "-Djava.awt.headless=true"]
    font_home = _prepare_ofdrw_font_home()
    if font_home:
        cmd.append(f"-Duser.home={font_home}")
    cmd.extend(
        [
            "-cp",
            jar_path,
            "cn.dsh.doc.ofd.RenderMain",
            str(ofd_path),
            str(out_dir),
            str(max(1, min(int(max_pages or 200), 500))),
            "100000000",
            "5000",
        ]
    )
    _run_bounded_cmd(
        cmd,
        cwd=out_dir,
    )


def _render_ofd_bundle(raw_bytes: bytes, work_dir: Path, max_pages: int = 200) -> dict:
    """执行 OFD XML 坐标解析 + ofdrw-renderer 高清含印章图像渲染，汇总逐页结构。"""
    xml_pages = _extract_ofd_xml_pages(raw_bytes, max_pages=max_pages)
    xml_by_pno = {p["page"]: p for p in xml_pages}
    ofd_in = work_dir / "source.ofd"
    ofd_out = work_dir / "ofd_rendered"
    ofd_in.write_bytes(raw_bytes)
    _invoke_ofdrw_renderer(ofd_in, ofd_out, max_pages=max_pages)

    tsv_path = ofd_out / "pages.tsv"
    if not tsv_path.is_file():
        raise RuntimeError("OFD 渲染器未产出 pages.tsv 页面索引清单")
    pages: list[dict] = []
    for row_idx, raw_line in enumerate(tsv_path.read_text("utf-8", errors="replace").splitlines()):
        line = raw_line.strip()
        if not line:
            continue
        cols = raw_line.split("\t")
        if len(cols) < 6:
            continue
        # cn.dsh.doc.ofd.RenderMain pages.tsv 列格式：
        # 0:index(0-based)  1:width_mm  2:height_mm  3:imageName(in images/)  4:textName(page-<i>.txt)  5:hasVisual(0|1)
        raw_idx = int(cols[0])
        pno = raw_idx + 1 if raw_idx == row_idx else max(1, raw_idx)
        w_mm = float(cols[1]) if cols[1] else 210.0
        h_mm = float(cols[2]) if cols[2] else 297.0
        img_rel = cols[3].strip()
        txt_rel = cols[4].strip()
        txt_val = ""
        if txt_rel and (ofd_out / txt_rel).is_file():
            txt_val = (ofd_out / txt_rel).read_text("utf-8", errors="replace").strip()
        xml_info = xml_by_pno.get(pno) or {}
        if not txt_val and xml_info.get("text"):
            txt_val = str(xml_info["text"])
        img_bytes = b""
        if img_rel:
            cand_img = ofd_out / "images" / img_rel
            if not cand_img.is_file():
                cand_img = ofd_out / img_rel
            if cand_img.is_file():
                img_bytes = cand_img.read_bytes()
        if not img_bytes:
            raise RuntimeError(f"OFD 第 {pno} 页未产出有效渲染图像")
        pages.append(
            {
                "page": pno,
                "width_mm": w_mm if w_mm > 1.0 else float(xml_info.get("width_mm") or 210.0),
                "height_mm": h_mm if h_mm > 1.0 else float(xml_info.get("height_mm") or 297.0),
                "text": txt_val,
                "spans": xml_info.get("spans") or [],
                "png_bytes": img_bytes,
            }
        )
    if not pages:
        raise RuntimeError("OFD 渲染结果为空")
    return {"page_count": len(pages), "pages": pages}


def _unicode_tounicode_cmap(text: str) -> bytes:
    """Identity bfchar CMap so pypdf/fitz read UTF-16 character codes as Unicode.

    pypdf 5.1 decodes /UniGB-UTF16-H as gb18030 and then falls back to latin-1,
    which turns a correct UTF-16-BE text layer into mojibake. /Identity-H is
    decoded as utf-16-be; the CMap keeps other extractors on the same mapping.
    """
    codes = sorted({ord(ch) for ch in text if ch.strip() and ord(ch) < 0x10000})
    if not codes:
        return b""
    sections: list[str] = []
    for offset in range(0, len(codes), 100):
        chunk = codes[offset : offset + 100]
        rows = "\n".join(f"<{cp:04X}> <{cp:04X}>" for cp in chunk)
        sections.append(f"{len(chunk)} beginbfchar\n{rows}\nendbfchar")
    body = "\n".join(sections)
    return (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        f"{body}\n"
        "endcmap\n"
        "CMapName currentdict /CMap defineresource pop\n"
        "end\nend\n"
    ).encode("ascii")


def _page_search_text(page: dict) -> str:
    spans = page.get("spans") or []
    if spans:
        return "".join(str(sp.get("text") or "") for sp in spans)
    return str(page.get("text") or "")


def _retag_fitz_cjk_font(doc, text: str) -> None:
    """Point china-s at /Identity-H plus ToUnicode so the invisible layer is extractable."""
    cmap = _unicode_tounicode_cmap(text)
    if not cmap:
        return
    font_xrefs = [xref for xref in range(1, doc.xref_length()) if "/UniGB-UTF16-H" in doc.xref_object(xref)]
    if not font_xrefs:
        return
    tu = doc.get_new_xref()
    doc.update_object(tu, f"<< /Length {len(cmap)} >>")
    doc.update_stream(tu, cmap)
    for xref in font_xrefs:
        doc.xref_set_key(xref, "Encoding", "/Identity-H")
        doc.xref_set_key(xref, "ToUnicode", f"{tu} 0 R")


def _build_searchable_ofd_pdf(bundle: dict, pages_spec: str = "") -> bytes:
    """将 OFD 逐页高清含印章 PNG 按毫米物理尺寸拼成标准 PDF，并嵌入透明可检索中文文本层（render_mode=3）。"""
    all_pages = bundle.get("pages") or []
    total_pages = len(all_pages)
    if total_pages < 1:
        raise ValueError("OFD 文档不包含任何可转换页面")
    selected_pnos = set(_parse_page_selection(pages_spec, total_pages))
    chosen = [p for p in all_pages if p["page"] in selected_pnos]

    try:
        import fitz  # PyMuPDF

        doc = fitz.open()
        try:
            for p in chosen:
                w_pt = max(72.0, float(p["width_mm"]) * 72.0 / 25.4)
                h_pt = max(72.0, float(p["height_mm"]) * 72.0 / 25.4)
                pdf_page = doc.new_page(width=w_pt, height=h_pt)
                rect = fitz.Rect(0, 0, w_pt, h_pt)
                # 可见版式是 OFD 渲染器给出的 PNG。拉丁字母或数字在画面上被拆开时，间距来自该外部栅格，
                # 下面的透明文本层只供检索，不能把画面上的字距拼回去。
                pdf_page.insert_image(rect, stream=p["png_bytes"])
                spans = p.get("spans") or []
                if spans:
                    for sp in spans:
                        x_pt = max(4.0, min(w_pt - 8.0, float(sp["x_mm"]) * 72.0 / 25.4))
                        y_pt = max(10.0, min(h_pt - 4.0, float(sp["y_mm"]) * 72.0 / 25.4))
                        fsize_pt = max(6.0, min(36.0, float(sp.get("size_mm") or 4.2) * 72.0 / 25.4))
                        pdf_page.insert_text(
                            (x_pt, y_pt),
                            str(sp["text"]),
                            fontname="china-s",
                            fontsize=fsize_pt,
                            render_mode=3,
                        )
                elif p.get("text"):
                    y_cursor = 36.0
                    for line in str(p["text"]).splitlines():
                        s_line = line.strip()
                        if not s_line:
                            continue
                        pdf_page.insert_text(
                            (36.0, min(h_pt - 12.0, y_cursor)),
                            s_line,
                            fontname="china-s",
                            fontsize=11.0,
                            render_mode=3,
                        )
                        y_cursor += 16.0
            _retag_fitz_cjk_font(doc, "".join(_page_search_text(p) for p in chosen))
            return doc.tobytes(garbage=3, deflate=True)
        finally:
            doc.close()
    except ImportError:
        pass

    # 轻量环境无 PyMuPDF 时回退：使用 Pillow + pypdf 合成毫米尺寸图像页与 3 Tr 透明 UniGB-UTF16-H 可检索文本层
    from PIL import Image
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (
        ArrayObject,
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        NumberObject,
        TextStringObject,
    )

    writer = PdfWriter()
    for p in chosen:
        w_pt = max(72.0, float(p["width_mm"]) * 72.0 / 25.4)
        h_pt = max(72.0, float(p["height_mm"]) * 72.0 / 25.4)
        with Image.open(io.BytesIO(p["png_bytes"])) as im:
            rgb_im = im.convert("RGB")
            img_pdf_buf = io.BytesIO()
            dpi_x = max(72.0, rgb_im.width * 25.4 / max(1.0, float(p["width_mm"])))
            rgb_im.save(img_pdf_buf, format="PDF", resolution=dpi_x)
        img_reader = PdfReader(io.BytesIO(img_pdf_buf.getvalue()))
        pdf_page = writer.add_page(img_reader.pages[0])
        pdf_page.scale_to(w_pt, h_pt)

        lines_to_embed: list[tuple[float, float, float, str]] = []
        spans = p.get("spans") or []
        if spans:
            for sp in spans:
                x_pt = max(4.0, min(w_pt - 8.0, float(sp["x_mm"]) * 72.0 / 25.4))
                y_pdf = max(8.0, min(h_pt - 8.0, h_pt - float(sp["y_mm"]) * 72.0 / 25.4))
                fsize_pt = max(6.0, min(36.0, float(sp.get("size_mm") or 4.2) * 72.0 / 25.4))
                lines_to_embed.append((x_pt, y_pdf, fsize_pt, str(sp["text"])))
        elif p.get("text"):
            y_pdf = h_pt - 36.0
            for ln in str(p["text"]).splitlines():
                s_ln = ln.strip()
                if s_ln:
                    lines_to_embed.append((36.0, max(12.0, y_pdf), 11.0, s_ln))
                    y_pdf -= 16.0

        if lines_to_embed:
            font_dict = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type0"),
                    NameObject("/BaseFont"): NameObject("/STSong-Light"),
                    NameObject("/Encoding"): NameObject("/Identity-H"),
                    NameObject("/DescendantFonts"): ArrayObject(
                        [
                            DictionaryObject(
                                {
                                    NameObject("/Type"): NameObject("/Font"),
                                    NameObject("/Subtype"): NameObject("/CIDFontType0"),
                                    NameObject("/BaseFont"): NameObject("/STSong-Light"),
                                    NameObject("/CIDSystemInfo"): DictionaryObject(
                                        {
                                            NameObject("/Registry"): TextStringObject("Adobe"),
                                            NameObject("/Ordering"): TextStringObject("GB1"),
                                            NameObject("/Supplement"): NumberObject(5),
                                        }
                                    ),
                                }
                            )
                        ]
                    ),
                }
            )
            cmap = _unicode_tounicode_cmap("".join(item[3] for item in lines_to_embed))
            if cmap:
                tu_stream = DecodedStreamObject()
                tu_stream.set_data(cmap)
                font_dict[NameObject("/ToUnicode")] = writer._add_object(tu_stream)
            res_dict = pdf_page.get("/Resources") or DictionaryObject()
            font_map = res_dict.get("/Font") or DictionaryObject()
            font_map[NameObject("/FOfd")] = writer._add_object(font_dict)
            res_dict[NameObject("/Font")] = font_map
            pdf_page[NameObject("/Resources")] = res_dict

            ops = ["q", "BT", "3 Tr"]
            for x_pt, y_pdf, f_pt, txt_str in lines_to_embed:
                hex_str = txt_str.encode("utf-16-be").hex().upper()
                ops.append(f"/FOfd {f_pt:.2f} Tf 1 0 0 1 {x_pt:.2f} {y_pdf:.2f} Tm <{hex_str}> Tj")
            ops.extend(["ET", "Q"])
            txt_stream = DecodedStreamObject()
            txt_stream.set_data(("\n".join(ops) + "\n").encode("ascii"))
            txt_ref = writer._add_object(txt_stream)
            orig_contents = pdf_page.get("/Contents")
            if isinstance(orig_contents, ArrayObject):
                orig_contents.append(txt_ref)
                pdf_page[NameObject("/Contents")] = orig_contents
            elif orig_contents is not None:
                pdf_page[NameObject("/Contents")] = ArrayObject([orig_contents, txt_ref])
            else:
                pdf_page[NameObject("/Contents")] = txt_ref

    out_pdf = io.BytesIO()
    writer.write(out_pdf)
    return out_pdf.getvalue()


def _check_internal_token(request: Request) -> JSONResponse | None:
    expected = (os.environ.get("DSH_DOC_API_TOKEN") or "").strip()
    if not expected:
        return None
    auth = (request.headers.get("authorization") or "").strip()
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token or not hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
        return JSONResponse({"error": "unauthorized doc-service caller"}, status_code=401)
    return None


def _resolve_single_doc_payload(body: dict, default_name: str) -> tuple[str, str]:
    raw_fn = body.get("filename")
    raw_b64 = body.get("content_base64")
    if not raw_b64 and isinstance(body.get("files"), list) and body["files"]:
        first = body["files"][0]
        if isinstance(first, dict):
            raw_fn = raw_fn or first.get("filename")
            raw_b64 = first.get("content_base64")
    fn = _safe_filename(str(raw_fn or default_name), default_name)
    b64 = str(raw_b64 or "").strip()
    if not b64:
        raise ValueError("缺少待处理文件内容 content_base64")
    return fn, b64


def _safe_filename(raw_name: str, default_name: str = "document.bin") -> str:
    base = os.path.basename(str(raw_name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    return base[:180] if base and base not in {".", ".."} else default_name


def _validate_archive_member(member: str) -> str:
    cleaned = str(member or "").replace("\\", "/").strip()
    if not cleaned or "\x00" in cleaned or cleaned.startswith("/"):
        raise ValueError("归档成员路径非法（禁止空路径或绝对路径）")
    parts = [p for p in cleaned.split("/") if p]
    if not parts or any(p in {".", ".."} for p in parts):
        raise ValueError("归档成员路径包含非法穿越段 '..'")
    return "/".join(parts)


def _parse_page_selection(pages_spec: str, total_pages: int) -> list[int]:
    """解析 1-based 页码范围（如 '1-3,5'），越界直接抛 ValueError。"""
    spec = (pages_spec or "").strip()
    if not spec:
        return list(range(1, total_pages + 1))
    selected: list[int] = []
    seen: set[int] = set()
    for part in spec.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            a_str, b_str = token.split("-", 1)
            start, end = int(a_str), int(b_str)
            if start < 1 or end < start or end > total_pages:
                raise ValueError(f"页码范围 {token} 超出文档总页数 {total_pages}")
            rng = range(start, end + 1)
        else:
            p = int(token)
            if p < 1 or p > total_pages:
                raise ValueError(f"页码 {p} 超出文档总页数 {total_pages}")
            rng = range(p, p + 1)
        for p in rng:
            if p not in seen:
                seen.add(p)
                selected.append(p)
    if not selected:
        raise ValueError("未指定有效页码")
    return selected


def _run_bounded_cmd(
    args: list[str],
    *,
    cwd: Path,
    timeout_sec: int = CMD_TIMEOUT_SEC,
    max_stdout_bytes: int = MAX_EXTRACT_BYTES,
) -> bytes:
    proc = subprocess.Popen(
        args,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={**os.environ, "HOME": str(cwd), "NO_PROXY": "*"},
    )
    chunks: list[bytes] = []
    total = 0
    sel = None
    try:
        assert proc.stdout is not None
        assert proc.stderr is not None
        # 在独立线程外使用 communicate 会一次性缓冲超大输出；这里使用 selector / 分块限额读取
        import selectors

        deadline = time.monotonic() + timeout_sec
        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
        sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
        err_chunks: list[bytes] = []
        err_len = 0
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"子进程处理超时（>{timeout_sec}s）")
            events = sel.select(timeout=min(0.25, remaining))
            if not events and proc.poll() is not None:
                # Drain any remaining bytes
                events = sel.select(timeout=0.05)
                if not events:
                    break
            for key, _ in events:
                data = os.read(key.fileobj.fileno(), 65536)
                if not data:
                    sel.unregister(key.fileobj)
                    continue
                if key.data == "stdout":
                    total += len(data)
                    if total > max_stdout_bytes:
                        raise OverflowError(f"解压或转换输出超出安全字节上限（>{max_stdout_bytes} bytes）")
                    chunks.append(data)
                else:
                    if err_len < 32768:
                        err_chunks.append(data)
                        err_len += len(data)
        rc = proc.wait(timeout=5)
        if rc != 0:
            err_msg = b"".join(err_chunks).decode("utf-8", errors="replace").strip()[-1200:]
            out_msg = b"".join(chunks).decode("utf-8", errors="replace").strip()[-600:]
            raise RuntimeError(f"命令执行失败（退出码 {rc}）：{err_msg or out_msg or args[0]}")
        return b"".join(chunks)
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        raise
    finally:
        if sel is not None:
            try:
                sel.close()
            except Exception:
                pass
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass


def _soffice_convert(src_path: Path, target_fmt: str, work_dir: Path) -> Path:
    soffice = _resolve_bin("office/program/soffice", ("soffice", "libreoffice"))
    if not soffice:
        raise FileNotFoundError("当前公共文档服务未检测到无头 LibreOffice (soffice) 运行时")
    profile_dir = work_dir / "lo_profile"
    user_dir = profile_dir / "user"
    out_dir = work_dir / "lo_out"
    user_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 强制禁用文档宏执行，杜绝恶意宏文档攻击
    (user_dir / "registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
        '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>'
        "</item></oor:items>",
        encoding="utf-8",
    )
    profile_uri = profile_dir.resolve().as_uri()
    _run_bounded_cmd(
        [
            soffice,
            f"-env:UserInstallation={profile_uri}",
            "--headless",
            "--nologo",
            "--nodefault",
            "--norestore",
            "--nofirststartwizard",
            "--convert-to",
            target_fmt,
            "--outdir",
            str(out_dir),
            str(src_path),
        ],
        cwd=work_dir,
    )
    produced = sorted(p for p in out_dir.iterdir() if p.is_file() and p.suffix.lower() == f".{target_fmt}")
    if len(produced) != 1 or produced[0].stat().st_size == 0:
        raise RuntimeError(f"LibreOffice 未能生成有效的 .{target_fmt} 文件，原件可能已损坏或受密码加密保护")
    return produced[0]


def _render_pdf_pages_png(pdf_bytes: bytes, dpi: int, pages_spec: str, work_dir: Path) -> tuple[int, list[dict]]:
    dpi = max(72, min(300, int(dpi or 150)))
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            if doc.needs_pass:
                raise ValueError("PDF 文件受密码保护，无法渲染页面")
            total_pages = doc.page_count
            if total_pages < 1:
                raise ValueError("PDF 文件不包含任何有效页面")
            selected = _parse_page_selection(pages_spec, total_pages)
            _check_render_page_cap(selected, total_pages)
            pages_out: list[dict] = []
            for pno in selected:
                pix = doc.load_page(pno - 1).get_pixmap(dpi=dpi, alpha=False)
                png_raw = pix.tobytes("png")
                pages_out.append(
                    {
                        "page": pno,
                        "width": pix.width,
                        "height": pix.height,
                        "mime": "image/png",
                        "size_bytes": len(png_raw),
                        "content_base64": base64.b64encode(png_raw).decode("ascii"),
                    }
                )
            return total_pages, pages_out
        finally:
            doc.close()
    except ImportError:
        pass

    # 回退：使用 pdfplumber / pypdfium2 或 poppler pdftoppm
    import pdfplumber

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        total_pages = len(pdf.pages)
        if total_pages < 1:
            raise ValueError("PDF 文件不包含任何有效页面")
        selected = _parse_page_selection(pages_spec, total_pages)
        _check_render_page_cap(selected, total_pages)
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            pdf_file = work_dir / "render_in.pdf"
            pdf_file.write_bytes(pdf_bytes)
            pages_out = []
            for pno in selected:
                prefix = work_dir / f"page_{pno}"
                _run_bounded_cmd(
                    [pdftoppm, "-png", "-r", str(dpi), "-f", str(pno), "-l", str(pno), "-singlefile", str(pdf_file), str(prefix)],
                    cwd=work_dir,
                )
                png_path = Path(f"{prefix}.png")
                png_raw = png_path.read_bytes()
                pages_out.append(
                    {
                        "page": pno,
                        "mime": "image/png",
                        "size_bytes": len(png_raw),
                        "content_base64": base64.b64encode(png_raw).decode("ascii"),
                    }
                )
            return total_pages, pages_out
        pages_out = []
        for pno in selected:
            im = pdf.pages[pno - 1].to_image(resolution=dpi).original
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            png_raw = buf.getvalue()
            pages_out.append(
                {
                    "page": pno,
                    "width": im.width,
                    "height": im.height,
                    "mime": "image/png",
                    "size_bytes": len(png_raw),
                    "content_base64": base64.b64encode(png_raw).decode("ascii"),
                }
            )
        return total_pages, pages_out


def _split_chunks(markdown_text: str, max_chars: int = 800) -> list[dict]:
    cleaned = (markdown_text or "").strip()
    if not cleaned:
        return []
    chunks: list[dict] = []
    cur_heading = "正文"
    buf: list[str] = []
    buf_len = 0
    for line in cleaned.splitlines():
        stripped = line.strip()
        if re.match(r"^#{1,4}\s+", stripped):
            if buf:
                chunks.append({"heading": cur_heading, "text": "\n".join(buf).strip()})
                buf, buf_len = [], 0
            cur_heading = re.sub(r"^#{1,4}\s+", "", stripped)[:120]
        if buf_len + len(line) > max_chars and buf:
            chunks.append({"heading": cur_heading, "text": "\n".join(buf).strip()})
            buf, buf_len = [], 0
        buf.append(line)
        buf_len += len(line) + 1
    if buf:
        chunks.append({"heading": cur_heading, "text": "\n".join(buf).strip()})
    return chunks


def _extract_structured(filename: str, raw_bytes: bytes, work_dir: Path, max_pages: int = 500) -> dict:
    if not raw_bytes:
        raise ValueError("上传文件内容为空")
    ext = Path(filename).suffix.lower()
    tables: list[dict] = []
    page_count = 1

    # 旧版 OLE 文档（.doc / .ppt）先经无头 LibreOffice 转为现代 OOXML 再提取结构化正文与表格
    if ext == ".doc":
        src = work_dir / _safe_filename(filename, "legacy.doc")
        src.write_bytes(raw_bytes)
        conv = _soffice_convert(src, "docx", work_dir)
        raw_bytes = conv.read_bytes()
        ext = ".docx"
    elif ext == ".ppt":
        src = work_dir / _safe_filename(filename, "legacy.ppt")
        src.write_bytes(raw_bytes)
        conv = _soffice_convert(src, "pptx", work_dir)
        raw_bytes = conv.read_bytes()
        ext = ".pptx"
    elif ext == ".xls":
        try:
            import xlrd

            book = xlrd.open_workbook(file_contents=raw_bytes)
            md_parts: list[str] = []
            page_count = book.nsheets
            for sidx in range(book.nsheets):
                sh = book.sheet_by_index(sidx)
                md_parts.append(f"## 工作表：{sh.name}")
                rows = []
                for r in range(min(sh.nrows, 2000)):
                    vals = [str(sh.cell_value(r, c)).strip().replace("\n", " ") for c in range(sh.ncols)]
                    if any(vals):
                        rows.append(vals)
                if rows:
                    tables.append({"source": sh.name, "rows": rows})
                    cols = max(len(r) for r in rows)
                    norm = [r + [""] * (cols - len(r)) for r in rows]
                    md_parts.append("| " + " | ".join(norm[0]) + " |")
                    md_parts.append("| " + " | ".join(["---"] * cols) + " |")
                    for r in norm[1:]:
                        md_parts.append("| " + " | ".join(r) + " |")
            return {"markdown": "\n\n".join(md_parts).strip(), "tables": tables, "page_count": max(1, page_count)}
        except ImportError:
            src = work_dir / _safe_filename(filename, "legacy.xls")
            src.write_bytes(raw_bytes)
            conv = _soffice_convert(src, "xlsx", work_dir)
            raw_bytes = conv.read_bytes()
            ext = ".xlsx"

    if ext == ".docx":
        from docx import Document

        doc = Document(io.BytesIO(raw_bytes))
        parts: list[str] = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            st = (p.style.name if p.style else "").lower()
            if "heading 1" in st:
                parts.append(f"# {t}")
            elif "heading 2" in st:
                parts.append(f"## {t}")
            elif "heading 3" in st:
                parts.append(f"### {t}")
            else:
                parts.append(t)
        for tidx, tbl in enumerate(doc.tables, start=1):
            rows = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in tbl.rows]
            if rows:
                tables.append({"source": f"table_{tidx}", "rows": rows})
                parts.append("| " + " | ".join(rows[0]) + " |")
                parts.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                for r in rows[1:]:
                    parts.append("| " + " | ".join(r) + " |")
        return {"markdown": "\n\n".join(parts).strip(), "tables": tables, "page_count": 1}

    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        try:
            parts = []
            page_count = len(wb.sheetnames)
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                parts.append(f"## 工作表：{sheet_name}")
                rows = []
                for row in ws.iter_rows(values_only=True):
                    vals = ["" if v is None else str(v).strip().replace("\n", " ") for v in row]
                    if any(vals):
                        rows.append(vals)
                    if len(rows) >= 2000:
                        break
                if rows:
                    tables.append({"source": sheet_name, "rows": rows})
                    cols = max(len(r) for r in rows)
                    norm = [r + [""] * (cols - len(r)) for r in rows]
                    parts.append("| " + " | ".join(norm[0]) + " |")
                    parts.append("| " + " | ".join(["---"] * cols) + " |")
                    for r in norm[1:]:
                        parts.append("| " + " | ".join(r) + " |")
            return {"markdown": "\n\n".join(parts).strip(), "tables": tables, "page_count": max(1, page_count)}
        finally:
            wb.close()

    if ext == ".pptx":
        from pptx import Presentation

        prs = Presentation(io.BytesIO(raw_bytes))
        parts = []
        page_count = len(prs.slides)
        for idx, slide in enumerate(prs.slides, start=1):
            s_lines = [f"## 第 {idx} 页幻灯片"]
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                    if txt:
                        s_lines.append(txt)
                if getattr(shape, "has_table", False):
                    rows = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in shape.table.rows]
                    if rows:
                        tables.append({"source": f"slide_{idx}", "rows": rows})
                        s_lines.append("| " + " | ".join(rows[0]) + " |")
                        s_lines.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                        for r in rows[1:]:
                            s_lines.append("| " + " | ".join(r) + " |")
            parts.append("\n".join(s_lines))
        return {"markdown": "\n\n".join(parts).strip(), "tables": tables, "page_count": max(1, page_count)}

    if ext == ".ofd":
        pages_data: list[dict]
        try:
            bundle = _render_ofd_bundle(raw_bytes, work_dir, max_pages=min(max_pages, 200))
            pages_data = bundle["pages"]
        except FileNotFoundError:
            # 若轻量宿主环境未安装 Java 运行时但 OFD 含标准 XML 文字对象，仍提取结构化正文；若无文字则原样抛错
            xml_pages = _extract_ofd_xml_pages(raw_bytes, max_pages=min(max_pages, 200))
            if not any(p.get("text") for p in xml_pages):
                raise
            pages_data = xml_pages
        parts = []
        for p in pages_data:
            blk = [f"## 第 {p['page']} 页"]
            if p.get("text"):
                blk.append(str(p["text"]).strip())
            parts.append("\n\n".join(blk))
        return {
            "markdown": "\n\n".join(parts).strip(),
            "tables": tables,
            "page_count": max(1, len(pages_data)),
        }

    if ext == ".pdf":
        import pdfplumber

        parts = []
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            page_count = len(pdf.pages)
            for idx, page in enumerate(pdf.pages[: max(1, max_pages)], start=1):
                txt = (page.extract_text() or "").strip()
                page_block = [f"## 第 {idx} 页"]
                if txt:
                    page_block.append(txt)
                for raw_tbl in page.extract_tables() or []:
                    cleaned_rows = [
                        [("" if cell is None else str(cell).strip().replace("\n", " ")) for cell in row]
                        for row in raw_tbl
                        if row and any(cell is not None and str(cell).strip() for cell in row)
                    ]
                    if cleaned_rows:
                        tables.append({"source": f"page_{idx}", "rows": cleaned_rows})
                parts.append("\n\n".join(page_block))
        return {"markdown": "\n\n".join(parts).strip(), "tables": tables, "page_count": max(1, page_count)}

    if ext in {".csv", ".tsv"}:
        delim = "\t" if ext == ".tsv" else ","
        txt = raw_bytes.decode("utf-8-sig", errors="replace")
        rows = [
            [c.strip().replace("\n", " ") for c in r]
            for r in csv.reader(io.StringIO(txt), delimiter=delim)
            if any(c.strip() for c in r)
        ][:2000]
        if not rows:
            return {"markdown": "", "tables": [], "page_count": 1}
        tables.append({"source": "sheet_1", "rows": rows})
        cols = max(len(r) for r in rows)
        norm = [r + [""] * (cols - len(r)) for r in rows]
        lines = [
            "| " + " | ".join(norm[0]) + " |",
            "| " + " | ".join(["---"] * cols) + " |",
            *("| " + " | ".join(r) + " |" for r in norm[1:]),
        ]
        return {"markdown": "\n".join(lines), "tables": tables, "page_count": 1}

    if ext in {".html", ".htm"}:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(raw_bytes.decode("utf-8", errors="replace"), "lxml")
        for tag in soup(["script", "style"]):
            tag.decompose()
        for tidx, tbl in enumerate(soup.find_all("table"), start=1):
            rows = [
                [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
                for tr in tbl.find_all("tr")
            ]
            rows = [r for r in rows if any(r)]
            if rows:
                tables.append({"source": f"html_table_{tidx}", "rows": rows})
        text_out = _html.unescape(soup.get_text("\n", strip=True))
        return {"markdown": text_out, "tables": tables, "page_count": 1}

    if ext in {".md", ".txt", ".json", ".yaml", ".yml", ".xml", ".log"}:
        return {"markdown": raw_bytes.decode("utf-8", errors="replace").strip(), "tables": [], "page_count": 1}

    raise ValueError(f"暂不支持直接提取该文件后缀：{ext or '(无后缀)'}")


def _list_archive_members(archive_path: Path, work_dir: Path) -> list[dict]:
    seven_zip = _resolve_bin("7zip/7z", ("7z", "7zz"))
    if seven_zip:
        out = _run_bounded_cmd(
            [seven_zip, "l", "-slt", "-ba", "-sccUTF-8", str(archive_path)],
            cwd=work_dir,
            max_stdout_bytes=16 * 1024 * 1024,
        ).decode("utf-8", errors="replace")
        entries: list[dict] = []
        cur: dict[str, str] = {}
        for line in out.splitlines() + [""]:
            if not line.strip():
                if "Path" in cur:
                    raw_p = cur["Path"].replace("\\", "/")
                    is_dir = cur.get("Folder", "-") == "+" or cur.get("Attributes", "").startswith("D")
                    if not is_dir:
                        entries.append(
                            {
                                "path": raw_p,
                                "size_bytes": int(cur.get("Size") or 0),
                                "packed_bytes": int(cur.get("Packed Size") or 0),
                                "encrypted": cur.get("Encrypted", "-") == "+",
                            }
                        )
                cur = {}
                continue
            if " = " in line:
                k, v = line.split(" = ", 1)
                cur[k.strip()] = v.strip()
        return entries

    if archive_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive_path, "r") as zf:
            return [
                {
                    "path": zi.filename,
                    "size_bytes": zi.file_size,
                    "packed_bytes": zi.compress_size,
                    "encrypted": bool(zi.flag_bits & 0x1),
                }
                for zi in zf.infolist()
                if not zi.is_dir()
            ]
    raise FileNotFoundError("当前环境缺少 7z 二进制，无法列出非 ZIP 归档包")


def _extract_archive_member(archive_path: Path, member: str, work_dir: Path) -> bytes:
    safe_member = _validate_archive_member(member)
    seven_zip = _resolve_bin("7zip/7z", ("7z", "7zz"))
    if seven_zip:
        # 先确认成员真实存在，避免 7z 对不存在成员静默返回 0 字节
        members = {m["path"] for m in _list_archive_members(archive_path, work_dir)}
        if safe_member not in members:
            raise KeyError(f"归档包内不存在成员：{safe_member}")
        return _run_bounded_cmd(
            [seven_zip, "x", "-so", "-spd", "-y", "--", str(archive_path), safe_member],
            cwd=work_dir,
            max_stdout_bytes=MAX_EXTRACT_BYTES,
        )

    if archive_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive_path, "r") as zf:
            try:
                info = zf.getinfo(safe_member)
            except KeyError as exc:
                raise KeyError(f"归档包内不存在成员：{safe_member}") from exc
            if info.file_size > MAX_EXTRACT_BYTES:
                raise OverflowError(f"归档成员实际大小超过安全上限（>{MAX_EXTRACT_BYTES} bytes）")
            with zf.open(info, "r") as fp:
                buf = bytearray()
                while True:
                    chunk = fp.read(65536)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > MAX_EXTRACT_BYTES:
                        raise OverflowError(f"归档成员实际解压字节超过安全上限（>{MAX_EXTRACT_BYTES} bytes）")
                return bytes(buf)
    raise FileNotFoundError("当前环境缺少 7z 二进制，无法解压非 ZIP 归档包")


async def _read_input_payload(
    request: Request,
    file: UploadFile | None,
) -> tuple[str, bytes, dict]:
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("JSON 请求体必须为对象")
        fname = _safe_filename(body.get("filename") or "document.bin")
        b64 = str(body.get("content_base64") or "").strip()
        if not b64:
            raise ValueError("缺少必填字段 content_base64")
        raw = await asyncio.to_thread(base64.b64decode, b64, validate=False)
        if len(raw) > MAX_FILE_BYTES:
            raise OverflowError(f"文件体积超过单次处理上限（{MAX_FILE_MB} MB）")
        return fname, raw, body

    if file is None:
        raise ValueError("缺少上传文件字段 file")
    fname = _safe_filename(file.filename or "document.bin")
    buf = bytearray()
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > MAX_FILE_BYTES:
            raise OverflowError(f"文件体积超过单次处理上限（{MAX_FILE_MB} MB）")
    return fname, bytes(buf), {}


@app.get("/healthz")
async def healthz():
    return {
        "ok": True,
        "service": "doc-service",
        "inflight": _INFLIGHT,
        "max_concurrency": MAX_CONCURRENCY,
        "max_file_mb": MAX_FILE_MB,
        "java_xmx": _resolve_java_xmx(),
        "queue_timeout_sec": _effective_queue_timeout_sec(),
        "cache_entries": len(_RESULT_CACHE),
        "cache_max_entries": _effective_cache_max_entries(),
        "capabilities": ["convert", "extract", "archive_list", "archive_extract"],
        "runtimes": {
            "soffice": bool(_resolve_bin("office/program/soffice", ("soffice", "libreoffice"))),
            "7z": bool(_resolve_bin("7zip/7z", ("7z", "7zz"))),
            "java": bool(_resolve_bin("java/bin/java", ("java",))),
            "ofd_renderer": bool(_resolve_bin("java/bin/java", ("java",)) and _resolve_ofd_renderer_jar()),
        },
    }


def _format_png_pages_response(fname: str, mode: str, total_pages: int, page_items: list[dict]):
    if mode == "binary":
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in page_items:
                zf.writestr(f"page-{item['page']:04d}.png", base64.b64decode(item["content_base64"]))
        out_zip = zbuf.getvalue()
        stem = Path(fname).stem or "pages"
        quoted = urllib.parse.quote(f"{stem}-pages.zip")
        return Response(
            content=out_zip,
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
        )
    return {
        "ok": True,
        "source_filename": fname,
        "target_format": "png_pages",
        "page_count": total_pages,
        "pages": [dict(p) for p in page_items],
    }


def _format_convert_file_response(fname: str, fmt: str, mode: str, out_bytes: bytes, mime: str):
    out_name = f"{Path(fname).stem or 'converted'}.{fmt}"
    if mode == "json":
        return {
            "ok": True,
            "filename": out_name,
            "mime": mime,
            "size_bytes": len(out_bytes),
            "content_base64": base64.b64encode(out_bytes).decode("ascii"),
        }
    quoted = urllib.parse.quote(out_name)
    return Response(
        content=out_bytes,
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
    )


def _build_ofd_png_pages(bundle: dict, pages_val: str) -> tuple[int, list[dict]]:
    total_pages = int(bundle["page_count"])
    selected = _parse_page_selection(pages_val, total_pages)
    _check_render_page_cap(selected, total_pages)
    by_pno = {p["page"]: p for p in bundle["pages"]}
    from PIL import Image

    page_items = []
    for pno in selected:
        png_raw = by_pno[pno]["png_bytes"]
        with Image.open(io.BytesIO(png_raw)) as im:
            pw, ph = im.size
        page_items.append(
            {
                "page": pno,
                "width": pw,
                "height": ph,
                "mime": "image/png",
                "size_bytes": len(png_raw),
                "content_base64": base64.b64encode(png_raw).decode("ascii"),
            }
        )
    return total_pages, page_items


@app.post("/v1/convert")
async def v1_convert(
    request: Request,
    file: UploadFile | None = _OPTIONAL_FILE,
    target_format: str = Form(default="pdf"),
    dpi: str = Form(default="150"),
    pages: str = Form(default=""),
    response_mode: str = Form(default=""),
):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        fname, raw_bytes, jbody = await _read_input_payload(request, file)
    except OverflowError as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    fmt = str(jbody.get("target_format") or target_format or "pdf").strip().lower().lstrip(".")
    raw_dpi = jbody.get("dpi") if ("dpi" in jbody and jbody.get("dpi") is not None) else dpi
    try:
        dpi_val = _parse_int_param(raw_dpi, 150, "dpi")
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    pages_val = str(jbody.get("pages") if "pages" in jbody else pages or "").strip()
    mode = str(jbody.get("response_mode") or response_mode or ("json" if jbody else "binary")).strip().lower()
    if fmt not in CONVERT_TARGETS:
        return JSONResponse(
            {"error": f"不支持的目标转换格式 '{fmt}'，支持：{sorted(CONVERT_TARGETS)}"},
            status_code=400,
        )
    if not raw_bytes:
        return JSONResponse({"error": "上传文件内容为空"}, status_code=400)

    src_ext = Path(fname).suffix.lower()
    content_sha = await asyncio.to_thread(lambda b: hashlib.sha256(b).hexdigest(), raw_bytes)
    if fmt == "png_pages":
        cache_key = ("convert_png_pages", content_sha, src_ext, dpi_val, pages_val, _effective_max_render_pages())
        cached_png = _cache_get(cache_key)
        if cached_png is not None:
            total_pages, page_items = cached_png
            return await asyncio.to_thread(_format_png_pages_response, fname, mode, total_pages, page_items)
    else:
        cache_key = ("convert_file", content_sha, src_ext, fmt, pages_val)
        cached_file = _cache_get(cache_key)
        if cached_file is not None:
            out_bytes, mime = cached_file
            return await asyncio.to_thread(_format_convert_file_response, fname, fmt, mode, out_bytes, mime)

    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-conv-"))
        try:
            _INFLIGHT += 1
            if fmt == "png_pages":
                if src_ext == ".ofd":
                    bundle = await asyncio.to_thread(_render_ofd_bundle, raw_bytes, tmp_dir, 200)
                    total_pages, page_items = await asyncio.to_thread(_build_ofd_png_pages, bundle, pages_val)
                else:
                    if src_ext == ".pdf":
                        pdf_bytes = raw_bytes
                    elif src_ext in DIRECT_SOFFICE_EXTS:
                        src_file = tmp_dir / fname
                        await asyncio.to_thread(src_file.write_bytes, raw_bytes)
                        pdf_path = await asyncio.to_thread(_soffice_convert, src_file, "pdf", tmp_dir)
                        pdf_bytes = await asyncio.to_thread(pdf_path.read_bytes)
                    else:
                        return JSONResponse({"error": f"不支持将该后缀渲染为页面图像：{src_ext or '(无后缀)'}"}, status_code=400)
                    total_pages, page_items = await asyncio.to_thread(
                        _render_pdf_pages_png, pdf_bytes, dpi_val, pages_val, tmp_dir
                    )
                approx_sz = sum(len(str(it.get("content_base64") or "")) for it in page_items) + 256
                _cache_put(cache_key, (total_pages, [dict(it) for it in page_items]), approx_sz)
                return await asyncio.to_thread(_format_png_pages_response, fname, mode, total_pages, page_items)

            if src_ext == ".ofd":
                if fmt != "pdf":
                    return JSONResponse(
                        {"error": f".ofd 国标版式文档原生支持转换为 'pdf' 或 'png_pages'，不支持直接转为 '{fmt}'"},
                        status_code=400,
                    )
                bundle = await asyncio.to_thread(_render_ofd_bundle, raw_bytes, tmp_dir, 200)
                out_bytes = await asyncio.to_thread(_build_searchable_ofd_pdf, bundle, pages_val)
            elif src_ext == f".{fmt}":
                out_bytes = raw_bytes
            else:
                src_file = tmp_dir / fname
                await asyncio.to_thread(src_file.write_bytes, raw_bytes)
                out_path = await asyncio.to_thread(_soffice_convert, src_file, fmt, tmp_dir)
                out_bytes = await asyncio.to_thread(out_path.read_bytes)

            mime = MIME_MAP.get(fmt, "application/octet-stream")
            _cache_put(cache_key, (out_bytes, mime), len(out_bytes) + 64)
            return await asyncio.to_thread(_format_convert_file_response, fname, fmt, mode, out_bytes, mime)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        except TimeoutError as exc:
            return JSONResponse({"error": str(exc)}, status_code=504)
        except OverflowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)
        except Exception as exc:
            return JSONResponse({"error": f"文档转换失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()


@app.post("/v1/extract")
async def v1_extract(
    request: Request,
    file: UploadFile | None = _OPTIONAL_FILE,
    include_chunks: bool = Form(default=True),
    max_pages: str = Form(default="500"),
):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        fname, raw_bytes, jbody = await _read_input_payload(request, file)
    except OverflowError as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    inc_chunks = bool(jbody.get("include_chunks", include_chunks))
    raw_max_pg = jbody.get("max_pages") if ("max_pages" in jbody and jbody.get("max_pages") is not None) else max_pages
    try:
        max_pg = max(1, min(2000, _parse_int_param(raw_max_pg, 500, "max_pages")))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    src_ext = Path(fname).suffix.lower()
    content_sha = await asyncio.to_thread(lambda b: hashlib.sha256(b).hexdigest(), raw_bytes)
    cache_key = ("extract", content_sha, src_ext, max_pg, inc_chunks)
    cached_ext = _cache_get(cache_key)
    if cached_ext is not None:
        return {"ok": True, "filename": fname, **cached_ext}

    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-ext-"))
        try:
            _INFLIGHT += 1
            res = await asyncio.to_thread(_extract_structured, fname, raw_bytes, tmp_dir, max_pg)
            payload_core = {
                "page_count": res["page_count"],
                "markdown": res["markdown"],
                "tables": res["tables"],
            }
            if inc_chunks:
                payload_core["chunks"] = await asyncio.to_thread(_split_chunks, res["markdown"])
            approx_sz = len(str(payload_core["markdown"]).encode("utf-8")) + len(str(payload_core["tables"]).encode("utf-8")) + 256
            _cache_put(cache_key, payload_core, approx_sz)
            return {
                "ok": True,
                "filename": fname,
                **payload_core,
            }
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        except TimeoutError as exc:
            return JSONResponse({"error": str(exc)}, status_code=504)
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)
        except Exception as exc:
            return JSONResponse({"error": f"文档结构化提取失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()


@app.post("/v1/archive/list")
async def v1_archive_list(
    request: Request,
    file: UploadFile | None = _OPTIONAL_FILE,
):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        fname, raw_bytes, _ = await _read_input_payload(request, file)
    except OverflowError as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-arclist-"))
        try:
            _INFLIGHT += 1
            arc_file = tmp_dir / fname
            await asyncio.to_thread(arc_file.write_bytes, raw_bytes)
            members = await asyncio.to_thread(_list_archive_members, arc_file, tmp_dir)
            return {
                "ok": True,
                "filename": fname,
                "member_count": len(members),
                "members": members,
            }
        except TimeoutError as exc:
            return JSONResponse({"error": str(exc)}, status_code=504)
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)
        except Exception as exc:
            return JSONResponse({"error": f"归档列表读取失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()


@app.post("/v1/archive/extract")
async def v1_archive_extract(
    request: Request,
    file: UploadFile | None = _OPTIONAL_FILE,
    member: str = Form(default=""),
    response_mode: str = Form(default=""),
):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        fname, raw_bytes, jbody = await _read_input_payload(request, file)
    except OverflowError as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    target_member = str(jbody.get("member") or member or "").strip()
    mode = str(jbody.get("response_mode") or response_mode or ("json" if jbody else "binary")).strip().lower()
    try:
        safe_member = _validate_archive_member(target_member)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-arcext-"))
        try:
            _INFLIGHT += 1
            arc_file = tmp_dir / fname
            await asyncio.to_thread(arc_file.write_bytes, raw_bytes)
            extracted = await asyncio.to_thread(_extract_archive_member, arc_file, safe_member, tmp_dir)
            base_name = os.path.basename(safe_member)
            if mode == "json":
                b64_out = await asyncio.to_thread(lambda b: base64.b64encode(b).decode("ascii"), extracted)
                return {
                    "ok": True,
                    "archive": fname,
                    "member": safe_member,
                    "size_bytes": len(extracted),
                    "content_base64": b64_out,
                }
            quoted = urllib.parse.quote(base_name)
            return Response(
                content=extracted,
                media_type="application/octet-stream",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
            )
        except KeyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except OverflowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        except TimeoutError as exc:
            return JSONResponse({"error": str(exc)}, status_code=504)
        except FileNotFoundError as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)
        except Exception as exc:
            return JSONResponse({"error": f"归档成员提取失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()


# ---- 全格式办公文档工具箱扩展端点：PDF/OFD 斜向水印、PDF 多文档混排合并/拆分/删页/旋转、Word GB/T 9704 格式规范清洗与多材料合册 ----


def _coerce_any_to_pdf_bytes(filename: str, raw_bytes: bytes, work_dir: Path, idx: int = 0) -> bytes:
    """将 PDF / OFD / Office / 图片统一转换为标准 PDF 字节流，供水印、混排合并与页码编辑复用。"""
    safe_name = _safe_filename(filename or f"input_{idx}.pdf", f"input_{idx}.pdf")
    ext = Path(safe_name).suffix.lower()
    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF"):
            raise ValueError(f"文件 {safe_name} 不是合法的 PDF 文档")
        return raw_bytes
    if ext == ".ofd":
        bundle = _render_ofd_bundle(raw_bytes, work_dir / f"ofd_{idx}")
        return _build_searchable_ofd_pdf(bundle)
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        try:
            import fitz

            img_doc = fitz.open(stream=raw_bytes, filetype=ext.lstrip("."))
            try:
                return img_doc.convert_to_pdf()
            finally:
                img_doc.close()
        except ImportError:
            from PIL import Image

            with Image.open(io.BytesIO(raw_bytes)) as im:
                rgb_im = im.convert("RGB")
                buf = io.BytesIO()
                rgb_im.save(buf, format="PDF", resolution=150.0)
                return buf.getvalue()
    if ext in DIRECT_SOFFICE_EXTS:
        sub_dir = work_dir / f"lo_{idx}"
        sub_dir.mkdir(parents=True, exist_ok=True)
        src_p = sub_dir / safe_name
        src_p.write_bytes(raw_bytes)
        out_p = _soffice_convert(src_p, "pdf", sub_dir)
        return out_p.read_bytes()
    raise ValueError(f"暂不支持将格式 {ext or '未知'} 转换为 PDF 版式")


def _apply_pdf_watermark_sync(
    filename: str,
    raw_bytes: bytes,
    work_dir: Path,
    *,
    watermark_text: str,
    opacity: float = 0.22,
    angle: float = 32.0,
    font_size: float = 20.0,
    pages_spec: str = "",
) -> tuple[bytes, int]:
    import math

    wm = str(watermark_text or "").strip()
    if not wm:
        raise ValueError("水印文字不能为空")
    eff_opacity = max(0.05, min(0.85, float(opacity or 0.22)))
    eff_angle = max(-85.0, min(85.0, float(angle if angle is not None else 32.0)))
    eff_fsize = max(10.0, min(64.0, float(font_size or 20.0)))

    pdf_bytes = _coerce_any_to_pdf_bytes(filename, raw_bytes, work_dir, 0)
    try:
        import fitz
    except ImportError:
        fitz = None

    if fitz is not None:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            total = doc.page_count
            if total < 1:
                raise ValueError("文档不包含任何有效页面")
            target_pages = (
                set(_parse_page_selection(pages_spec, total))
                if str(pages_spec or "").strip()
                else set(range(1, total + 1))
            )
            for p_idx in range(total):
                if (p_idx + 1) not in target_pages:
                    continue
                page = doc[p_idx]
                rect = page.rect
                step_x = max(180.0, min(320.0, len(wm) * eff_fsize * 1.15 + 70.0))
                step_y = max(130.0, eff_fsize * 6.5)
                y = 72.0
                row_no = 0
                while y < rect.height - 24.0:
                    x_offset = (step_x * 0.45) if (row_no % 2 == 1) else 36.0
                    x = x_offset
                    while x < rect.width - 24.0:
                        pivot = fitz.Point(x, y)
                        page.insert_text(
                            pivot,
                            wm,
                            fontname="china-s",
                            fontsize=eff_fsize,
                            color=(0.38, 0.42, 0.46),
                            fill_opacity=eff_opacity,
                            morph=(pivot, fitz.Matrix(eff_angle)),
                            overlay=True,
                        )
                        x += step_x
                    y += step_y
                    row_no += 1
            _retag_fitz_cjk_font(doc, wm)
            out = doc.tobytes(garbage=3, deflate=True)
            return out, total
        finally:
            doc.close()
    else:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import (
            ArrayObject,
            DecodedStreamObject,
            DictionaryObject,
            FloatObject,
            NameObject,
            NumberObject,
            TextStringObject,
        )

        reader = PdfReader(io.BytesIO(pdf_bytes))
        total = len(reader.pages)
        if total < 1:
            raise ValueError("文档不包含任何有效页面")
        target_pages = (
            set(_parse_page_selection(pages_spec, total))
            if str(pages_spec or "").strip()
            else set(range(1, total + 1))
        )
        writer = PdfWriter()
        rad = math.radians(eff_angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        hex_wm = wm.encode("utf-16-be").hex().upper()
        step_x = max(180.0, min(320.0, len(wm) * eff_fsize * 1.15 + 70.0))
        step_y = max(130.0, eff_fsize * 6.5)

        for idx, orig_p in enumerate(reader.pages):
            pdf_page = writer.add_page(orig_p)
            if (idx + 1) not in target_pages:
                continue
            w_pt = float(pdf_page.mediabox.width or 595.0)
            h_pt = float(pdf_page.mediabox.height or 842.0)

            font_dict = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type0"),
                    NameObject("/BaseFont"): NameObject("/STSong-Light"),
                    NameObject("/Encoding"): NameObject("/Identity-H"),
                    NameObject("/DescendantFonts"): ArrayObject(
                        [
                            DictionaryObject(
                                {
                                    NameObject("/Type"): NameObject("/Font"),
                                    NameObject("/Subtype"): NameObject("/CIDFontType0"),
                                    NameObject("/BaseFont"): NameObject("/STSong-Light"),
                                    NameObject("/CIDSystemInfo"): DictionaryObject(
                                        {
                                            NameObject("/Registry"): TextStringObject("Adobe"),
                                            NameObject("/Ordering"): TextStringObject("GB1"),
                                            NameObject("/Supplement"): NumberObject(5),
                                        }
                                    ),
                                }
                            )
                        ]
                    ),
                }
            )
            cmap = _unicode_tounicode_cmap(wm)
            if cmap:
                tu_stream = DecodedStreamObject()
                tu_stream.set_data(cmap)
                font_dict[NameObject("/ToUnicode")] = writer._add_object(tu_stream)
            gs_dict = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/ExtGState"),
                    NameObject("/ca"): FloatObject(eff_opacity),
                    NameObject("/CA"): FloatObject(eff_opacity),
                }
            )
            res_dict = pdf_page.get("/Resources") or DictionaryObject()
            font_map = res_dict.get("/Font") or DictionaryObject()
            font_map[NameObject("/FDshWm")] = writer._add_object(font_dict)
            res_dict[NameObject("/Font")] = font_map
            gs_map = res_dict.get("/ExtGState") or DictionaryObject()
            gs_map[NameObject("/GSDshWm")] = writer._add_object(gs_dict)
            res_dict[NameObject("/ExtGState")] = gs_map
            pdf_page[NameObject("/Resources")] = res_dict

            ops = ["q", "/GSDshWm gs", "0.38 0.42 0.46 rg", "BT"]
            y = 72.0
            row_no = 0
            while y < h_pt - 24.0:
                x = (step_x * 0.45) if (row_no % 2 == 1) else 36.0
                while x < w_pt - 24.0:
                    ops.append(
                        f"/FDshWm {eff_fsize:.2f} Tf {cos_a:.4f} {sin_a:.4f} {-sin_a:.4f} {cos_a:.4f} {x:.2f} {y:.2f} Tm <{hex_wm}> Tj"
                    )
                    x += step_x
                y += step_y
                row_no += 1
            ops.extend(["ET", "Q"])
            wm_stream = DecodedStreamObject()
            wm_stream.set_data(("\n".join(ops) + "\n").encode("ascii"))
            wm_ref = writer._add_object(wm_stream)
            orig_contents = pdf_page.get("/Contents")
            if isinstance(orig_contents, ArrayObject):
                orig_contents.append(wm_ref)
                pdf_page[NameObject("/Contents")] = orig_contents
            elif orig_contents is not None:
                pdf_page[NameObject("/Contents")] = ArrayObject([orig_contents, wm_ref])
            else:
                pdf_page[NameObject("/Contents")] = wm_ref

        out_buf = io.BytesIO()
        writer.write(out_buf)
        return out_buf.getvalue(), total


def _manipulate_pdf_sync(body: dict, work_dir: Path) -> tuple[bytes, int, str]:
    op = str(body.get("operation") or "").strip().lower()
    if op not in {"merge", "split", "delete_pages", "rotate"}:
        raise ValueError("operation 仅支持 merge / split / delete_pages / rotate")

    try:
        import fitz
    except ImportError:
        fitz = None

    if fitz is not None:
        if op == "merge":
            raw_files = body.get("files")
            if not isinstance(raw_files, list) or len(raw_files) < 2:
                raise ValueError("多文档合并至少需要选择 2 份文档")
            if len(raw_files) > 40:
                raise ValueError("单次最多合并 40 份文档")
            merged_doc = fitz.open()
            try:
                for idx, item in enumerate(raw_files):
                    if not isinstance(item, dict):
                        continue
                    fn = _safe_filename(str(item.get("filename") or f"doc_{idx + 1}.pdf"))
                    b64 = str(item.get("content_base64") or "").strip()
                    if not b64:
                        raise ValueError(f"第 {idx + 1} 份文件缺少内容")
                    raw_b = base64.b64decode(b64)
                    if len(raw_b) > MAX_FILE_BYTES:
                        raise OverflowError(f"文件 {fn} 超过最大允许大小 {MAX_FILE_MB}MB")
                    pdf_b = _coerce_any_to_pdf_bytes(fn, raw_b, work_dir, idx)
                    part_doc = fitz.open(stream=pdf_b, filetype="pdf")
                    try:
                        merged_doc.insert_pdf(part_doc)
                    finally:
                        part_doc.close()
                if merged_doc.page_count < 1:
                    raise ValueError("合并后无有效页面")
                out_name = _safe_filename(str(body.get("output_filename") or "合并文档.pdf"), "合并文档.pdf")
                if not out_name.lower().endswith(".pdf"):
                    out_name += ".pdf"
                return merged_doc.tobytes(garbage=3, deflate=True), merged_doc.page_count, out_name
            finally:
                merged_doc.close()

        fn, b64 = _resolve_single_doc_payload(body, "document.pdf")
        raw_b = base64.b64decode(b64)
        if len(raw_b) > MAX_FILE_BYTES:
            raise OverflowError(f"文件超过最大允许大小 {MAX_FILE_MB}MB")
        pdf_b = _coerce_any_to_pdf_bytes(fn, raw_b, work_dir, 0)
        stem = Path(fn).stem

        src_doc = fitz.open(stream=pdf_b, filetype="pdf")
        try:
            total = src_doc.page_count
            if total < 1:
                raise ValueError("原文档不包含任何有效页面")
            pages_spec = str(body.get("pages") or "").strip()

            if op == "split":
                if not pages_spec:
                    raise ValueError("请指定要提取拆分的页码范围（例如 1-3 或 1,3,5）")
                selected = _parse_page_selection(pages_spec, total)
                out_doc = fitz.open()
                try:
                    for pno in selected:
                        out_doc.insert_pdf(src_doc, from_page=pno - 1, to_page=pno - 1)
                    return out_doc.tobytes(garbage=3, deflate=True), out_doc.page_count, f"{stem}-拆分提取.pdf"
                finally:
                    out_doc.close()

            if op == "delete_pages":
                if not pages_spec:
                    raise ValueError("请指定要删除的页码（例如 2 或 3-5）")
                to_del = set(_parse_page_selection(pages_spec, total))
                keep_indices = [i for i in range(total) if (i + 1) not in to_del]
                if not keep_indices:
                    raise ValueError("不能删除全部页面，请至少保留 1 页")
                src_doc.select(keep_indices)
                return src_doc.tobytes(garbage=3, deflate=True), src_doc.page_count, f"{stem}-已删页.pdf"

            angle = int(body.get("angle") or 90)
            if angle not in {90, 180, 270, -90}:
                raise ValueError("旋转角度仅支持 90 / 180 / 270 度")
            norm_angle = angle % 360
            selected = set(_parse_page_selection(pages_spec, total)) if pages_spec else set(range(1, total + 1))
            for pno in selected:
                pg = src_doc[pno - 1]
                pg.set_rotation((pg.rotation + norm_angle) % 360)
            return src_doc.tobytes(garbage=3, deflate=True), src_doc.page_count, f"{stem}-已旋转.pdf"
        finally:
            src_doc.close()
    else:
        from pypdf import PdfReader, PdfWriter

        if op == "merge":
            raw_files = body.get("files")
            if not isinstance(raw_files, list) or len(raw_files) < 2:
                raise ValueError("多文档合并至少需要选择 2 份文档")
            if len(raw_files) > 40:
                raise ValueError("单次最多合并 40 份文档")
            writer = PdfWriter()
            for idx, item in enumerate(raw_files):
                if not isinstance(item, dict):
                    continue
                fn = _safe_filename(str(item.get("filename") or f"doc_{idx + 1}.pdf"))
                b64 = str(item.get("content_base64") or "").strip()
                if not b64:
                    raise ValueError(f"第 {idx + 1} 份文件缺少内容")
                raw_b = base64.b64decode(b64)
                if len(raw_b) > MAX_FILE_BYTES:
                    raise OverflowError(f"文件 {fn} 超过最大允许大小 {MAX_FILE_MB}MB")
                pdf_b = _coerce_any_to_pdf_bytes(fn, raw_b, work_dir, idx)
                rd = PdfReader(io.BytesIO(pdf_b))
                for pg in rd.pages:
                    writer.add_page(pg)
            if len(writer.pages) < 1:
                raise ValueError("合并后无有效页面")
            out_name = _safe_filename(str(body.get("output_filename") or "合并文档.pdf"), "合并文档.pdf")
            if not out_name.lower().endswith(".pdf"):
                out_name += ".pdf"
            buf = io.BytesIO()
            writer.write(buf)
            return buf.getvalue(), len(writer.pages), out_name

        fn, b64 = _resolve_single_doc_payload(body, "document.pdf")
        raw_b = base64.b64decode(b64)
        if len(raw_b) > MAX_FILE_BYTES:
            raise OverflowError(f"文件超过最大允许大小 {MAX_FILE_MB}MB")
        pdf_b = _coerce_any_to_pdf_bytes(fn, raw_b, work_dir, 0)
        stem = Path(fn).stem
        rd = PdfReader(io.BytesIO(pdf_b))
        total = len(rd.pages)
        if total < 1:
            raise ValueError("原文档不包含任何有效页面")
        pages_spec = str(body.get("pages") or "").strip()
        writer = PdfWriter()

        if op == "split":
            if not pages_spec:
                raise ValueError("请指定要提取拆分的页码范围（例如 1-3 或 1,3,5）")
            for pno in _parse_page_selection(pages_spec, total):
                writer.add_page(rd.pages[pno - 1])
            buf = io.BytesIO()
            writer.write(buf)
            return buf.getvalue(), len(writer.pages), f"{stem}-拆分提取.pdf"

        if op == "delete_pages":
            if not pages_spec:
                raise ValueError("请指定要删除的页码（例如 2 或 3-5）")
            to_del = set(_parse_page_selection(pages_spec, total))
            for i in range(total):
                if (i + 1) not in to_del:
                    writer.add_page(rd.pages[i])
            if len(writer.pages) < 1:
                raise ValueError("不能删除全部页面，请至少保留 1 页")
            buf = io.BytesIO()
            writer.write(buf)
            return buf.getvalue(), len(writer.pages), f"{stem}-已删页.pdf"

        angle = int(body.get("angle") or 90)
        if angle not in {90, 180, 270, -90}:
            raise ValueError("旋转角度仅支持 90 / 180 / 270 度")
        norm_angle = angle % 360
        selected = set(_parse_page_selection(pages_spec, total)) if pages_spec else set(range(1, total + 1))
        for i, pg in enumerate(rd.pages):
            added = writer.add_page(pg)
            if (i + 1) in selected:
                added.rotate(norm_angle)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue(), len(writer.pages), f"{stem}-已旋转.pdf"


_CN_L1_HEADING_RE = re.compile(r"^[一二三四五六七八九十百]+、\s*\S+")
_CN_L2_HEADING_RE = re.compile(r"^[（(][一二三四五六七八九十百]+[)）]\s*\S+")
_CN_L3_HEADING_RE = re.compile(r"^\d+[\.．]\s*\S+")
_CN_L4_HEADING_RE = re.compile(r"^[（(]\d+[)）]\s*\S+")
_TABLE_CAPTION_LINE_RE = re.compile(r"^表\s*[\d一二三四五六七八九十A-Za-z\-]+(?:\s+.+)?$")
_ATT_LIST_HEAD_RE = re.compile(r"^附件[：:]\s*(.+)$")
_ATT_LIST_CONT_RE = re.compile(r"^(\d+)[\.．]\s*(.+)$")
_ATT_PAGE_LABEL_RE = re.compile(r"^附件(?:\s*\d+)?[：:]?\s*$")
_DATE_LINE_RE = re.compile(r"^(?:20\d{2}|19\d{2})年\d{1,2}月\d{1,2}日$")
_NUM_CELL_RE = re.compile(r"^\d+(?:\.\d+)?$")
_MD_HDR_LINE_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$")


def _oxml_el(tag: str, **attrs):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    el = OxmlElement("w:" + tag)
    for k, v in attrs.items():
        el.set(qn("w:" + k), str(v))
    return el


def _set_run_cjk_font(run, font_cn: str, size_pt: float, *, bold: bool = False) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    run.font.name = font_cn
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = False
    run.font.color.rgb = RGBColor(0, 0, 0)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    for k in list(rfonts.attrib):
        if "Theme" in k or "theme" in k:
            del rfonts.attrib[k]
    for k in ("ascii", "hAnsi", "eastAsia", "cs"):
        rfonts.set(qn("w:" + k), font_cn)
    rfonts.set(qn("w:hint"), "eastAsia")
    half_pt = str(int(round(size_pt * 2)))
    for sz_tag in ("sz", "szCs"):
        sz_el = rpr.find(qn("w:" + sz_tag))
        if sz_el is None:
            rpr.append(_oxml_el(sz_tag, val=half_pt))
        else:
            sz_el.set(qn("w:val"), half_pt)


def _set_gbt_para(
    p,
    *,
    indent_chars: float = 2.0,
    left_chars: float = 0.0,
    align: str = "justify",
    line_pt: float = 29.0,
    single_line: bool = False,
    body_pt: float = 16.0,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml.ns import qn
    from docx.shared import Pt

    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    if single_line:
        pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    else:
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(line_pt)
    pf.widow_control = False
    pf.first_line_indent = Pt(body_pt * indent_chars) if indent_chars else Pt(0)
    pf.left_indent = Pt(body_pt * left_chars) if left_chars else Pt(0)
    p.alignment = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }[align]
    ppr = p._p.get_or_add_pPr()
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = _oxml_el("ind")
        ppr.append(ind)
    ind.set(qn("w:firstLineChars"), str(int(round(indent_chars * 100))))
    ind.set(qn("w:firstLine"), str(int(round(body_pt * indent_chars * 20))))
    if left_chars:
        ind.set(qn("w:leftChars"), str(int(round(left_chars * 100))))
        ind.set(qn("w:left"), str(int(round(body_pt * left_chars * 20))))
    else:
        for attr in ("leftChars", "startChars"):
            if qn("w:" + attr) in ind.attrib:
                del ind.attrib[qn("w:" + attr)]
    if ppr.find(qn("w:snapToGrid")) is None:
        ppr.append(_oxml_el("snapToGrid", val="0"))


_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _safe_xml_str(value: object) -> str:
    return _XML_CTRL_RE.sub("", str(value if value is not None else ""))


def _cn_num_str(n: int) -> str:
    digits = ("", "一", "二", "三", "四", "五", "六", "七", "八", "九")
    if n <= 0:
        return str(n)
    if n <= 10:
        return "十" if n == 10 else digits[n]
    if n < 20:
        return "十" + digits[n - 10]
    if n < 100:
        return digits[n // 10] + "十" + (digits[n % 10] if n % 10 else "")
    return str(n)


def _decode_bounded_b64(b64: str, max_bytes: int) -> bytes:
    if len(b64) > (max_bytes * 4) // 3 + 16:
        raise OverflowError(f"输入文件体积超过上限（{max_bytes // (1024 * 1024)} MB）")
    raw = base64.b64decode(b64)
    if len(raw) > max_bytes:
        raise OverflowError(f"输入文件体积超过上限（{max_bytes // (1024 * 1024)} MB）")
    return raw


def _apply_gbt9704_page_setup(doc) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    for border in list(doc.styles.element.iter(qn("w:pBdr"))):
        border.getparent().remove(border)
    if doc.settings.element.find(qn("w:updateFields")) is None:
        doc.settings.element.append(_oxml_el("updateFields", val="true"))
    doc.settings.odd_and_even_pages_header_footer = True
    for sec in doc.sections:
        sec.different_first_page_header_footer = False
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(37)
        sec.bottom_margin = Mm(35)
        sec.left_margin = Mm(28)
        sec.right_margin = Mm(26)
        sec.header_distance = Mm(15)
        sec.footer_distance = Mm(25)
        sectpr = sec._sectPr
        old_grid = sectpr.find(qn("w:docGrid"))
        if old_grid is not None:
            sectpr.remove(old_grid)
        sectpr.append(_oxml_el("docGrid", type="linesAndChars", linePitch="579", charSpace="-1025"))
        for footer, alignment in ((sec.footer, "right"), (sec.even_page_footer, "left")):
            for extra_p in list(footer.paragraphs[1:]):
                par = extra_p._element.getparent()
                if par is not None:
                    par.remove(extra_p._element)
            fp = footer.paragraphs[0]
            fp.clear()
            _set_gbt_para(fp, indent_chars=0, align=alignment, line_pt=18.0)
            fp.paragraph_format.left_indent = Pt(14.0 if alignment == "left" else 0.0)
            fp.paragraph_format.right_indent = Pt(14.0 if alignment == "right" else 0.0)
            for piece in ("— ", None, " —"):
                run = fp.add_run()
                _set_run_cjk_font(run, "宋体", 14.0, bold=False)
                if piece is not None:
                    run.text = piece
                else:
                    run._r.append(_oxml_el("fldChar", fldCharType="begin"))
                    instr = _oxml_el("instrText")
                    instr.set(qn("xml:space"), "preserve")
                    instr.text = " PAGE "
                    run._r.append(instr)
                    run._r.append(_oxml_el("fldChar", fldCharType="separate"))
                    run._r.append(_oxml_el("fldChar", fldCharType="end"))


def _style_gbt_table(tbl) -> None:
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.shared import Mm

    total_mm = 156.0  # A4 210 - left 28 - right 26
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tblpr = tbl._tbl.tblPr
    if tblpr is None:
        tblpr = _oxml_el("tblPr")
        tbl._tbl.insert(0, tblpr)
    for tag in ("tblW", "tblLayout", "tblCellMar"):
        old = tblpr.find(qn("w:" + tag))
        if old is not None:
            tblpr.remove(old)
    tblpr.append(_oxml_el("tblW", w=str(int(round(total_mm * 1440 / 25.4))), type="dxa"))
    tblpr.append(_oxml_el("tblLayout", type="fixed"))
    mar = _oxml_el("tblCellMar")
    mar.append(_oxml_el("top", w="0", type="dxa"))
    mar.append(_oxml_el("left", w="108", type="dxa"))
    mar.append(_oxml_el("bottom", w="0", type="dxa"))
    mar.append(_oxml_el("right", w="108", type="dxa"))
    tblpr.append(mar)

    ncols = len(tbl.columns) if tbl.rows else 0
    col_mm_list: list[float] = []
    if ncols > 0:
        existing_w = [float(c.width.mm) if c.width else 0.0 for c in tbl.columns]
        if sum(existing_w) > 0:
            scale = total_mm / sum(existing_w)
            col_mm_list = [max(10.0, w * scale) for w in existing_w]
            re_scale = total_mm / sum(col_mm_list)
            col_mm_list = [w * re_scale for w in col_mm_list]
        else:
            col_mm_list = [total_mm / ncols] * ncols
        for col, w_mm in zip(tbl.columns, col_mm_list):
            col.width = Mm(w_mm)

    first_hdr = _safe_xml_str(tbl.rows[0].cells[0].text).strip() if tbl.rows and tbl.rows[0].cells else ""
    first_col_center = first_hdr in ("序号", "编号", "项次") or (
        len(tbl.rows) > 1
        and all(
            (not _safe_xml_str(r.cells[0].text).strip()) or bool(_NUM_CELL_RE.match(_safe_xml_str(r.cells[0].text).strip()))
            for r in tbl.rows[1:]
            if r.cells
        )
    )
    seen_tcs: set[int] = set()
    for r_idx, row in enumerate(tbl.rows):
        trpr = row._tr.get_or_add_trPr()
        if trpr.find(qn("w:cantSplit")) is None:
            trpr.append(_oxml_el("cantSplit"))
        if r_idx == 0 and trpr.find(qn("w:tblHeader")) is None:
            trpr.append(_oxml_el("tblHeader"))
        for c_idx, cell in enumerate(row.cells):
            tc_id = id(cell._tc)
            if tc_id in seen_tcs:
                continue
            seen_tcs.add(tc_id)
            if c_idx < len(col_mm_list):
                cell.width = Mm(col_mm_list[c_idx])
            tcpr = cell._tc.get_or_add_tcPr()
            old_bdr = tcpr.find(qn("w:tcBorders"))
            if old_bdr is not None:
                tcpr.remove(old_bdr)
            bdr = _oxml_el("tcBorders")
            for side in ("top", "left", "bottom", "right"):
                bdr.append(_oxml_el(side, val="single", sz="4", space="0", color="000000"))
            tcpr.append(bdr)
            old_shd = tcpr.find(qn("w:shd"))
            if old_shd is not None:
                tcpr.remove(old_shd)
            if r_idx == 0:
                tcpr.append(_oxml_el("shd", val="clear", color="auto", fill="D7D7D7"))
            for cp in cell.paragraphs:
                txt_c = _safe_xml_str(cp.text).strip()
                cp.clear()
                align_c = "center" if (r_idx == 0 or (c_idx == 0 and first_col_center)) else "left"
                _set_gbt_para(cp, indent_chars=0, align=align_c, single_line=True)
                cp.paragraph_format.keep_with_next = r_idx == 0
                r_c = cp.add_run(txt_c)
                _set_run_cjk_font(r_c, "方正仿宋_GBK", 14.0, bold=(r_idx == 0))


def _coerce_input_to_docx_path(filename: str, raw_bytes: bytes, work_dir: Path, idx: int = 0) -> Path:
    import docx

    safe_name = _safe_filename(filename or f"doc_{idx}.docx", f"doc_{idx}.docx")
    ext = Path(safe_name).suffix.lower()
    sub = work_dir / f"w_{idx}"
    sub.mkdir(parents=True, exist_ok=True)
    if ext == ".docx":
        p = sub / safe_name
        p.write_bytes(raw_bytes)
        return p
    if ext in {".doc", ".rtf", ".odt", ".html", ".htm"}:
        src_p = sub / safe_name
        src_p.write_bytes(raw_bytes)
        return _soffice_convert(src_p, "docx", sub)
    if ext in {".md", ".txt"}:
        try:
            text_str = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text_str = raw_bytes.decode("gb18030", errors="replace")
        d = docx.Document()
        lines = text_str.splitlines()
        if lines and lines[0].strip() == "---":
            for j in range(1, min(len(lines), 40)):
                if lines[j].strip() == "---":
                    lines = lines[j + 1 :]
                    break
        i = 0
        in_fence = False
        while i < len(lines):
            ln = _safe_xml_str(lines[i]).strip()
            if not ln:
                i += 1
                continue
            if ln.startswith("```") or ln.startswith("~~~"):
                in_fence = not in_fence
                i += 1
                continue
            if in_fence:
                d.add_paragraph(ln)
                i += 1
                continue
            if ln.startswith("|") and "|" in ln[1:] and i + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
                hdr = [_safe_xml_str(c).strip() for c in ln.strip("|").split("|")]
                rows = []
                i += 2
                while i < len(lines) and lines[i].strip().startswith("|"):
                    r_cells = [_safe_xml_str(c).strip() for c in lines[i].strip().strip("|").split("|")]
                    if len(r_cells) < len(hdr):
                        r_cells += [""] * (len(hdr) - len(r_cells))
                    rows.append(r_cells[: len(hdr)])
                    i += 1
                t = d.add_table(rows=1 + len(rows), cols=len(hdr))
                for ci, hv in enumerate(hdr):
                    t.cell(0, ci).text = hv
                for ri, rv in enumerate(rows, start=1):
                    for ci, cv in enumerate(rv):
                        t.cell(ri, ci).text = cv
                continue
            m = _MD_HDR_LINE_RE.match(ln)
            if m:
                lvl = min(4, len(m.group(1)))
                clean_h = re.sub(r"\*\*(.+?)\*\*", r"\1", m.group(2).strip()).strip()
                if clean_h:
                    d.add_heading(clean_h, level=lvl)
            else:
                unb = re.sub(r"^\s*[-*+]\s+", "", ln).strip()
                if not unb:
                    i += 1
                    continue
                if "**" in unb:
                    p_md = d.add_paragraph()
                    pos = 0
                    wrote = False
                    for bm in re.finditer(r"\*\*(.+?)\*\*", unb):
                        if bm.start() > pos:
                            p_md.add_run(unb[pos : bm.start()])
                            wrote = True
                        r_b = p_md.add_run(bm.group(1))
                        r_b.bold = True
                        wrote = True
                        pos = bm.end()
                    if pos < len(unb):
                        p_md.add_run(unb[pos:])
                        wrote = True
                    if not wrote:
                        p_md.add_run(unb)
                else:
                    d.add_paragraph(unb)
            i += 1
        out_p = sub / f"{Path(safe_name).stem}.docx"
        d.save(str(out_p))
        return out_p
    raise ValueError(f"暂不支持对格式 {ext or '未知'} 执行 Word 排版处理")


def _extract_mixed_bold_runs(p) -> list[tuple[str, bool]]:
    segs: list[tuple[str, bool]] = []
    for r in p.runs:
        rt = _safe_xml_str(r.text or "")
        if not rt:
            continue
        is_b = bool(r.bold)
        if segs and segs[-1][1] == is_b:
            segs[-1] = (segs[-1][0] + rt, is_b)
        else:
            segs.append((rt, is_b))
    if len(segs) > 1 and any(b for _, b in segs) and any(not b for _, b in segs):
        cleaned = [(t.replace("\u3000", " "), b) for t, b in segs if t.replace("\u3000", " ").strip()]
        if cleaned:
            cleaned[0] = (cleaned[0][0].lstrip(), cleaned[0][1])
            cleaned[-1] = (cleaned[-1][0].rstrip(), cleaned[-1][1])
            return [(t, b) for t, b in cleaned if t]
    return []


def _insert_blank_after_para(p) -> None:
    from docx.oxml import OxmlElement
    from docx.text.paragraph import Paragraph

    new_p_el = OxmlElement("w:p")
    p._element.addnext(new_p_el)
    new_p = Paragraph(new_p_el, p._parent)
    _set_gbt_para(new_p, indent_chars=2, align="justify", line_pt=29.0)
    _set_run_cjk_font(new_p.add_run(""), "方正仿宋_GBK", 16.0, bold=False)


def _clean_or_merge_word_sync(body: dict, work_dir: Path) -> tuple[bytes, str]:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    op = str(body.get("operation") or "gbt9704_clean").strip().lower()
    if op not in {"gbt9704_clean", "merge_docx"}:
        raise ValueError("operation 仅支持 gbt9704_clean / merge_docx")

    if op == "gbt9704_clean":
        fn, b64 = _resolve_single_doc_payload(body, "公文材料.docx")
        raw_b = _decode_bounded_b64(b64, MAX_FILE_BYTES)
        docx_path = _coerce_input_to_docx_path(fn, raw_b, work_dir, 0)
        doc = docx.Document(str(docx_path))
        _apply_gbt9704_page_setup(doc)

        seen_title = False
        in_att_list = False
        expect_att_title = False
        blank_streak = 0
        to_remove = []
        titles_needing_gap: list = []
        paras = list(doc.paragraphs)
        for p_idx, p in enumerate(paras):
            raw_txt = _safe_xml_str(p.text or "").replace("\u3000", " ").strip()
            if not raw_txt:
                has_media = (
                    p._element.find(".//" + qn("w:drawing")) is not None
                    or p._element.find(".//" + qn("w:pict")) is not None
                    or p._element.find(".//" + qn("w:br")) is not None
                )
                if has_media:
                    blank_streak = 0
                    continue
                blank_streak += 1
                if blank_streak > 1 or not seen_title:
                    to_remove.append(p)
                else:
                    _set_gbt_para(p, indent_chars=2, align="justify", line_pt=29.0)
                continue
            blank_streak = 0
            style_name = str(getattr(p.style, "name", "") or "").lower()
            orig_align = p.alignment
            mixed_bold = _extract_mixed_bold_runs(p)

            is_main_title = (
                (not seen_title)
                and ("title" in style_name or "heading 1" in style_name or len(raw_txt) <= 46)
                and not _CN_L1_HEADING_RE.match(raw_txt)
                and not _CN_L2_HEADING_RE.match(raw_txt)
                and not _ATT_LIST_HEAD_RE.match(raw_txt)
                and not _ATT_PAGE_LABEL_RE.match(raw_txt)
                and not _TABLE_CAPTION_LINE_RE.match(raw_txt)
            )
            next_is_blank = (
                p_idx + 1 < len(paras)
                and not _safe_xml_str(paras[p_idx + 1].text or "").replace("\u3000", " ").strip()
            )

            p.clear()
            if expect_att_title:
                expect_att_title = False
                in_att_list = False
                _set_gbt_para(p, indent_chars=0, align="center", line_pt=28.0)
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正小标宋_GBK", 22.0, bold=False)
                if not next_is_blank:
                    titles_needing_gap.append(p)
            elif is_main_title:
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=0, align="center", line_pt=28.0)
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正小标宋_GBK", 22.0, bold=False)
                if not next_is_blank:
                    titles_needing_gap.append(p)
            elif _ATT_PAGE_LABEL_RE.match(raw_txt):
                seen_title = True
                in_att_list = False
                expect_att_title = True
                _set_gbt_para(p, indent_chars=0, align="left", line_pt=29.0)
                p.paragraph_format.page_break_before = True
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正黑体_GBK", 16.0, bold=False)
            elif _ATT_LIST_HEAD_RE.match(raw_txt):
                seen_title = True
                in_att_list = True
                _set_gbt_para(p, indent_chars=2, align="left", line_pt=29.0)
                _set_run_cjk_font(p.add_run(raw_txt), "方正仿宋_GBK", 16.0, bold=False)
            elif in_att_list and _ATT_LIST_CONT_RE.match(raw_txt) and len(raw_txt) <= 80:
                _set_gbt_para(p, indent_chars=2, left_chars=3, align="left", line_pt=29.0)
                _set_run_cjk_font(p.add_run(raw_txt), "方正仿宋_GBK", 16.0, bold=False)
            elif _TABLE_CAPTION_LINE_RE.match(raw_txt):
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=0, align="center", line_pt=29.0)
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正仿宋_GBK", 16.0, bold=False)
            elif _CN_L1_HEADING_RE.match(raw_txt) or ("heading 1" in style_name and not _CN_L2_HEADING_RE.match(raw_txt)):
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=2, align="justify", line_pt=29.0)
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正黑体_GBK", 16.0, bold=False)
            elif _CN_L2_HEADING_RE.match(raw_txt) or "heading 2" in style_name:
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=2, align="justify", line_pt=29.0)
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正楷体_GBK", 16.0, bold=False)
            elif _CN_L3_HEADING_RE.match(raw_txt) or _CN_L4_HEADING_RE.match(raw_txt) or "heading 3" in style_name or "heading 4" in style_name:
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=2, align="justify", line_pt=29.0)
                p.paragraph_format.keep_with_next = True
                _set_run_cjk_font(p.add_run(raw_txt), "方正仿宋_GBK", 16.0, bold=False)
            elif orig_align == WD_ALIGN_PARAGRAPH.RIGHT or _DATE_LINE_RE.match(raw_txt):
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=0, align="right", line_pt=29.0)
                _set_run_cjk_font(p.add_run(raw_txt), "方正仿宋_GBK", 16.0, bold=False)
            else:
                seen_title = True
                in_att_list = False
                _set_gbt_para(p, indent_chars=2, align="justify", line_pt=29.0)
                if mixed_bold:
                    for seg_t, seg_b in mixed_bold:
                        _set_run_cjk_font(p.add_run(seg_t), "方正仿宋_GBK", 16.0, bold=seg_b)
                else:
                    _set_run_cjk_font(p.add_run(raw_txt), "方正仿宋_GBK", 16.0, bold=False)

        for p_gap in titles_needing_gap:
            _insert_blank_after_para(p_gap)

        for p_rm in to_remove:
            parent = p_rm._element.getparent()
            if parent is not None:
                parent.remove(p_rm._element)

        for tbl in doc.tables:
            _style_gbt_table(tbl)

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue(), f"{Path(fn).stem}-国网公文版.docx"

    raw_files = body.get("files")
    if not isinstance(raw_files, list) or len(raw_files) < 2:
        raise ValueError("多材料合册至少需要选择 2 份 Word 或 Markdown 文件")
    if len(raw_files) > 30:
        raise ValueError("单次最多合册 30 份材料")
    book_title = _safe_xml_str(body.get("title") or "综合材料汇编").strip()[:120] or "综合材料汇编"

    out_doc = docx.Document()
    _apply_gbt9704_page_setup(out_doc)

    p_title = out_doc.add_paragraph()
    _set_gbt_para(p_title, indent_chars=0, align="center", line_pt=28.0)
    p_title.paragraph_format.keep_with_next = True
    _set_run_cjk_font(p_title.add_run(book_title), "方正小标宋_GBK", 22.0)
    p_blank = out_doc.add_paragraph()
    _set_gbt_para(p_blank, indent_chars=2, align="justify", line_pt=29.0)
    _set_run_cjk_font(p_blank.add_run(""), "方正仿宋_GBK", 16.0)

    parsed_docs: list[tuple[str, object]] = []
    total_raw_bytes = 0
    max_total_bytes = MAX_FILE_BYTES * 3
    for idx, item in enumerate(raw_files):
        if not isinstance(item, dict):
            raise ValueError(f"第 {idx + 1} 份文件描述格式非法")
        fn = _safe_filename(str(item.get("filename") or f"分稿_{idx + 1}.docx"))
        b64 = str(item.get("content_base64") or "").strip()
        if not b64:
            raise ValueError(f"第 {idx + 1} 份文件缺少内容")
        raw_b = _decode_bounded_b64(b64, MAX_FILE_BYTES)
        total_raw_bytes += len(raw_b)
        if total_raw_bytes > max_total_bytes:
            raise OverflowError("合册文件累计体积超过上限")
        p_dx = _coerce_input_to_docx_path(fn, raw_b, work_dir, idx)
        sec_title = _safe_xml_str(Path(fn).stem).strip() or f"分稿_{idx + 1}"
        parsed_docs.append((sec_title, docx.Document(str(p_dx))))

    if len(parsed_docs) < 2:
        raise ValueError("多材料合册至少需要 2 份有效文件")

    p_toc_hdr = out_doc.add_paragraph()
    _set_gbt_para(p_toc_hdr, indent_chars=0, align="center", line_pt=29.0)
    _set_run_cjk_font(p_toc_hdr.add_run("目　录"), "方正黑体_GBK", 16.0)
    for idx, (sec_title, _) in enumerate(parsed_docs, start=1):
        num_lbl = _cn_num_str(idx)
        p_item = out_doc.add_paragraph()
        _set_gbt_para(p_item, indent_chars=2, align="left", line_pt=29.0)
        _set_run_cjk_font(p_item.add_run(f"{num_lbl}、{sec_title}"), "方正仿宋_GBK", 16.0)

    for idx, (sec_title, sub_doc) in enumerate(parsed_docs, start=1):
        num_lbl = _cn_num_str(idx)
        p_sec = out_doc.add_paragraph()
        _set_gbt_para(p_sec, indent_chars=2, align="justify", line_pt=29.0)
        p_sec.paragraph_format.page_break_before = True
        p_sec.paragraph_format.keep_with_next = True
        _set_run_cjk_font(p_sec.add_run(f"{num_lbl}、{sec_title}"), "方正黑体_GBK", 16.0)

        in_att = False
        for child in sub_doc.element.body.iterchildren():  # type: ignore[attr-defined]
            if isinstance(child, CT_P):
                sp = Paragraph(child, sub_doc)
                t_s = _safe_xml_str(sp.text or "").replace("\u3000", " ").strip()
                if not t_s:
                    continue
                st_name = str(getattr(sp.style, "name", "") or "").lower()
                mixed_b = _extract_mixed_bold_runs(sp)
                np = out_doc.add_paragraph()
                if _ATT_LIST_HEAD_RE.match(t_s):
                    in_att = True
                    _set_gbt_para(np, indent_chars=2, align="left", line_pt=29.0)
                    _set_run_cjk_font(np.add_run(t_s), "方正仿宋_GBK", 16.0)
                elif in_att and _ATT_LIST_CONT_RE.match(t_s) and len(t_s) <= 80:
                    _set_gbt_para(np, indent_chars=2, left_chars=3, align="left", line_pt=29.0)
                    _set_run_cjk_font(np.add_run(t_s), "方正仿宋_GBK", 16.0)
                elif _TABLE_CAPTION_LINE_RE.match(t_s):
                    in_att = False
                    _set_gbt_para(np, indent_chars=0, align="center", line_pt=29.0)
                    np.paragraph_format.keep_with_next = True
                    _set_run_cjk_font(np.add_run(t_s), "方正仿宋_GBK", 16.0)
                elif _CN_L1_HEADING_RE.match(t_s) or _CN_L2_HEADING_RE.match(t_s) or "heading 1" in st_name or "heading 2" in st_name:
                    in_att = False
                    _set_gbt_para(np, indent_chars=2, align="justify", line_pt=29.0)
                    np.paragraph_format.keep_with_next = True
                    _set_run_cjk_font(np.add_run(t_s), "方正楷体_GBK", 16.0)
                elif _CN_L3_HEADING_RE.match(t_s) or _CN_L4_HEADING_RE.match(t_s) or "heading 3" in st_name or "heading 4" in st_name:
                    in_att = False
                    _set_gbt_para(np, indent_chars=2, align="justify", line_pt=29.0)
                    np.paragraph_format.keep_with_next = True
                    _set_run_cjk_font(np.add_run(t_s), "方正仿宋_GBK", 16.0)
                elif sp.alignment == WD_ALIGN_PARAGRAPH.RIGHT or _DATE_LINE_RE.match(t_s):
                    in_att = False
                    _set_gbt_para(np, indent_chars=0, align="right", line_pt=29.0)
                    _set_run_cjk_font(np.add_run(t_s), "方正仿宋_GBK", 16.0)
                else:
                    in_att = False
                    _set_gbt_para(np, indent_chars=2, align="justify", line_pt=29.0)
                    if mixed_b:
                        for seg_t, seg_b in mixed_b:
                            _set_run_cjk_font(np.add_run(seg_t), "方正仿宋_GBK", 16.0, bold=seg_b)
                    else:
                        _set_run_cjk_font(np.add_run(t_s), "方正仿宋_GBK", 16.0)
            elif isinstance(child, CT_Tbl):
                in_att = False
                stbl = Table(child, sub_doc)
                rows_cnt = len(stbl.rows)
                cols_cnt = len(stbl.columns) if rows_cnt > 0 else 0
                if rows_cnt == 0 or cols_cnt == 0:
                    continue
                ntbl = out_doc.add_table(rows=rows_cnt, cols=cols_cnt)
                for r_i, srow in enumerate(stbl.rows):
                    for c_i, scell in enumerate(srow.cells):
                        if c_i >= cols_cnt:
                            continue
                        ncell = ntbl.cell(r_i, c_i)
                        ncell.text = _safe_xml_str(scell.text or "").strip()
                _style_gbt_table(ntbl)

    buf = io.BytesIO()
    out_doc.save(buf)
    return buf.getvalue(), f"{book_title}.docx"


@app.post("/v1/pdf/watermark")
async def v1_pdf_watermark(
    request: Request,
    file: UploadFile | None = _OPTIONAL_FILE,
    watermark_text: str = Form(default=""),
    opacity: float = Form(default=0.22),
    angle: float = Form(default=32.0),
    font_size: float = Form(default=20.0),
    pages: str = Form(default=""),
    response_mode: str = Form(default=""),
):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        fname, raw_bytes, jbody = await _read_input_payload(request, file)
    except OverflowError as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    wm_txt = str(jbody.get("watermark_text") or watermark_text or "").strip()
    op_val = jbody.get("opacity", opacity)
    ang_val = jbody.get("angle", angle)
    fs_val = jbody.get("font_size", font_size)
    pg_val = str(jbody.get("pages") or pages or "").strip()
    mode = str(jbody.get("response_mode") or response_mode or ("json" if jbody else "binary")).strip().lower()

    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-wm-"))
        try:
            _INFLIGHT += 1
            out_bytes, page_cnt = await asyncio.to_thread(
                _apply_pdf_watermark_sync,
                fname,
                raw_bytes,
                tmp_dir,
                watermark_text=wm_txt,
                opacity=float(op_val if op_val is not None else 0.22),
                angle=float(ang_val if ang_val is not None else 32.0),
                font_size=float(fs_val if fs_val is not None else 20.0),
                pages_spec=pg_val,
            )
            out_name = f"{Path(fname).stem}-已加水印.pdf"
            if mode == "json":
                return {
                    "ok": True,
                    "filename": out_name,
                    "page_count": page_cnt,
                    "size_bytes": len(out_bytes),
                    "content_base64": base64.b64encode(out_bytes).decode("ascii"),
                }
            quoted = urllib.parse.quote(out_name)
            return Response(
                content=out_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        except Exception as exc:
            return JSONResponse({"error": f"文档加水印失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()


@app.post("/v1/pdf/manipulate")
async def v1_pdf_manipulate(request: Request):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        jbody = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    if not isinstance(jbody, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)

    mode = str(jbody.get("response_mode") or "json").strip().lower()
    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-pdfop-"))
        try:
            _INFLIGHT += 1
            out_bytes, page_cnt, out_name = await asyncio.to_thread(_manipulate_pdf_sync, jbody, tmp_dir)
            if mode == "binary":
                quoted = urllib.parse.quote(out_name)
                return Response(
                    content=out_bytes,
                    media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
                )
            return {
                "ok": True,
                "filename": out_name,
                "page_count": page_cnt,
                "size_bytes": len(out_bytes),
                "content_base64": base64.b64encode(out_bytes).decode("ascii"),
            }
        except OverflowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        except Exception as exc:
            return JSONResponse({"error": f"PDF 页面处理失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()


@app.post("/v1/word/clean")
async def v1_word_clean(request: Request):
    global _INFLIGHT
    auth_err = _check_internal_token(request)
    if auth_err is not None:
        return auth_err
    try:
        jbody = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    if not isinstance(jbody, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)

    mode = str(jbody.get("response_mode") or "json").strip().lower()
    if not await _acquire_doc_slot():
        return _busy_response()
    try:
        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="dsh-docsvc-wordop-"))
        try:
            _INFLIGHT += 1
            out_bytes, out_name = await asyncio.to_thread(_clean_or_merge_word_sync, jbody, tmp_dir)
            if mode == "binary":
                quoted = urllib.parse.quote(out_name)
                return Response(
                    content=out_bytes,
                    media_type=MIME_MAP["docx"],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
                )
            return {
                "ok": True,
                "filename": out_name,
                "size_bytes": len(out_bytes),
                "content_base64": base64.b64encode(out_bytes).decode("ascii"),
            }
        except OverflowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        except Exception as exc:
            return JSONResponse({"error": f"Word 格式处理失败：{exc}"}, status_code=422)
        finally:
            _INFLIGHT = max(0, _INFLIGHT - 1)
            await asyncio.to_thread(shutil.rmtree, tmp_dir, ignore_errors=True)
    finally:
        _SEMAPHORE.release()
