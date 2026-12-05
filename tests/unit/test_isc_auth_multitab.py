"""ISC CAS 3.0 多受信任域名回调对齐、换号 next_url 归位与 Cookie 边界单测。"""

from pathlib import Path
import importlib.util
import types


def _load_hub_isc_auth():
    repo_root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("hub_isc_auth_multitab", repo_root / "deploy/hub/isc_auth.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_isc_auth_multitab_state_helpers():
    """校验 isc_auth.py 中的换号 next_url 纠正、受信任 Host 动态回调对齐及 Cookie 边界。"""
    src = Path("deploy/hub/isc_auth.py").read_text(encoding="utf-8")
    mod = _load_hub_isc_auth()

    norm = mod._normalize_next_url_for_user
    safe_next = mod._safe_next_url

    # 1. 阻断开放重定向，仅接受站内安全相对路径
    assert safe_next("https://evil.example/phish") == ""
    assert safe_next("//evil.example/phish") == ""
    assert safe_next("/services/platform/ops") == "/services/platform/ops"

    # 2. 换号登录时残留前一位用户的 /user/huy/ 或 /hub/user/huy/ 自动归位到新登录人本人工作台
    assert norm("/hub/user/huy/", "zhangsan") == "/user/zhangsan/"
    assert norm("/user/huy/lab", "zhangsan") == "/user/zhangsan/"
    assert norm("/user/zhangsan/", "zhangsan") == "/user/zhangsan/"
    assert norm("/services/platform/ops", "zhangsan") == "/services/platform/ops"

    # 3. 多受信任域名/IP 访问时，CAS 回调地址按请求 Host 动态对齐，未受信任 Host 严格回退默认 callback_url
    authn = mod.IscCasAuthenticator(
        cas_callback_url="http://10.0.0.10:31081/hub/cas_callback",
        trusted_hosts="10.0.0.10:31081,dsh.cq.sgcc.com.cn:31081",
    )
    fake_trusted_handler = types.SimpleNamespace(
        request=types.SimpleNamespace(host="dsh.cq.sgcc.com.cn:31081", protocol="http", headers={})
    )
    assert authn.resolve_callback_url(fake_trusted_handler) == "http://dsh.cq.sgcc.com.cn:31081/hub/cas_callback"

    fake_spoof_handler = types.SimpleNamespace(
        request=types.SimpleNamespace(host="attacker.example:31081", protocol="http", headers={})
    )
    assert authn.resolve_callback_url(fake_spoof_handler) == "http://10.0.0.10:31081/hub/cas_callback"

    # 4. 直连 /services/platform/ops 未登录跳 Hub 完成 ISC 回调时，仅清旧会话 dsh-platform-session，严禁误删 dsh-platform-oauth
    assert 'clear_cookie("dsh-platform-session"' in src
    assert 'clear_cookie("dsh-platform-oauth"' not in src
