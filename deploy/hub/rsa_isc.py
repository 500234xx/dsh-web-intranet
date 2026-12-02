"""重庆 ISC 前端 `RsaUtils.js`（Dave Shapiro RSA）的纯 Python 标准库等价实现。

仅用于路线 B（`cas_direct`）口令上行加密：真实 ISC 登录页在 `isIE8=true`、
`encryptKey=<modulus>#<exponent>` 时，走 aostaritEncrypt 的 RSA 分支
（`smPass=false` 但口令字段以 `force=true` 仍强制加密）：

    cipher = RsaUtils.encryptedString(key, md5(pwd) + random8 + pwd)

算法特征（与 js 库逐字节一致）：
- 无 PKCS#1 填充；把明文字符串按 16-bit 小端拼成大整数，按 chunkSize 分块；
- 每块 `pow(block, e, n)`；结果按每 16-bit digit 输出 4 位小写 hex；多块以空格连接；
- `chunkSize = 2 * biHighIndex(modulus)`。

红线：payload 必须全部落在 [0,255]（ISC 口令/MD5/随机串均为 ASCII）；超出即拒绝，
避免与 JS `charCodeAt` 的 UTF-16 语义不一致产生错误密文。本模块只做纯运算，绝不落盘。
"""

from __future__ import annotations

import hashlib
import os

_RCHARS = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"


def random_string(length: int) -> str:
    """与 ISC 前端 getRandomString 同字母表（48 字符、去易混字符）的随机串。"""
    return "".join(_RCHARS[b % len(_RCHARS)] for b in os.urandom(length))


def _high_index(n: int) -> int:
    """最高非零 16-bit digit 的下标（等价 RSAUtils.biHighIndex）。"""
    if n == 0:
        return 0
    return (n.bit_length() + 15) // 16 - 1


def _chunk_size(modulus: int) -> int:
    return 2 * _high_index(modulus)


def _bi_to_hex(n: int) -> str:
    """等价 RSAUtils.biToHex：每 16-bit digit 输出 4 位小写 hex（高位 digit 保留补零）。"""
    digits = (n.bit_length() + 15) // 16
    return format(n, "x").rjust(digits * 4, "0")


def rsa_encrypted_string(modulus_hex: str, exponent_hex: str, plaintext: str) -> str:
    """复刻 RsaUtils.encryptedString（Dave Shapiro）对字符串做 RSA 公钥加密封装。"""
    n = int(modulus_hex, 16)
    e = int(exponent_hex, 16)
    if n <= 0 or e <= 0:
        raise ValueError("invalid RSA key material")
    chunk = _chunk_size(n)
    if chunk <= 0:
        raise ValueError("degenerate modulus")

    a = [ord(c) for c in plaintext]
    if any(v > 255 for v in a):
        raise ValueError("ISC RSA payload must be ASCII (code < 256)")

    while len(a) % chunk != 0:
        a.append(0)  # 等价 js: a[i++] = 0

    blocks: list[str] = []
    for start in range(0, len(a), chunk):
        block = int.from_bytes(bytes(a[start : start + chunk]), "little")
        blocks.append(_bi_to_hex(pow(block, e, n)))
    return " ".join(blocks)


def encrypt_isc_password(modulus_hex: str, exponent_hex: str, password: str, rand8: str | None = None) -> str:
    """按 ISC 前端公式封装口令：md5(pwd)hex + random8 + pwd → RSA encryptedString。"""
    rnd = rand8 if rand8 is not None else random_string(8)
    envelope = hashlib.md5(password.encode("utf-8")).hexdigest() + rnd + password
    return rsa_encrypted_string(modulus_hex, exponent_hex, envelope)
