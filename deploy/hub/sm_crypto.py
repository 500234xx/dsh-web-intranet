"""纯 Python 标准库国密 SM3 (GB/T 32905) 与 SM2 (GB/T 32918 sm2p256v1) 实现。

供重庆内网 ISC-SSO（cas_direct 过渡模式）与本地高保真模拟器（mock-isc）使用：
- 零第三方密码学依赖，完全兼容纯离线 Linux 容器与 Windows 开发环境；
- 与重庆 ISC 前端 `aostaritEncrypt`（sm_encrypt.js 非 IE8 分支）逐字节等价：
  - SM3 严格使用 0x80 尾部填充；
  - SM2 使用 sm2p256v1 标准曲线、C1C3C2 顺序、ASN.1 DER 小写十六进制密文；
  - `encrypt_field(v, pubkey) = SM2_DER_HEX(SM3(v).lower() + Random8 + v)`；
  - 防重放签名 `sign = SM3(f"{requestTime},{nonce}").lower()`。
"""

from __future__ import annotations

import hmac
import secrets
import struct
import time
import uuid

# ---- SM3 (GB/T 32905-2016) ----

_M32 = 0xFFFFFFFF
_SM3_IV = (
    0x7380166F,
    0x4914B2B9,
    0x172442D7,
    0xDA8A0600,
    0xA96F30BC,
    0x163138AA,
    0xE38DEE4D,
    0xB0FB0E4E,
)


def _rotl32(x: int, n: int) -> int:
    n &= 31
    if n == 0:
        return x & _M32
    return ((x << n) | (x >> (32 - n))) & _M32


def _p0(x: int) -> int:
    return x ^ _rotl32(x, 9) ^ _rotl32(x, 17)


def _p1(x: int) -> int:
    return x ^ _rotl32(x, 15) ^ _rotl32(x, 23)


def sm3_digest(data: bytes) -> bytes:
    """计算输入字节串的 32 字节 SM3 摘要（尾部填充严格为 0x80）。"""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("sm3_digest expects bytes")
    raw = bytes(data)
    bit_len = len(raw) * 8
    pad_zeros = (56 - (len(raw) + 1) % 64) % 64
    padded = raw + b"\x80" + (b"\x00" * pad_zeros) + struct.pack(">Q", bit_len)

    v = list(_SM3_IV)
    for offset in range(0, len(padded), 64):
        w = list(struct.unpack(">16I", padded[offset : offset + 64]))
        for j in range(16, 68):
            w.append(
                _p1(w[j - 16] ^ w[j - 9] ^ _rotl32(w[j - 3], 15))
                ^ _rotl32(w[j - 13], 7)
                ^ w[j - 6]
            )
        w1 = [w[j] ^ w[j + 4] for j in range(64)]

        a, b, c, d, e, f, g, h = v
        for j in range(64):
            t_j = 0x79CC4519 if j < 16 else 0x7A879D8A
            ss1 = _rotl32((_rotl32(a, 12) + e + _rotl32(t_j, j % 32)) & _M32, 7)
            ss2 = ss1 ^ _rotl32(a, 12)
            if j < 16:
                ff = a ^ b ^ c
                gg = e ^ f ^ g
            else:
                ff = (a & b) | (a & c) | (b & c)
                gg = (e & f) | ((~e & _M32) & g)
            tt1 = (ff + d + ss2 + w1[j]) & _M32
            tt2 = (gg + h + ss1 + w[j]) & _M32
            d = c
            c = _rotl32(b, 9)
            b = a
            a = tt1
            h = g
            g = _rotl32(f, 19)
            f = e
            e = _p0(tt2)

        v[0] ^= a
        v[1] ^= b
        v[2] ^= c
        v[3] ^= d
        v[4] ^= e
        v[5] ^= f
        v[6] ^= g
        v[7] ^= h

    return struct.pack(">8I", *v)


def sm3_hex(data: bytes | str) -> str:
    """计算小写 64 位十六进制 SM3 摘要。"""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return sm3_digest(data).hex()


# ---- SM2 (GB/T 32918 sm2p256v1) ----

SM2_P = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFF
SM2_A = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFC
SM2_B = 0x28E9FA9E9D9F5E344D5A9E4BCF6509A7F39789F515AB8F92DDBCBD414D940E93
SM2_N = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFF7203DF6B21C6052B53BBF40939D54123
SM2_GX = 0x32C4AE2C1F1981195F9904466A39C9948FE30BBFF2660BE1715A4589334C74C7
SM2_GY = 0xBC3736A2F4F6779C59BDCEE36B692153D0A9877CC62A474002DF32E52139F0A0

RANDOM8_ALPHABET = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"


def _is_on_curve(x: int, y: int) -> bool:
    if not (0 <= x < SM2_P and 0 <= y < SM2_P):
        return False
    return (y * y - (x * x * x + SM2_A * x + SM2_B)) % SM2_P == 0


