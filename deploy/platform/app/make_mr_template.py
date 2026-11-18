"""生成月报 Word 导出模板（docxtpl）——版式按公文要求：

A4：正文页纵向（标题/四章），附表页横向。标题方正小标宋_GBK
二号居中；章节标题方正黑体_GBK 三号；正文方正仿宋_GBK 三号、
首行缩进两字符。字体只写名称，本机无方正字体也能生成。

模板里唯一的表格对应附表：表头六列 + 一行 {%tr for %}。
三级分类/同值纵向合并由导出代码在渲染后用 python-docx 补。
本脚本生成的是纯版式模板（无任何真实数据），可直接进仓库。
"""

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


def _font(run, name, size, bold=False):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    # 中文用 east-asia 字体槽
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)


def _para(doc, text, font, size, align=None, indent=False,
          bold=False):
    p = doc.add_paragraph()
    r = p.add_run(text)
    _font(r, font, size, bold)
    if align is not None:
        p.alignment = align
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    return p


def main():
    doc = Document()
    sec = doc.sections[0]
    # A4 纵向
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(3.17)
    sec.top_margin, sec.bottom_margin = Cm(3.7), Cm(3.5)

    _para(doc, "{{ title }}", "方正小标宋_GBK", 22,
          align=WD_ALIGN_PARAGRAPH.CENTER)
    doc.add_paragraph()
    _para(doc, "{%p for sec in sections %}", "宋体", 10)
    _para(doc, "{{ sec.name }}", "方正黑体_GBK", 16)
    _para(doc, "{{ sec.text }}", "方正仿宋_GBK", 16, indent=True)
    _para(doc, "{%p endfor %}", "宋体", 10)

    # 附表页：横向新节
    sec2 = doc.add_section()
    sec2.orientation = WD_ORIENT.LANDSCAPE
    sec2.page_width, sec2.page_height = Cm(29.7), Cm(21.0)
    sec2.left_margin = sec2.right_margin = Cm(2.54)
    sec2.top_margin = sec2.bottom_margin = Cm(3.17)

    _para(doc, "{%p for tb in tables %}", "宋体", 10)
    _para(doc, "{{ tb.name }}", "方正黑体_GBK", 16,
          align=WD_ALIGN_PARAGRAPH.CENTER)
    cols = ["{{ c1 }}", "{{ c2 }}", "{{ c3 }}",
            "{{ c4 }}", "{{ c5 }}", "{{ c6 }}"]
    table = doc.add_table(rows=4, cols=6)
    table.style = "Table Grid"
    for i, c in enumerate(cols):
        cell = table.rows[0].cells[i]
        r = cell.paragraphs[0].add_run(c)
        _font(r, "方正黑体_GBK", 12, bold=True)
    # {%tr %} 循环标记必须独占一行：docxtpl 的 tr 正则
    # 在同一 <w:tr> 内贪婪回退会先命中 endfor，吞掉 for。
    table.rows[1].cells[0].paragraphs[0].add_run(
        "{%tr for row in tb.rows %}")
    for i in range(6):
        r2 = table.rows[2].cells[i].paragraphs[0].add_run(
            "{{ row.c%d }}" % (i + 1))
        _font(r2, "方正仿宋_GBK", 12)
    table.rows[3].cells[0].paragraphs[0].add_run(
        "{%tr endfor %}")
    _para(doc, "{%p endfor %}", "宋体", 10)

    doc.save("deploy/platform/app/templates/mreport.docx")
    print("wrote mreport.docx")


if __name__ == "__main__":
    main()
