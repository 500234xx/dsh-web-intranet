"""国网 ISC 统一权限平台 SOAP WebServices 适配层（isc_services_v1.0.wsdl）。

原生接收 SOAP 1.1/1.2 XML 推送（16 个 sync* 操作），解析为标准字典列表交由
IscSyncStore.apply() 处理，并返回手册规范的 <syncResponse> / <isc><result> XML。
"""

from datetime import datetime
import re
import xml.etree.ElementTree as ET

MAX_SOAP_BODY_BYTES = 10 * 1024 * 1024
_FORBIDDEN_XML_BYTES_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_FORBIDDEN_XML_TEXT_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


# WSDL 全部 16 个操作名
WSDL_OPS = {
    "syncUser",
    "syncBizOrganization",
    "syncBizRole",
    "syncBizRoleGroup",
    "syncBizOrgRole",
    "syncBizRoleOfUser",
    "syncBizOrgRoleOfUser",
    "syncFunction",
    "syncFunctionOfBizRole",
    "syncFunctionOfOrgRole",
    "syncResource",
    "syncResOfBizRole",
    "syncResOfOrgRole",
    "syncDataType",
    "syncDataSet",
    "syncDataSetOfOrgRole",
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_extends(elem: ET.Element) -> dict:
    """解析 <EXTENDS><KEY>k</KEY><VALUE>v</VALUE></EXTENDS> 为 dict。"""
    ext = {}
    for child in elem:
        if _local(child.tag) == "EXTENDS":
            k = v = ""
            for sub in child:
                ln = _local(sub.tag)
                if ln == "KEY":
                    k = (sub.text or "").strip()
                elif ln == "VALUE":
                    v = (sub.text or "").strip()
            if k:
                ext[k] = v
    return ext


def _element_to_record(elem: ET.Element) -> dict:
    """把 WSDL 实体节点（UserType / BizOrgType 等）转为字典。
    重复元素（如 BIZORG_ID 0..n）自动收成 list，EXTENDS 展开进 EXTENDS 字典。"""
    rec: dict = {}
    extends = _parse_extends(elem)
    for child in elem:
        ln = _local(child.tag)
        if ln == "EXTENDS":
            continue
        val = (child.text or "").strip()
        if ln in rec:
            if isinstance(rec[ln], list):
                rec[ln].append(val)
            else:
                rec[ln] = [rec[ln], val]
        else:
            rec[ln] = val
    if extends:
        rec["EXTENDS"] = extends
        # 手册里用户扩展属性 BASE_ORG_ID / SAP_HR_USER_ID 等同步提升到顶层方便读取
        for k, v in extends.items():
            if k not in rec:
                rec[k] = v
    return rec


def parse_soap_request(xml_bytes: bytes) -> tuple[str, list[dict]]:
    """解析 SOAP Envelope 或裸操作 XML，返回 (op_name, records)。"""
    if isinstance(xml_bytes, str):
        xml_bytes = xml_bytes.encode("utf-8")
    if len(xml_bytes) > MAX_SOAP_BODY_BYTES:
        raise ValueError("SOAP 请求体超过 10MB 大小上限")
    if _FORBIDDEN_XML_BYTES_RE.search(xml_bytes):
        raise ValueError("安全策略拒绝包含 DOCTYPE 或 ENTITY 声明的 XML 载荷")
    for enc in ("utf-8", "utf-16", "utf-16-le", "utf-16-be"):
        try:
            decoded_probe = xml_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
        if _FORBIDDEN_XML_TEXT_RE.search(decoded_probe):
            raise ValueError("安全策略拒绝包含 DOCTYPE 或 ENTITY 声明的 XML 载荷")
        break
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"XML 解析失败: {exc}") from exc

    body = None
    if _local(root.tag) == "Envelope":
        for child in root:
            if _local(child.tag) == "Body":
                body = child
                break
        if body is None or len(body) == 0:
            raise ValueError("SOAP Body 为空")
        op_elem = body[0]
    else:
        op_elem = root

    op = _local(op_elem.tag)
    if op not in WSDL_OPS:
        raise ValueError(f"未知 ISC SOAP 操作: {op}")

    records: list[dict] = []
    if op == "syncUser":
        for child in op_elem:
            if _local(child.tag) == "UserList":
                records.append(_element_to_record(child))
    elif op == "syncBizOrganization":
        for child in op_elem:
            if _local(child.tag) == "OrgList":
                records.append(_element_to_record(child))
    else:
        # 其余 14 个可选角色/资源同步接口：原样解析为单条记录（不落死表）
        records.append(_element_to_record(op_elem))

    return op, records


def build_soap_response(op: str, ok: bool, description: str = "") -> str:
    """构造符合 isc_services_v1.0.wsdl 与规范总册的 SOAP 返回报文。
    result: 0=成功，1=失败。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S:000")
    res_code = "0" if ok else "1"
    desc = (
        description.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    resp_tag = f"{op}Response" if op else "syncResponse"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"'
        ' xmlns:tns="http://www.sgcc.com/isc/service/">'
        "<soap:Body>"
        f"<tns:{resp_tag}>"
        "<isc>"
        f"<result>{res_code}</result>"
        f"<time>{now}</time>"
        f"<description>{desc}</description>"
        "</isc>"
        f"<result>{res_code}</result>"
        f"<time>{now}</time>"
        f"<description>{desc}</description>"
        f"</tns:{resp_tag}>"
        "</soap:Body>"
        "</soap:Envelope>"
    )
