"""sgcc_mail_api.py — 国网内网邮件（亿邮 eYou v8.23）Webmail 纯 HTTP API 客户端。

依赖：仅 Python 标准库（urllib / http.cookiejar / json / urllib.parse / email / re）。
"""
from __future__ import annotations

from email.header import decode_header, make_header
import http.cookiejar
import json
import os
import random
import re
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_HOST = os.environ.get("SGCC_MAILGW_HOST", "http://mailgw.sgcc.com.cn")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def _dec(s: str | None) -> str:
    if not s:
        return ""
    try:
        return str(make_header(decode_header(s)))
    except Exception:
        return str(s)


class SGCCMailError(RuntimeError):
    pass


class NotLoggedIn(SGCCMailError):
    pass


class SGCCMail:
    def __init__(
        self,
        session_file: str | None = None,
        session: dict | None = None,
        cookies: str | None = None,
        zid: str | None = None,
        addr: str | None = None,
        display: str | None = None,
        host: str = DEFAULT_HOST,
    ) -> None:
        self.host = host.rstrip("/")
        self.base = self.host + "/user/"
        self._cookie_domain = urllib.parse.urlparse(self.host).hostname or "mailgw.sgcc.com.cn"
        if session is None and session_file:
            with open(session_file, encoding="utf-8") as f:
                session = json.load(f)
        if session:
            cookies = cookies or session.get("cookies")
            zid = zid or session.get("zid")
            addr = addr or session.get("addr")
            display = display or session.get("display")
        if not cookies:
            raise SGCCMailError("缺 cookies：请先完成内网统一认证登录")
        self.cookies_str = cookies
        self.addr, self.display = addr, display
        self.cj = http.cookiejar.CookieJar()
        self._load_cookies()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.opener.addheaders = [
            ("User-Agent", UA),
            ("Referer", self.base + "?q=base&module=listmail"),
            ("X-Requested-With", "XMLHttpRequest"),
            ("Accept", "application/json, text/javascript, */*; q=0.01"),
        ]
        self._pending_zid: str | None = zid
        self.zid = zid or self._parse_zid_from_html()

    def save_session(self, path: str) -> str:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(
                {"cookies": self.cookies_str, "zid": self.zid, "addr": self.addr, "display": self.display},
                f,
                ensure_ascii=False,
                indent=2,
            )
        return path

    def _load_cookies(self) -> None:
        self.cj.clear()
        for kv in (self.cookies_str or "").split("; "):
            if not kv.strip():
                continue
            n, _, v = kv.partition("=")
            self.cj.set_cookie(
                http.cookiejar.Cookie(
                    0, n.strip(), v, None, False, self._cookie_domain, True, True,
                    "/", True, False, None, False, None, None, {},
                )
            )

    def _url(self, path: str) -> str:
        p = path.lstrip("?")
        return f"{self.base}?{p}&zid={urllib.parse.quote(self.zid)}"

    def _send(self, path: str, body: str | None = None, timeout: int = 60) -> str:
        req = urllib.request.Request(
            self._url(path),
            data=(body.encode("utf-8") if body is not None else None),
        )
        if body is not None:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise SGCCMailError(f"HTTP {e.code} {e.reason} @ {path}") from e
        except urllib.error.URLError as e:
            raise SGCCMailError(f"无法连接内网邮箱服务: {e.reason}") from e

    def _g(self, path: str):
        return json.loads(self._send(path))

    def _p(self, path: str, body: str):
        return json.loads(self._send(path, body))

    def _raw(self, path: str):
        return self._send(path)

    def _chk(self, j, op: str = "", ok=None):
        """统一响应检查。未登录硬标志 _login == 0。"""
        _login = j.get("_login") if isinstance(j, dict) else None
        if _login == 0:
            raise NotLoggedIn(f"{op}: _login=0 — 邮箱会话已失效")
        if not isinstance(j, dict):
            raise SGCCMailError(f"{op}: 返回非 JSON")
        if j.get("error"):
            raise SGCCMailError(f"{op}: error={j.get('error')!r}")
        if ok is not None:
            if ok(j):
                return j
            keys = list((j.get("data") or {}).keys()) if isinstance(j.get("data"), dict) else None
            raise SGCCMailError(f"{op}: 服务端未确认成功 (res={j.get('res')} data_keys={keys})")
        return j

    OK_LOGIN_ONLY = staticmethod(lambda j: True)
    OK_RES_1 = staticmethod(lambda j: j.get("res") == 1)
    OK_RES_0 = staticmethod(lambda j: j.get("res") == 0)
    OK_MAILDIR = staticmethod(lambda j: 0 == len(((j.get("data") or {}).get("error")) or []))
    OK_COMPOSE = staticmethod(lambda j: int(j.get("res", 999)) < 100)

    def _parse_zid_from_html(self) -> str:
        html = self._send("q=base&module=listmail&_data=listmail%3Dfid%253D1")
        m = re.search(r"gZid\s*=\s*['\"]([0-9a-fA-F]+)['\"]", html)
        if not m:
            raise NotLoggedIn("未能从邮箱首页解析 gZid（EMPHPSID 可能已过期）")
        return m.group(1)

    def refresh_zid(self) -> str:
        self.zid = self._parse_zid_from_html()
        return self.zid

    def whoami(self):
        j = self._chk(self._g("q=webim"), "whoami")
        d = j.get("data") or {}
        self.addr = d.get("real_email") or self.addr
        ai = (d.get("sender_info") or {}).get("acct_info") or []
        if ai:
            self.display = ai[0].get("display") or self.display
        return d

    def folders(self):
        j = self._chk(self._g("q=data&_data=folder%3D"), "folders")
        return j.get("folder", {}).get("data", {}).get("folder", [])

    def folder_ids(self):
        return {f["folder_name"]: f["folder_id"] for f in self.folders()}

    def folder_add(self, name: str):
        self._chk(
            self._p("q=folder.do", "action=add&fvalue=" + urllib.parse.quote(name)),
            "folder.add",
            self.OK_RES_0,
        )
        return self.folder_ids().get(name)

    def folder_rename(self, fid, name: str):
        return self._chk(
            self._p("q=folder.do", f"action=rename&fid={fid}&fvalue=" + urllib.parse.quote(name)),
            "folder.rename",
            self.OK_RES_0,
        )

    def folder_del(self, fid):
        return self._chk(self._p("q=folder.do", f"action=del&fid={fid}"), "folder.del", self.OK_RES_0)

    def folder_empty(self, fid):
        return self._chk(self._p("q=folder.do", f"action=empty&fid={fid}"), "folder.empty", self.OK_RES_0)

    def messages(self, folder=1, page=1, sort="time.1", perpg=0, resid=None):
        inner = f"?fid={folder}&page={page}&sort={sort}"
        if resid:
            inner += f"&resid={resid}"
        if perpg:
            inner += f"&perpg={perpg}"
        data_spec = "listmail%3D" + urllib.parse.quote(urllib.parse.quote(inner, safe=""), safe="")
        j = self._chk(self._g("q=data&_data=" + data_spec), "messages")
        d = j["listmail"]["data"]
        d["maillist"] = [self._norm_msg(m) for m in d.get("maillist", [])]
        return d

    @staticmethod
    def _norm_msg(m):
        return {
            "mail_id": m.get("mail_id"),
            "folder_id": m.get("folder_id"),
            "message_id": m.get("message_id"),
            "subject": _dec(m.get("subject_digest")),
            "from": _dec(m.get("from_display")),
            "from_email": m.get("from_email"),
            "to": _dec(m.get("to_display")),
            "time": m.get("index_time"),
            "has_attach": m.get("has_attach") or m.get("attach_type"),
            "is_read": m.get("is_read"),
            "is_draft": m.get("is_draft"),
            "digest": _dec(m.get("content_digest")),
        }

    def read(self, mail_id, folder=1):
        self._raw(
            "q=blank&module=compose&_data="
            + urllib.parse.quote(f"compose=?fid={folder}&iid={mail_id}&action=readmail")
        )
        j = self._chk(
            self._p(
                "q=compose",
                f"fid={folder}&iid={mail_id}&action=readmail&sort=time.1&ffn=folder&r={random.random()}",
            ),
            "read",
        )
        info = j.get("json_mail_info") or {}
        hdr = info.get("header_info") or {}
        frm = hdr.get("_from") or ""
        mm = re.match(r'\s*"?([^"<]*)"?\s*<([^>]+)>', frm)
        f_disp = (mm.group(1) if mm else frm).strip()
        f_mail = mm.group(2) if mm else ""
        return {
            "mail_id": mail_id,
            "folder_id": folder,
            "subject": _dec(hdr.get("_subject")),
            "from": _dec(f_disp),
            "from_email": f_mail,
            "from_raw": frm,
            "to": _dec(hdr.get("_to")),
            "cc": _dec(hdr.get("_cc")),
            "date": hdr.get("date") or j.get("s_time") or info.get("date"),
            "time": hdr.get("_time"),
            "message_id": hdr.get("message_id"),
            "body_text": j.get("mail_body_text", ""),
            "body_html": j.get("mail_body_html", ""),
            "attachments": j.get("attachs") or [],
            "attach_body_parts": j.get("attach_body_parts") or [],
            "prev": j.get("prev"),
            "next": j.get("next"),
            "next_unread": j.get("next_unread"),
            "raw": j,
        }

    def attachment_bytes(self, mail_id, folder, part, sub: bool = False) -> bytes:
        seg = "subpart=" if sub else "part="
        url = self._url(
            f"q=compose.output&action=mail.attach&mid={mail_id}&fid={folder}&{seg}{part}&method=down"
        )
        req = urllib.request.Request(url)
        with self.opener.open(req, timeout=180) as r:
            return r.read()

    def save_attachment(self, mail_id, folder, part, out_path: str, sub: bool = False):
        data = self.attachment_bytes(mail_id, folder, part, sub)
        with open(out_path, "wb") as f:
            f.write(data)
        return out_path, len(data)

    def mail_op(self, action: str, mail_ids, folder, value=None):
        ids = str(mail_ids) if isinstance(mail_ids, (str, int)) else ",".join(map(str, mail_ids))
        body = f"action={action}&iid={ids}&fid={folder}"
        if value is not None:
            body += "&value=" + urllib.parse.quote(str(value))
        return self._chk(self._p("q=listmail.do", body), f"mail_op:{action}", self.OK_MAILDIR)

    def mark_read(self, mid, f=1):
        return self.mail_op("read", mid, f)

    def mark_unread(self, mid, f=1):
        return self.mail_op("unread", mid, f)

    def star(self, mid, f=1):
        return self.mail_op("star", mid, f)

    def unstar(self, mid, f=1):
        return self.mail_op("unstar", mid, f)

    def top(self, mid, f=1):
        return self.mail_op("top", mid, f)

    def untop(self, mid, f=1):
        return self.mail_op("untop", mid, f)

    def color(self, mid, f, value="1"):
        return self.mail_op("color", mid, f, value)

    def move(self, mid, src, dst):
        ids = str(mid) if isinstance(mid, (str, int)) else ",".join(map(str, mid))
        return self._chk(
            self._p("q=listmail.do", f"action=move&iid={ids}&to_fid={dst}&fid={src}"),
            "move",
            self.OK_MAILDIR,
        )

    def recycle(self, mid, f=1):
        return self._dellike("recycle", mid, f)

    def delete(self, mid, f=1):
        return self.recycle(mid, f)

    def delete_permanent(self, mid, f=4):
        return self._dellike("del", mid, f)

    def _dellike(self, action: str, mid, f):
        ids = str(mid) if isinstance(mid, (str, int)) else ",".join(map(str, mid))
        return self._chk(
            self._p("q=listmail.do", f"action={action}&iid={ids}&fid={f}&isthd=0&thid="),
            f"del:{action}",
            self.OK_MAILDIR,
        )

    def _compose_rid(self):
        j = self._chk(self._g("q=compose.init.do&iid=0&action=noatt&is_esm=0&esm_pid=0"), "compose.init")
        return j["json_rand_num"]

    def _compose_open(self, module_id: str = "compose_9"):
        rid = self._compose_rid()
        self._g(f"q=compose.upload.do&rid={rid}&module_id={module_id}")
        return rid, module_id

    def compose(
        self,
        to: str,
        subject: str,
        body_html: str,
        cc: str = "",
        bcc: str = "",
        save_sent: bool = True,
        action: str = "send",
        content_type: str = "html",
    ):
        if not self.addr:
            self.whoami()
        rid, module_id = self._compose_open()
        pairs = [
            ("action_type", action),
            ("content_type", content_type),
            ("content_html", body_html) if content_type == "html" else ("content_text", body_html),
            ("mail_type", "common"),
            ("rid", rid),
            ("iid", "0"),
            ("module_id", module_id),
            ("from", '"%s" <%s>' % (self.display or "", self.addr)),
            ("subject", subject),
            ("content_text", body_html) if content_type == "html" else ("content_html", ""),
            ("is_notify", "0"),
            ("is_save_sent", "1" if save_sent else "0"),
            ("unfwd", "0"),
            ("is_timemail", "0"),
            ("is_destroy", "0"),
            ("rec1", to),
            ("rec1g", ""),
            ("rec2", cc),
            ("rec2g", bcc),
            ("is_outernet_visible", "0"),
            ("priority", "3"),
            ("attach_level", "-1"),
            ("is_onercpt", "0"),
            ("is_level_notice", "0"),
            ("destroy_readcount", "-1"),
            ("destroy_time", "0"),
            ("fid", ""),
            ("aiid", ""),
            ("afid", ""),
            ("is_fwd", ""),
            ("is_reply", ""),
            ("bg_fid", ""),
            ("time_send", ""),
            ("maxnum", ""),
        ]
        body = urllib.parse.urlencode(pairs)
        ok_fn = self.OK_COMPOSE if action == "send" else None
        return self._chk(self._p("q=compose.do", body), f"compose.{action}", ok_fn)

    def send(self, to: str, subject: str, body_html: str, **kw):
        return self.compose(to, subject, body_html, action="send", **kw)

    def draft(self, to: str, subject: str, body_html: str, **kw):
        return self.compose(to, subject, body_html, action="save", **kw)

    def search(self, keyword: str, folder=0, page=1, sort="time.1"):
        q = urllib.parse.quote(keyword)
        j = self._p(
            "q=search.mail.do",
            f"action=mail&page={page}&searchkeyword={q}&searchscope=mail&searchfolderid={folder}&sort={sort}",
        )
        if j.get("res") == 0 or j.get("error"):
            raise SGCCMailError(f"search: res={j.get('res')} error={j.get('error')}")
        resid = j.get("data")
        if not resid:
            return {"maillist": [], "total_num": 0, "currpg": 1, "allpg": 1}
        return self.messages(folder="search", page=1, sort=sort, resid=resid)

    def notices(self):
        j = self._chk(self._g("q=data&_data=listnotice%3D"), "notices")
        return (j.get("listnotice") or {}).get("data", {})

    def notice_read(self, notice_id):
        return self._chk(self._p("q=notice.read.do", "iid=" + str(notice_id)), "notice.read")

    def contacts_list(self, gid: str = ""):
        j = self._chk(
            self._g("q=data&_data=" + urllib.parse.quote("contacts_address=?gid=" + gid)),
            "contacts",
        )
        return (j.get("contacts_address") or {}).get("data", {})

    def contacts_search(self, kw: str):
        return self._chk(
            self._p(
                "q=contacts.address.do",
                "action=&keyword=" + urllib.parse.quote(kw) + "&sort=&page=1&size=20",
            ),
            "contact.search",
        )

    def contacts_add(self, name: str, email: str, group_id: int = 0):
        return self._chk(
            self._p(
                "q=contacts.address.do",
                "action=add&name=" + urllib.parse.quote(name) + "&email=" + email + "&group_id=" + str(group_id),
            ),
            "contact.add",
        )

    def contacts_del(self, contact_id):
        return self._chk(
            self._p("q=contacts.address.do", "action=del&contactid=" + str(contact_id)),
            "contact.del",
        )

    def contacts_suggest(self, kw: str):
        return self._p(
            "q=contacts.suggest.do",
            "action=&keyword=" + urllib.parse.quote(kw) + "&folderNum=10",
        )

    def settings(self, key: str = "web"):
        j = self._chk(self._g("q=data&_data=settings_" + key + "%3D"), f"settings.{key}")
        return (j.get("settings_" + key) or {}).get("data")

    def recall_log(self, page: int = 1):
        return self._chk(self._g("q=recall.log&page=" + str(page)), "recall.log")

    def attachments(self, mail_id, folder=1):
        return self.read(mail_id, folder)["attachments"]