def _jac_double(pt: tuple[int, int, int] | None) -> tuple[int, int, int] | None:
    if pt is None:
        return None
    x1, y1, z1 = pt
    if y1 == 0 or z1 == 0:
        return None
    p = SM2_P
    zz = (z1 * z1) % p
    # SM2_A == -3 (mod p), enabling fast M = 3*(X1 - Z1^2)*(X1 + Z1^2)
    m = (3 * (x1 - zz) * (x1 + zz)) % p
    yy = (y1 * y1) % p
    s = (4 * x1 * yy) % p
    x3 = (m * m - 2 * s) % p
    y3 = (m * (s - x3) - 8 * yy * yy) % p
    z3 = (2 * y1 * z1) % p
    return (x3, y3, z3)


def _jac_add(
    p1: tuple[int, int, int] | None,
    p2: tuple[int, int, int] | None,
) -> tuple[int, int, int] | None:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1, z1 = p1
    x2, y2, z2 = p2
    p = SM2_P
    z1z1 = (z1 * z1) % p
    z2z2 = (z2 * z2) % p
    u1 = (x1 * z2z2) % p
    u2 = (x2 * z1z1) % p
    s1 = (y1 * z2 * z2z2) % p
    s2 = (y2 * z1 * z1z1) % p
    if u1 == u2:
        if s1 != s2:
            return None
        return _jac_double(p1)
    h = (u2 - u1) % p
    r = (s2 - s1) % p
    hh = (h * h) % p
    hhh = (h * hh) % p
    v = (u1 * hh) % p
    x3 = (r * r - hhh - 2 * v) % p
    y3 = (r * (v - x3) - s1 * hhh) % p
    z3 = (h * z1 * z2) % p
    return (x3, y3, z3)


def _jac_to_affine(pt: tuple[int, int, int] | None) -> tuple[int, int] | None:
    if pt is None or pt[2] == 0:
        return None
    x, y, z = pt
    p = SM2_P
    z_inv = pow(z, p - 2, p)
    z_inv2 = (z_inv * z_inv) % p
    z_inv3 = (z_inv2 * z_inv) % p
    return ((x * z_inv2) % p, (y * z_inv3) % p)


def _point_mul(k: int, x: int, y: int) -> tuple[int, int] | None:
    k %= SM2_N
    if k == 0:
        return None
    acc: tuple[int, int, int] | None = None
    addend: tuple[int, int, int] | None = (x % SM2_P, y % SM2_P, 1)
    while k > 0:
        if k & 1:
            acc = _jac_add(acc, addend)
        addend = _jac_double(addend)
        k >>= 1
    return _jac_to_affine(acc)


def _kdf(z: bytes, klen: int) -> bytes:
    if klen <= 0:
        return b""
    out = bytearray()
    ct = 1
    while len(out) < klen:
        out.extend(sm3_digest(z + struct.pack(">I", ct)))
        ct += 1
    return bytes(out[:klen])


def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    buf = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(buf)]) + buf


