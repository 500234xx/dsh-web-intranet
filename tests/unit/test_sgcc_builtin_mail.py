"""内置国网内网邮箱纯 API 技能、首屏专员、内网账号密码弹窗插件与预设出站白名单单元测试。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.builtin_capabilities import BUILTIN_DIGITAL_EMPLOYEES, BUILTIN_GENERAL_SKILLS
from app.security import DEFAULT_INTRANET_EGRESS_ALLOW_RULES, EgressWhitelistStore

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILTIN_MAIL_SCRIPTS = REPO_ROOT / "deploy" / "platform" / "app" / "builtin_scripts" / "sgcc_mail"
SSO_AUTH_TGZ = REPO_ROOT / "deploy" / "instance" / "vendor-plugins" / "dsh-sgcc-sso-auth-1.0.0.tgz"


def test_default_intranet_egress_allow_rules_seeded_idempotently():
    """验证 3 条确定内网出站放行白名单幂等播种，在严格 whitelist 模式下默认放行，且重启不覆盖管理员停用操作。"""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    store = EgressWhitelistStore(engine)
    store.ensure()
    store.seed_defaults()
    store.seed_defaults()

    rules = {r["target"]: r for r in store.list_rules()}
    assert len(DEFAULT_INTRANET_EGRESS_ALLOW_RULES) == 3
    for host, _ in DEFAULT_INTRANET_EGRESS_ALLOW_RULES:
        assert host in rules
        assert rules[host]["rule_type"] == "allow"
        assert rules[host]["enabled"] is True

    store.set_mode("whitelist", actor="admin")
    assert store.is_url_allowed("http://cas.cq.sgcc.com.cn/isc_sso/login")[0] is True
    assert store.is_url_allowed("http://portalnew.cq.sgcc.com.cn/up/task/rest/email/mailSso?optype=2")[0] is True
    assert store.is_url_allowed("http://mailgw.sgcc.com.cn/user/?q=webim")[0] is True
    assert store.is_url_allowed("https://untrusted.example.com/")[0] is False

    store.set_enabled(rules["mailgw.sgcc.com.cn"]["id"], False)
    store.seed_defaults()
    after = {r["target"]: r for r in store.list_rules()}
    assert after["mailgw.sgcc.com.cn"]["enabled"] is False
    assert store.is_url_allowed("http://mailgw.sgcc.com.cn/user/?q=webim")[0] is False


def test_builtin_mail_skill_preset_and_sso_auth_plugin_parity(tmp_path: Path):
    """验证内置邮件技能默认收口归入通用助手、虚构邮件专员已退役、国密向量、非 TTY 退出码与本地弹窗插件包同源一致。"""
    assert all(p["item"] != "preset-intranet-mail" for p in BUILTIN_DIGITAL_EMPLOYEES)
    defaults_js = (REPO_ROOT / "deploy" / "instance" / "plugins" / "dsh-web-market" / "src" / "defaults.js").read_text("utf-8")
    presets_mjs = (REPO_ROOT / "deploy" / "instance" / "plugins" / "dsh-web-market" / "presets.mjs").read_text("utf-8")
    assert "'sgcc-intranet-mail'" in defaults_js
    assert "'sgcc-intranet-mail'" in presets_mjs

    skill = next(s for s in BUILTIN_GENERAL_SKILLS if s["item"] == "sgcc-intranet-mail")
    assert skill["default_enabled"] is True
    assert {f["path"] for f in skill["files"]} == {
        "scripts/sm_crypto.py",
        "scripts/sgcc_auth.py",
        "scripts/sgcc_mail_api.py",
        "scripts/sgcc_mail_cli.py",
    }

    # 验证 SM3 标准测试向量与非 TTY 无凭据立即返回退出码 2（绝不阻塞 getpass）
    sys.path.insert(0, str(BUILTIN_MAIL_SCRIPTS))
    import sm_crypto

    assert sm_crypto.sm3(b"abc").hex() == "66c7f0f462eeedd9d1f2d46bdc10e4e24167c4875cf2f7a2297da02b8f4ba8e0"
    assert sm_crypto.sm3(b"abcd" * 16).hex() == "debe9ff92275b8a138604889c18e5a4d6fdb70e5387e5765293dcba39c0c5732"

    r_no_cred = subprocess.run(
        [sys.executable, str(BUILTIN_MAIL_SCRIPTS / "sgcc_mail_cli.py"), "msgs"],
        env={**os.environ, "SGCC_SSO_STATE_DIR": str(tmp_path / "empty-state")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert r_no_cred.returncode == 2
    assert "内网账号" in r_no_cred.stderr

    # 验证 vendor-plugins/dsh-sgcc-sso-auth-1.0.0.tgz 结构及与内置脚本同源
    assert SSO_AUTH_TGZ.is_file()
    with tarfile.open(SSO_AUTH_TGZ, "r:gz") as tf:
        names = set(tf.getnames())
        for req in (
            "package/package.json",
            "package/cordis.patch.yml",
            "package/host.js",
            "package/lib/client.js",
            "package/scripts/sm_crypto.py",
            "package/scripts/sgcc_auth.py",
        ):
            assert req in names, f"missing {req} in {SSO_AUTH_TGZ}"
        meta = json.loads(tf.extractfile("package/package.json").read().decode("utf-8"))
        assert meta["name"] == "dsh-sgcc-sso-auth"
        assert meta["dsh"]["kind"] == "plugin"
        assert meta["dsh"]["category"] == "plugin"
        for shared_py in ("sm_crypto.py", "sgcc_auth.py"):
            in_tgz = tf.extractfile(f"package/scripts/{shared_py}").read().replace(b"\r\n", b"\n")
            in_repo = (BUILTIN_MAIL_SCRIPTS / shared_py).read_bytes().replace(b"\r\n", b"\n")
            assert in_tgz == in_repo
