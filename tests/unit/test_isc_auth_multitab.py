"""ISC OAuth 多标签并发 state 池与换号 next_url 归位单测。"""

import base64
import json
import re


def _serialize(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state).encode("utf8")).decode("ascii")


def _deserialize(raw: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf8"))


def test_isc_auth_multitab_state_helpers():
    """直接校验 isc_auth.py 中的多标签并发池编码与跨账号 next_url 纠正逻辑。"""
    src = open("deploy/hub/isc_auth.py", encoding="utf-8").read()
    ns = {
        "re": re,
        "_deserialize_state": _deserialize,
        "_serialize_state": _serialize,
    }
    # 提取纯函数定义段验证（宿主机单测环境无需预装 oauthenticator）
    start = src.index("_MAX_CONCURRENT_STATES =")
    end = src.index("class IscLoginHandler")
    exec(src[start:end], ns)

    decode = ns["_decode_cookie_states"]
    norm = ns["_normalize_next_url_for_user"]

    # 1. 兼容旧版单 state_id Cookie
    legacy = _serialize({"state_id": "s1", "next_url": "/services/platform/ops"})
    assert decode(legacy) == {"s1": {"state_id": "s1", "next_url": "/services/platform/ops"}}

    # 2. 多标签并发：Tab A 发起 s1 后，后台 Tab B 发起 s2，s1 与 s2 均保留在池中不互相覆盖
    pooled = _serialize({
        "state_id": "s2",
        "next_url": "/hub/user/huy/",
        "states": {
            "s1": {"state_id": "s1", "next_url": "/services/platform/ops"},
            "s2": {"state_id": "s2", "next_url": "/hub/user/huy/"},
        },
    })
    decoded = decode(pooled)
    assert "s1" in decoded and "s2" in decoded
    assert decoded["s1"]["next_url"] == "/services/platform/ops"

    # 3. 换号登录时残留前一位用户的 /user/huy/ 或 /hub/user/huy/ 自动归位到新登录人本人工作台
    assert norm("/hub/user/huy/", "dengjl4430") == "/user/dengjl4430/"
    assert norm("/user/huy/lab", "dengjl4430") == "/user/dengjl4430/"
    assert norm("/user/dengjl4430/", "dengjl4430") == "/user/dengjl4430/"
    assert norm("/services/platform/ops", "dengjl4430") == "/services/platform/ops"

    # 4. 直连 /services/platform/ops 未登录跳 Hub 完成 ISC 回调时，仅清旧会话 dsh-platform-session，严禁误删进行中的 dsh-platform-oauth
    assert 'clear_cookie("dsh-platform-session"' in src
    assert 'clear_cookie("dsh-platform-oauth"' not in src