def _der_int(val: int) -> bytes:
    if val < 0:
        raise ValueError("DER positive integer required")
    raw = val.to_bytes(max(1, (val.bit_length() + 7) // 8), "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return b"\x02" + _der_len(len(raw)) + raw


def _der_octet(data: bytes) -> bytes:
    return b"\x04" + _der_len(len(data)) + data


def _read_der_tlv(buf: bytes, pos: int, expected_tag: int) -> tuple[bytes, int]:
    if pos >= len(buf) or buf[pos] != expected_tag:
        raise ValueError(f"Invalid DER tag at offset {pos}: expected 0x{expected_tag:02x}")
    pos += 1
    if pos >= len(buf):
        raise ValueError("Truncated DER length")
    first = buf[pos]
    pos += 1
    if first < 0x80:
        length = first
    else:
        nbytes = first & 0x7F
        if nbytes == 0 or pos + nbytes > len(buf):
            raise ValueError("Invalid DER indefinite/truncated length")
        length = int.from_bytes(buf[pos : pos + nbytes], "big")
        pos += nbytes
    if pos + length > len(buf):
        raise ValueError("Truncated DER value")
    return buf[pos : pos + length], pos + length


def parse_sm2_pubkey(pubkey_hex: str) -> tuple[int, int]:
    """解析 130 位（04 开头）或 128 位十六进制 SM2 公钥，并校验点在曲线上。"""
    clean = str(pubkey_hex or "").strip().lower()
    if clean.startswith("04") and len(clean) == 130:
        clean = clean[2:]
    if len(clean) != 128:
        raise ValueError("SM2 public key must be 128 or 130 hex chars")
    px = int(clean[:64], 16)
    py = int(clean[64:128], 16)
    if not _is_on_curve(px, py):
        raise ValueError("SM2 public key point is not on sm2p256v1")
    return px, py


def sm2_generate_keypair() -> tuple[int, str]:
    """生成一对 SM2 密钥（私钥整数 + 04 开头 130 位小写 hex 公钥），供模拟器与单测使用。"""
    priv = secrets.randbelow(SM2_N - 2) + 1
    pub = _point_mul(priv, SM2_GX, SM2_GY)
    if pub is None:
        raise RuntimeError("Failed to generate SM2 keypair")
    pub_hex = "04" + pub[0].to_bytes(32, "big").hex() + pub[1].to_bytes(32, "big").hex()
    return priv, pub_hex


def sm2_encrypt_der_hex(pubkey_hex: str, plaintext: bytes) -> str:
    """SM2 公钥加密（C1C3C2 顺序），输出 ASN.1 DER 小写十六进制字符串。"""
    if not plaintext:
        raise ValueError("SM2 plaintext must be non-empty")
    px, py = parse_sm2_pubkey(pubkey_hex)
    for _ in range(32):
        k = secrets.randbelow(SM2_N - 1) + 1
        c1 = _point_mul(k, SM2_GX, SM2_GY)
        s = _point_mul(k, px, py)
        if c1 is None or s is None:
            continue
        x2b = s[0].to_bytes(32, "big")
        y2b = s[1].to_bytes(32, "big")
        t = _kdf(x2b + y2b, len(plaintext))
        if not any(t):
            continue
        c2 = bytes(m ^ kb for m, kb in zip(plaintext, t))
        c3 = sm3_digest(x2b + plaintext + y2b)
        body = _der_int(c1[0]) + _der_int(c1[1]) + _der_octet(c3) + _der_octet(c2)
        return (b"\x30" + _der_len(len(body)) + body).hex()
    raise RuntimeError("SM2 encryption exhausted KDF retries")


def sm2_decrypt_der_hex(priv_key: int, der_hex: str) -> bytes:
    """解密 ASN.1 DER 小写十六进制 SM2 密文（C1C3C2 顺序）并校验 C3 完整性。"""
    raw = bytes.fromhex(str(der_hex or "").strip())
    seq, end = _read_der_tlv(raw, 0, 0x30)
    if end != len(raw):
        raise ValueError("Trailing bytes after DER SEQUENCE")
    x1_b, pos = _read_der_tlv(seq, 0, 0x02)
    y1_b, pos = _read_der_tlv(seq, pos, 0x02)
    c3, pos = _read_der_tlv(seq, pos, 0x04)
    c2, pos = _read_der_tlv(seq, pos, 0x04)
    if pos != len(seq):
        raise ValueError("Trailing fields inside SM2 DER SEQUENCE")
    x1 = int.from_bytes(x1_b, "big")
    y1 = int.from_bytes(y1_b, "big")
    if not _is_on_curve(x1, y1):
        raise ValueError("SM2 C1 point is not on curve")
    s = _point_mul(priv_key, x1, y1)
    if s is None:
        raise ValueError("Invalid SM2 shared secret")
    x2b = s[0].to_bytes(32, "big")
    y2b = s[1].to_bytes(32, "big")
    t = _kdf(x2b + y2b, len(c2))
    if not any(t):
        raise ValueError("SM2 KDF derived all-zero mask")
    plain = bytes(cb ^ kb for cb, kb in zip(c2, t))
    expected_c3 = sm3_digest(x2b + plain + y2b)
    if not hmac.compare_digest(expected_c3, c3):
        raise ValueError("SM2 C3 integrity check failed")
    return plain


def random8() -> str:
    """生成与重庆 ISC 前端字符集一致的 8 位安全随机盐。"""
    return "".join(secrets.choice(RANDOM8_ALPHABET) for _ in range(8))


def encrypt_isc_field(value: str, pubkey_hex: str) -> str:
    """重庆 ISC 前端字段加密：SM2_DER_HEX(SM3(v).lower() + Random8 + v)。"""
    raw = str(value)
    payload = f"{sm3_hex(raw)}{random8()}{raw}".encode("utf-8")
    return sm2_encrypt_der_hex(pubkey_hex, payload)


def unwrap_isc_field(priv_key: int, der_hex: str) -> str:
    """解包并校验 `encrypt_isc_field` 产出的密文（供 mock-isc 与单测验密）。"""
    plain = sm2_decrypt_der_hex(priv_key, der_hex).decode("utf-8")
    if len(plain) < 72:
        raise ValueError("ISC encrypted field payload too short")
    digest_hex = plain[:64]
    value = plain[72:]
    if not hmac.compare_digest(sm3_hex(value), digest_hex.lower()):
        raise ValueError("ISC encrypted field SM3 checksum mismatch")
    return value


def make_anti_replay() -> tuple[str, str, str]:
    """生成重庆 ISC 防重放三元组：(requestTime, nonce, sign)。"""
    req_time = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    sign = sm3_hex(f"{req_time},{nonce}")
    return req_time, nonce, sign


def verify_anti_replay(request_time: str, nonce: str, sign: str) -> bool:
    """校验重庆 ISC 防重放签名。"""
    if not request_time or not nonce or not sign:
        return False
    expected = sm3_hex(f"{request_time},{nonce}")
    return hmac.compare_digest(expected, str(sign).strip().lower())
