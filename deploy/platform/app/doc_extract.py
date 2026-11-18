"""文档转文本（S12 起步，K2 复用）

平台内的独立文档模块：上传的 Word/PDF 用 MarkItDown 转文本，
供智能体阅读/识别。扫描件等转不出文字的文件抛
NoTextExtracted，调用侧给明确提示。
"""

import io

from markitdown import MarkItDown

_DOC_EXTS = {".docx", ".doc", ".pdf", ".pptx"}


class NoTextExtracted(Exception):
    """文件读得出但转不出文字（扫描件、纯图片等）。"""


def is_doc_name(filename: str) -> bool:
    return any(filename.lower().endswith(e) for e in _DOC_EXTS)


def extract_text(filename: str, data: bytes) -> str:
    """转成纯文本；转不出（扫描件等）抛 NoTextExtracted。"""
    md = MarkItDown()
    result = md.convert(io.BytesIO(data), file_extension=
                        filename.rsplit(".", 1)[-1].lower()
                        if "." in filename else None)
    text = (result.text_content or "").strip()
    if not text:
        raise NoTextExtracted(filename)
    return text
