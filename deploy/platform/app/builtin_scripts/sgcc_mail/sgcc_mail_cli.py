"""sgcc_mail_cli.py — 国网内网邮件纯 API 客户端命令行（适配渝电光明容器）。"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import sys

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sgcc_mail_api import NotLoggedIn, SGCCMail, SGCCMailError  # noqa: E402
import sgcc_auth  # noqa: E402


def _default_attach_dir() -> str:
    ws_root = Path(os.environ.get("DSH_WORKSPACE_ROOT") or "/home/dsh/工作空间")
    if ws_root.is_dir():
        target = ws_root / "内网邮件专员"
        target.mkdir(parents=True, exist_ok=True)
        return str(target)
    return "."


def _safe_filename(raw: str, fallback: str) -> str:
    leaf = str(raw or "").replace("\\", "/").split("/")[-1].strip()
    leaf = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", leaf).strip(". ")
    return leaf or fallback


def find_session(cli: str | None) -> str | None:
    if cli:
        return cli
    env = (os.environ.get("SGCC_SESSION") or "").strip()
    if env:
        return env
    sf = sgcc_auth.get_mail_session_file()
    if sf.exists():
        return str(sf)
    here = Path(__file__).resolve().parent
    for cand in (here / "session.json", here.parent / "session.json"):
        if cand.exists():
            return str(cand)
    return None


def load(args, auto_login: bool = True) -> SGCCMail:
    sf = find_session(getattr(args, "session", None))
    if (not sf or not os.path.exists(sf)) and auto_login:
        try:
            sgcc_auth.ensure_session(verbose=True)
            sf = find_session(getattr(args, "session", None))
        except sgcc_auth.NeedCredentials as e:
            print(str(e), file=sys.stderr)
            sys.exit(2)
        except sgcc_auth.RiskBlockedError as e:
            print("风控拦截: " + str(e), file=sys.stderr)
            sys.exit(3)
        except sgcc_auth.AuthError as e:
            print("认证失败: " + str(e), file=sys.stderr)
            sys.exit(1)
    if not sf or not os.path.exists(sf):
        print("尚未登录内网邮箱，请先点击「内网账号」登录或执行 login。", file=sys.stderr)
        sys.exit(2)
    m = SGCCMail(session_file=sf)
    if getattr(args, "refresh", False):
        m.refresh_zid()
    return m


def _disp(args, m: SGCCMail) -> None:
    if args.cmd == "whoami":
        print(json.dumps(m.whoami(), ensure_ascii=False, indent=2))
    elif args.cmd == "folders":
        for f in m.folders():
            print(
                f"fid={f['folder_id']:<4} {f['folder_name']}  "
                f"共{f['num_sum']} 未读{f['num_unread_sum']}"
            )
    elif args.cmd == "folder-add":
        print("新文件夹 id=", m.folder_add(args.name))
    elif args.cmd == "folder-rename":
        print(m.folder_rename(args.fid, args.name) or "ok")
    elif args.cmd == "folder-del":
        print(m.folder_del(args.fid) or "ok")
    elif args.cmd == "msgs":
        d = m.messages(args.folder, args.page)
        print(f"总数 {d['total_num']} 未读 {d['total_unread_mail']} 页 {d['currpg']}/{d['allpg']}")
        for x in d["maillist"]:
            mark = "未读" if not x["is_read"] else "已读"
            att = " [附件]" if x["has_attach"] else ""
            print(f"  {x['mail_id']} | [{mark}] {x['subject']} | {x['from']} | {x['time']}{att}")
    elif args.cmd == "read":
        r = m.read(args.mail_id, args.folder)
        print("主题:", r["subject"])
        print("发件:", r["from"], r["from_email"])
        if r.get("to"):
            print("收件:", r["to"])
        if r.get("cc"):
            print("抄送:", r["cc"])
        print("日期:", r["date"])
        print("附件:", [a.get("name") or a.get("filename") for a in r["attachments"]])
        print("--- 正文(纯文本) ---")
        print((r["body_text"] or "")[:6000])
    elif args.cmd == "attach":
        r = m.read(args.mail_id, args.folder)
        outdir = args.outdir or _default_attach_dir()
        os.makedirs(outdir, exist_ok=True)
        if not r["attachments"]:
            print("该邮件无附件")
            return
        for idx, a in enumerate(r["attachments"], 1):
            part = a.get("part") or a.get("id") or a.get("index")
            raw_name = a.get("name") or a.get("filename") or f"attachment_{idx}"
            name = _safe_filename(raw_name, f"attachment_{idx}")
            outp = os.path.join(outdir, name)
            _, size = m.save_attachment(args.mail_id, args.folder, part, outp)
            print(f"已保存附件: {name} ({size} bytes)")
    elif args.cmd == "send":
        body = args.body if "<" in args.body else "<div>" + args.body.replace("\n", "<br>") + "</div>"
        print(json.dumps(m.send(args.to, args.subject, body, cc=args.cc), ensure_ascii=False))
    elif args.cmd == "draft":
        body = args.body if "<" in args.body else "<div>" + args.body.replace("\n", "<br>") + "</div>"
        print(json.dumps(m.draft(args.to, args.subject, body, cc=args.cc), ensure_ascii=False))
    elif args.cmd in ("star", "unstar", "mark-read", "mark-unread", "top", "untop", "delete"):
        fn = {
            "star": m.star,
            "unstar": m.unstar,
            "mark-read": m.mark_read,
            "mark-unread": m.mark_unread,
            "top": m.top,
            "untop": m.untop,
            "delete": m.delete,
        }[args.cmd]
        print("ok" if fn(args.mail_id, args.folder) else "fail")
    elif args.cmd == "delete-permanent":
        print("ok" if m.delete_permanent(args.mail_id, args.folder) else "fail")
    elif args.cmd == "move":
        print("ok" if m.move(args.mail_id, args.src, args.dst) else "fail")
    elif args.cmd == "search":
        d = m.search(args.keyword, args.folder)
        print(f"匹配 {d.get('total_num', '?')} 条")
        for x in d.get("maillist", [])[:30]:
            print(f"  [{x.get('folder_id')}] {x['mail_id']} | {x['subject']} | {x['from']} | {x['time']}")
    elif args.cmd == "contacts":
        d = m.contacts_list()
        items = d.get("contacts") if isinstance(d, dict) else d
        for c in items or []:
            print(" ", c.get("id") or c.get("contactid"), c.get("name"), c.get("email"))
    elif args.cmd == "notices":
        d = m.notices()
        print(json.dumps(d, ensure_ascii=False)[:2000])
    elif args.cmd == "settings":
        print(json.dumps(m.settings(args.key), ensure_ascii=False)[:2000])
    elif args.cmd == "raw":
        print(m._p("q=" + args.path, args.post) if args.post else m._g("q=" + args.path))


def main() -> None:
    ap = argparse.ArgumentParser(description="国网内网邮件纯 API 客户端")
    ap.add_argument("--session", help="指定 mail_session.json 路径")
    ap.add_argument("--refresh", action="store_true", help="调用前刷新 zid")
    sp = ap.add_subparsers(dest="cmd", required=True)

    sp.add_parser("status", help="查看当前统一认证与邮箱会话状态（脱敏）")
    sp.add_parser("whoami")
    sp.add_parser("folders")
    p = sp.add_parser("folder-add")
    p.add_argument("name")
    p = sp.add_parser("folder-rename")
    p.add_argument("fid", type=int)
    p.add_argument("name")
    p = sp.add_parser("folder-del")
    p.add_argument("fid", type=int)
    p = sp.add_parser("msgs")
    p.add_argument("-f", "--folder", type=int, default=1)
    p.add_argument("-p", "--page", type=int, default=1)
    p = sp.add_parser("read")
    p.add_argument("mail_id")
    p.add_argument("-f", "--folder", type=int, default=1)
    p = sp.add_parser("attach")
    p.add_argument("mail_id")
    p.add_argument("-f", "--folder", type=int, default=1)
    p.add_argument("-o", "--outdir", default="")
    p = sp.add_parser("send")
    p.add_argument("to")
    p.add_argument("subject")
    p.add_argument("body")
    p.add_argument("--cc", default="")
    p = sp.add_parser("draft")
    p.add_argument("to")
    p.add_argument("subject")
    p.add_argument("body")
    p.add_argument("--cc", default="")
    for name in ("star", "unstar", "mark-read", "mark-unread", "top", "untop", "delete"):
        p = sp.add_parser(name)
        p.add_argument("mail_id")
        p.add_argument("-f", "--folder", type=int, default=1)
    p = sp.add_parser("delete-permanent")
    p.add_argument("mail_id")
    p.add_argument("-f", "--folder", type=int, default=4)
    p = sp.add_parser("move")
    p.add_argument("mail_id")
    p.add_argument("--src", type=int, required=True)
    p.add_argument("--dst", type=int, required=True)
    p = sp.add_parser("search")
    p.add_argument("keyword")
    p.add_argument("-f", "--folder", type=int, default=0)
    sp.add_parser("contacts")
    sp.add_parser("notices")
    p = sp.add_parser("settings")
    p.add_argument("key", nargs="?", default="web")
    p = sp.add_parser("raw")
    p.add_argument("path")
    p.add_argument("--post")
    p = sp.add_parser("login", help="CAS SSO 纯 API 登录并缓存会话与凭据")
    p.add_argument("--user")
    p.add_argument("--pass", dest="pwd")
    p.add_argument("--no-save-credentials", action="store_true")
    p.add_argument("--reset-credentials", action="store_true")
    p = sp.add_parser("logout", help="退出登录并清除会话")
    p.add_argument("--clear-credentials", action="store_true")

    args = ap.parse_args()

    if args.cmd == "status":
        print(json.dumps(sgcc_auth.status_summary(), ensure_ascii=False, indent=2))
        return

    if args.cmd == "login":
        if args.reset_credentials:
            sgcc_auth.clear_state(clear_credentials=True)
        try:
            u, p_ = args.user, args.pwd
            if not (u and p_):
                try:
                    u, p_ = sgcc_auth.read_credentials(u, p_)
                except sgcc_auth.NeedCredentials:
                    u, p_ = sgcc_auth.prompt_credentials()
            sess = sgcc_auth.login_and_save(
                u,
                p_,
                save_creds=(not args.no_save_credentials),
            )
            print("登录成功:", sess.get("addr") or "(未返回)", "/", sess.get("display") or "(未返回)")
            return
        except sgcc_auth.NeedCredentials as e:
            print(str(e), file=sys.stderr)
            sys.exit(2)
        except sgcc_auth.RiskBlockedError as e:
            print("风控拦截: " + str(e), file=sys.stderr)
            sys.exit(3)
        except sgcc_auth.AuthError as e:
            print("登录失败: " + str(e), file=sys.stderr)
            sys.exit(1)

    if args.cmd == "logout":
        res = sgcc_auth.clear_state(clear_credentials=args.clear_credentials)
        print(
            "已清理会话文件(%d 个)%s"
            % (len(res["removed"]), "，已同步清除缓存凭据" if args.clear_credentials else "（保留缓存凭据）")
        )
        return

    m = load(args)
    try:
        _disp(args, m)
    except NotLoggedIn:
        print("邮箱会话已失效，尝试级联免密/自动续签...", file=sys.stderr)
        try:
            sgcc_auth.ensure_session(force=True, verbose=False)
            sf = find_session(getattr(args, "session", None))
            _disp(args, SGCCMail(session_file=sf))
        except sgcc_auth.NeedCredentials as e2:
            print(str(e2), file=sys.stderr)
            sys.exit(2)
        except sgcc_auth.RiskBlockedError as e2:
            print("风控拦截: " + str(e2), file=sys.stderr)
            sys.exit(3)
        except (sgcc_auth.AuthError, SGCCMailError) as e2:
            print("自动续签失败: " + str(e2), file=sys.stderr)
            sys.exit(1)
    except SGCCMailError as e:
        print("ERR: " + str(e), file=sys.stderr)
        sys.exit(1)
    except sgcc_auth.AuthError as e:
        print("AUTH: " + str(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
