FROM maven:3.9-eclipse-temurin-17 AS ofd-builder

WORKDIR /build
COPY ofdrw-renderer/pom.xml /build/pom.xml
RUN mvn -B -q dependency:go-offline
COPY ofdrw-renderer/src /build/src
RUN mvn -B -q package -DskipTests

FROM python:3.12-slim-bookworm

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DSH_DOC_RUNTIME_DIR=/opt/dsh-runtime

RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        sed -i 's/^Components: main$/Components: main contrib non-free non-free-firmware/' /etc/apt/sources.list.d/debian.sources; \
    elif [ -f /etc/apt/sources.list ]; then \
        sed -i 's/ main$/ main contrib non-free non-free-firmware/' /etc/apt/sources.list; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
       tini file fontconfig fonts-noto-cjk fonts-arphic-ukai fonts-arphic-uming fonts-wqy-zenhei \
       fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea \
       poppler-utils qpdf zip unzip \
       7zip p7zip-rar \
       libreoffice-core-nogui libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui libreoffice-java-common \
       openjdk-17-jre-headless \
    && mkdir -p /opt/dsh-fonts /opt/dsh-runtime/office/program /opt/dsh-runtime/java/bin /opt/dsh-runtime/7zip \
    && ln -sfn /usr/bin/soffice /opt/dsh-runtime/office/program/soffice \
    && ln -sfn /usr/bin/java /opt/dsh-runtime/java/bin/java \
    && ln -sfn /usr/bin/7z /opt/dsh-runtime/7zip/7z \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deploy_root fonts/65-sgcc-doc-aliases.conf /etc/fonts/conf.d/65-sgcc-doc-aliases.conf
RUN fc-cache -f

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY app.py /app/app.py
COPY --from=ofd-builder /build/target/ofdrw-renderer.jar /opt/dsh-runtime/ofdrw-renderer.jar

RUN useradd -m -s /bin/bash docsvc && chown -R docsvc:docsvc /app \
    && chmod 0644 /opt/dsh-runtime/ofdrw-renderer.jar \
    && su -s /bin/bash docsvc -c 'python3 -' <<'PY'
import base64, os, pathlib, shutil, subprocess, tempfile
import docx, fitz

rt = pathlib.Path(os.environ["DSH_DOC_RUNTIME_DIR"])
assert str(rt) == "/opt/dsh-runtime"
for rel, target in (
    ("office/program/soffice", "/usr/bin/soffice"),
    ("java/bin/java", "/usr/bin/java"),
    ("7zip/7z", "/usr/bin/7z"),
):
    link_path = rt / rel
    assert link_path.is_symlink() and os.readlink(link_path) == target and os.access(link_path, os.X_OK)
ofd_jar = rt / "ofdrw-renderer.jar"
assert ofd_jar.is_file() and ofd_jar.stat().st_size > 1024 * 1024

tmp = pathlib.Path(tempfile.mkdtemp(prefix="docsvc-selfcheck-"))
try:
    doc_in = tmp / "probe.docx"
    d = docx.Document()
    d.add_heading("渝电小信公共文档服务转换探针", 1)
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "模块"; tbl.cell(0, 1).text = "状态"
    tbl.cell(1, 0).text = "无头中文转换与光栅化"; tbl.cell(1, 1).text = "正常就绪"
    d.save(str(doc_in))
    lo_prof = tmp / "lo-profile"
    subprocess.run(
        [
            str(rt / "office/program/soffice"),
            f"-env:UserInstallation=file://{lo_prof}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp),
            str(doc_in),
        ],
        check=True,
    )
    pdf_doc = fitz.open(str(tmp / "probe.pdf"))
    assert pdf_doc.page_count >= 1
    txt = pdf_doc[0].get_text()
    assert "渝电小信公共文档服务转换探针" in txt and "无头中文转换与光栅化" in txt, txt
    png_bytes = pdf_doc[0].get_pixmap(dpi=120).tobytes("png")
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n") and len(png_bytes) > 500
    pdf_doc.close()

    ofd_sample = tmp / "sample.ofd"
    ofd_out = tmp / "ofd-out"
    subprocess.run(
        [
            str(rt / "java/bin/java"),
            "-Djava.awt.headless=true",
            "-cp",
            str(ofd_jar),
            "cn.dsh.doc.ofd.FixtureMain",
            str(ofd_sample),
            "渝电小信OFD版式公文自检",
        ],
        check=True,
    )
    subprocess.run(
        [
            str(rt / "java/bin/java"),
            "-Djava.awt.headless=true",
            "-cp",
            str(ofd_jar),
            "cn.dsh.doc.ofd.RenderMain",
            str(ofd_sample),
            str(ofd_out),
            "200",
            "100000000",
            "5000",
        ],
        check=True,
    )
    assert (ofd_out / "pages.tsv").is_file() and (ofd_out / "page-count.txt").read_text("utf-8").strip() == "1"
    assert (ofd_out / "images" / "0.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert "渝电小信OFD版式公文自检" in (ofd_out / "page-0.txt").read_text("utf-8")

    rar_b64 = (
        "UmFyIRoHAQAzkrXlCgEFBgAFAQGAgACHVkikNgIDC6cABKcApIMCsHlRoYAAARjn"
        "m67lvZVBL+aguOmqjOagt+S+iy50eHQKAxNtlA9rC3bpK+a4neeUteWFieaYjlJB"
        "UuS4reaWh+a1i+ivleWGheWuuS0yMDI2Ch13VlEDBQQA"
    )
    rar_file = tmp / "sample.rar"
    rar_file.write_bytes(base64.b64decode(rar_b64))
    listed = subprocess.check_output([str(rt / "7zip/7z"), "l", "-slt", "-ba", "-sccUTF-8", str(rar_file)], text=True)
    assert "Path = 目录A/核验样例.txt" in listed
    extracted = subprocess.check_output(
        [str(rt / "7zip/7z"), "x", "-so", "-spd", "-y", "--", str(rar_file), "目录A/核验样例.txt"],
        text=True,
    )
    assert extracted.strip() == "渝电光明RAR中文测试内容-2026"

    mods = subprocess.check_output([str(rt / "java/bin/java"), "--list-modules"], text=True)
    assert "java.desktop@" in mods
    print("[doc-service] non-root docsvc self-check passed")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
PY

USER docsvc
EXPOSE 8090
ENTRYPOINT ["tini", "-g", "--", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8090"]
