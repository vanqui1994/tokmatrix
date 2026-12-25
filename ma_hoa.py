"""
Pure Python implementation of ma_hoa for AdsSpeed on macOS ARM64.
100% compatible drop-in replacement for ma_hoa.cp311-win_amd64.pyd.
"""
import hashlib
import hmac
import os
import sys
import base64

NHAN = b"ADX1:"
NHAN_ASSET = b"ADXB:"
NHAN_PYCE = b"ADXB:"

SALT_SHIP = b"ADSSPEED-muoi-asset-2026"
INFO_SHIP = b"adsspeed-v1-khoa-asset-ship"

SALT_FIELD = b"ADSSPEED-muoi-2026"
INFO_FIELD = b"adsspeed-v1-khoa-truong-lieu"

_CACHE_KHOA_SHIP = None
_CACHE_KHOA_FIELD = None

def _khoa_ship() -> bytes:
    global _CACHE_KHOA_SHIP
    if _CACHE_KHOA_SHIP is None:
        _CACHE_KHOA_SHIP = hashlib.pbkdf2_hmac("sha256", INFO_SHIP, SALT_SHIP, 60000, 32)
    return _CACHE_KHOA_SHIP

def _khoa_truong() -> bytes:
    global _CACHE_KHOA_FIELD
    if _CACHE_KHOA_FIELD is None:
        _CACHE_KHOA_FIELD = hashlib.pbkdf2_hmac("sha256", INFO_FIELD, SALT_FIELD, 60000, 32)
    return _CACHE_KHOA_FIELD

def _dong(key: bytes, nonce: bytes, count: int) -> bytes:
    blocks = []
    generated = 0
    i = 0
    while generated < count:
        blk = hmac.digest(key, nonce + i.to_bytes(4, "big"), "sha256")
        blocks.append(blk)
        generated += len(blk)
        i += 1
    return b"".join(blocks)[:count]

def giai_asset_bytes(data: bytes) -> bytes:
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    if not data.startswith(NHAN_ASSET):
        return bytes(data)
    if len(data) < 33:
        raise ValueError("Data too short")
    nonce = data[5:17]
    tag = data[17:33]
    ciphertext = data[33:]
    key = _khoa_ship()
    expected_tag = hmac.digest(key, nonce + ciphertext, "sha256")[:16]
    if tag != expected_tag:
        raise ValueError("Tag mismatch in giai_asset_bytes")
    keystream = _dong(key, nonce, len(ciphertext))
    return bytes(c ^ k for c, k in zip(ciphertext, keystream))

def ma_asset_bytes(plaintext: bytes, nonce: bytes = None) -> bytes:
    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("plaintext must be bytes")
    if nonce is None:
        nonce = os.urandom(12)
    key = _khoa_ship()
    keystream = _dong(key, nonce, len(plaintext))
    ciphertext = bytes(p ^ k for p, k in zip(plaintext, keystream))
    tag = hmac.digest(key, nonce + ciphertext, "sha256")[:16]
    return NHAN_ASSET + nonce + tag + ciphertext

def giai_asset(data_val) -> str:
    if isinstance(data_val, str):
        try:
            raw = base64.b64decode(data_val)
        except Exception:
            raw = data_val.encode("utf-8")
    else:
        raw = data_val
    dec = giai_asset_bytes(raw)
    return dec.decode("utf-8", errors="replace")

def ma_asset(text: str) -> str:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    enc = ma_asset_bytes(raw)
    return base64.b64encode(enc).decode("ascii")

def giai(val):
    if not val:
        return val
    if isinstance(val, str):
        if val.startswith("ADX1:") or val.startswith("ADXA:"):
            try:
                raw = base64.b64decode(val[5:])
                nonce = raw[:12]
                tag = raw[12:28]
                ct = raw[28:]
                key = _khoa_truong()
                if hmac.digest(key, nonce + ct, "sha256")[:16] != tag:
                    return val
                ks = _dong(key, nonce, len(ct))
                return bytes(c ^ k for c, k in zip(ct, ks)).decode("utf-8")
            except Exception:
                return val
        return val
    elif isinstance(val, (bytes, bytearray)):
        if val.startswith(b"ADX1:") or val.startswith(b"ADXA:"):
            try:
                raw = base64.b64decode(val[5:])
                nonce = raw[:12]
                tag = raw[12:28]
                ct = raw[28:]
                key = _khoa_truong()
                if hmac.digest(key, nonce + ct, "sha256")[:16] != tag:
                    return val
                ks = _dong(key, nonce, len(ct))
                return bytes(c ^ k for c, k in zip(ct, ks))
            except Exception:
                return val
        return val
    return val

def ma(val):
    if not val:
        return val
    key = _khoa_truong()
    nonce = os.urandom(12)
    if isinstance(val, str):
        raw = val.encode("utf-8")
        ks = _dong(key, nonce, len(raw))
        ct = bytes(p ^ k for p, k in zip(raw, ks))
        tag = hmac.digest(key, nonce + ct, "sha256")[:16]
        return "ADX1:" + base64.b64encode(nonce + tag + ct).decode("ascii")
    elif isinstance(val, (bytes, bytearray)):
        raw = bytes(val)
        ks = _dong(key, nonce, len(raw))
        ct = bytes(p ^ k for p, k in zip(raw, ks))
        tag = hmac.digest(key, nonce + ct, "sha256")[:16]
        return b"ADX1:" + base64.b64encode(nonce + tag + ct)
    return val

def ma_hoa_gan_may(val, hwid=None):
    return ma(val)
