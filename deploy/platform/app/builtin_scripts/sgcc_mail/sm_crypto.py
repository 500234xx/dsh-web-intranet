"""纯标准库实现 SM3 / SM2 加密 (sm2p256v1, C1C3C2, ASN.1 DER hex)。

与国网重庆 ISC-SSO 前端 aostaritEncrypt (sm_encrypt.js 非 IE8 分支) 逐字节对齐：
  sign(s)              = SM3(s).lower_hex
  encrypt_field(s, pk) = SM2_DER_HEX(SM3(s).lower_hex + Random8 + s)
纯 Python 标准库实现，零第三方依赖，适配内网离线容器镜像。
"""
from __future__ import annotations

import os
import secrets

# ---------------- SM3 (GB/T 32905.5-2016) ----------------
_IV = [
    0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
    0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E,
]
_M32 = 0xFFFFFFFF


def _rotl(x: int, n: int) -> int:
    n &= 31
    return ((x << n) | (x >> (32 - n))) & _M32 if n else x


def _p0(x: int) -> int:
    return x ^ _rotl(x, 9) ^ _rotl(x, 17)


def _p1(x: int) -> int:
    return x ^ _rotl(x, 15) ^ _rotl(x, 23)


def _compress(v: list[int], block: bytes) -> list[int]:
    w = [int.from_bytes(block[i * 4:i * 4 + 4], "big") for i in range(16)]
    for j in range(16, 68):
        x = w[j - 16] ^ w[j - 9] ^ _rotl(w[j - 3], 15)
        w.append((_p1(x) ^ _rotl(w[j - 13], 7) ^ w[j - 6]) & _M32)
    w1 = [w[j] ^ w[j + 4] for j in range(64)]
    a, b, c, d, e, f, g, h = v
    for j in range(64):
        t = 0x79CC4519 if j < 16 else 0x7A879D8A
        ss1 = _rotl((_rotl(a, 12) + e + _rotl(t, j & 31)) & _M32, 7)
        ss2 = ss1 ^ _rotl(a, 12)
        if j < 16:
            tt1 = (a ^ b ^ c) + d + ss2 + w1[j]
            tt2 = (e ^ f ^ g) + h + ss1 + w[j]
        else:
            tt1 = ((a & b) | (a & c) | (b & c)) + d + ss2 + w1[j]
            tt2 = ((e & f) | ((~e) & _M32 & g)) + h + ss1 + w[j]
        d, c, b, a = c, _rotl(b, 9), a, tt1 & _M32
        h, g, f = g, _rotl(f, 19), e
        e = _p0(tt2 & _M32)
    return [v[i] ^ x for i, x in ((0, a), (1, b), (2, c), (3, d), (4, e), (5, f), (6, g), (7, h))]


def sm3(msg: bytes) -> bytes:
    buf = bytearray(msg)
    bit_len = len(buf) * 8
    buf.append(0x80)
    while len(buf) % 64 != 56:
        buf.append(0x00)
    buf += bit_len.to_bytes(8, "big")
    v = list(_IV)
    for i in range(0, len(buf), 64):
        v = _compress(v, bytes(buf[i:i + 64]))
    return b"".join(x.to_bytes(4, "big") for x in v)


def sm3_hex(s: str) -> str:
    return sm3(s.encode("utf-8")).hex()


# ---------------- SM2 加密 (GB/T 32918.5, C1C3C2, ASN.1 DER) ----------------
_P = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFF
_A = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFC
_GX = 0x32C4AE2C1F1981195F9904466A39C9948FE30BBFF2660BE1715A4589334C74C7
_GY = 0xBC3736A2F4F6779C59BDCEE36B692153D0A9877CC62A474002DF32E52139F0A0
_N = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFF7203DF6B21C6052B53BBF40939D54123


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2:
        if (y1 + y2) % _P == 0:
            return None
        lam = (3 * x1 * x1 + _A) * pow(2 * y1, -1, _P) % _P
    else:
        lam = (y2 - y1) * pow((x2 - x1) % _P, -1, _P) % _P
    x3 = (lam * lam - x1 - x2) % _P
    return (x3, (lam * (x1 - x3) - y1) % _P)


def _mul(k: int, pt):
    r = None
    while k:
        if k & 1:
            r = _add(r, pt)
        pt = _add(pt, pt)
        k >>= 1
    return r


def _kdf(z: bytes, klen: int) -> bytes:
    ct, out = 1, b""
    while len(out) < klen:
        out += sm3(z + ct.to_bytes(4, "big"))
        ct += 1
    return out[:klen]


def _tlv(tag: int, body: bytes) -> bytes:
    if len(body) < 128:
        head = bytes([tag, len(body)])
    elif len(body) < 256:
        head = bytes([tag, 0x81, len(body)])
    else:
        head = bytes([tag, 0x82]) + len(body).to_bytes(2, "big")
    return head + body


def _der_int(x: int) -> bytes:
    b = x.to_bytes(max(1, (x.bit_length() + 7) // 8), "big")
    if b[0] & 0x80:
        b = b"\x00" + b
    return _tlv(0x02, b)


def sm2_encrypt_hex(plain: str, pubkey_hex: str) -> str:
    key = pubkey_hex.lower().replace(":", "")
    if len(key) > 128:
        key = key[-128:]
    pub = (int(key[:64], 16), int(key[64:128], 16))
    m = plain.encode("utf-8")
    while True:
        k = secrets.randbelow(_N - 1) + 1
        c1 = _mul(k, (_GX, _GY))
        x2, y2 = _mul(k, pub)
        t = _kdf(x2.to_bytes(32, "big") + y2.to_bytes(32, "big"), len(m))
        if not any(t):
            continue
        c2 = bytes(a ^ b for a, b in zip(m, t))
        c3 = sm3(x2.to_bytes(32, "big") + m + y2.to_bytes(32, "big"))
        body = _der_int(c1[0]) + _der_int(c1[1]) + _tlv(0x04, c3) + _tlv(0x04, c2)
        return _tlv(0x30, body).hex()


# ---------------- ISC-SSO 兼容层 ----------------
_RAND_CHARSET = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"


def rand_string(n: int = 8) -> str:
    return "".join(_RAND_CHARSET[b % len(_RAND_CHARSET)] for b in os.urandom(n))


def sign(s: str) -> str:
    return sm3_hex(s)


def encrypt_field(value: str, pubkey_hex: str) -> str:
    payload = sm3_hex(value) + rand_string(8) + value
    return sm2_encrypt_hex(payload, pubkey_hex)
