"""Signed releases: the in-app update installs only files that the owner of SongToMIDI signed.

A release has a list of its files with the SHA-256 of each one (release/latest.json) and an Ed25519 signature of that
list (release/latest.sig). The public key is in update.PUBLIC_KEYS; the private key stays on the owner's computer and
is never in the repository. So a changed file, a changed list or a push to GitHub by somebody else cannot get into an
update: the signature or a hash does not agree, and the update stops before anything runs.

Ed25519 here is the reference code of RFC 8032 (section 6), with the standard library only (the installer and the
release tool use it too). Only public data goes into verify(), so its speed does not tell anything to an attacker.
sign() is for tools/release.py on the owner's computer.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

APP = "SongToMIDI"

# ---- Ed25519 (RFC 8032) ----------------------------------------------------------------------------------------------

_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _add(a, b):
    A, B = (a[1] - a[0]) * (b[1] - b[0]) % _P, (a[1] + a[0]) * (b[1] + b[0]) % _P
    C, D = 2 * a[3] * b[3] * _D % _P, 2 * a[2] * b[2] % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F, G * H, F * G, E * H)


def _mul(s: int, p):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _equal(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _recover_x(y: int, sign: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * _inv(5) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _compress(p) -> bytes:
    zi = _inv(p[2])
    x, y = p[0] * zi % _P, p[1] * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _hash_q(data: bytes) -> int:
    return int.from_bytes(hashlib.sha512(data).digest(), "little") % _Q


def _expand(seed: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(seed: bytes) -> bytes:
    """The 32-byte public key of a 32-byte private key (the seed)."""
    if len(seed) != 32:
        raise ValueError("a private key has 32 bytes")
    return _compress(_mul(_expand(seed)[0], _G))


def sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _expand(seed)
    pub = _compress(_mul(a, _G))
    r = _hash_q(prefix + message)
    big_r = _compress(_mul(r, _G))
    s = (r + _hash_q(big_r + pub + message) * a) % _Q
    return big_r + int.to_bytes(s, 32, "little")


def verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    a = _decompress(public)
    r = _decompress(signature[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _Q:                                   # a second form of the same signature: refuse it (RFC 8032 5.1.7)
        return False
    h = _hash_q(signature[:32] + public + message)
    return _equal(_mul(s, _G), _add(r, _mul(h, a)))


# ---- the signed list of the files of a release -----------------------------------------------------------------------

class BadRelease(ValueError):
    """The release list, its signature or a file does not agree: install nothing."""


class NoKey(BadRelease):
    """This copy has no public key, so it cannot check an update (a copy made from the source, not a release)."""


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.strip().encode("ascii"), validate=True)


def check_signature(manifest: bytes, signature_text: str, keys) -> dict:
    """The release list, when one of the keys signed exactly these bytes. Raises BadRelease otherwise."""
    try:
        sig = unb64(signature_text)
    except ValueError as e:
        raise BadRelease("the signature of the update is damaged") from e
    if not any(verify(unb64(k), manifest, sig) for k in keys):
        raise BadRelease("the signature of the update is not correct")
    try:
        info = json.loads(manifest.decode("utf-8"))
    except ValueError as e:
        raise BadRelease("the list of the update is damaged") from e
    if not isinstance(info, dict) or info.get("app") != APP or not isinstance(info.get("files"), dict) \
            or not isinstance(info.get("version"), str) or not isinstance(info.get("tag"), str):
        raise BadRelease("the list of the update is not complete")
    if not all(isinstance(k, str) and isinstance(v, str) and len(v) == 64 for k, v in info["files"].items()):
        raise BadRelease("the list of the update is not complete")
    return info


def file_hashes(folder: Path) -> dict[str, str]:
    """{relative path with "/": SHA-256} of every file below folder. A link is refused (a release has none)."""
    folder = Path(folder)
    out: dict[str, str] = {}
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            if os.path.islink(os.path.join(root, name)):
                raise BadRelease(f"the update has a link in it: {name}")
        for name in files:
            p = Path(root) / name
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            out[p.relative_to(folder).as_posix()] = h.hexdigest()
    return out


def check_files(folder: Path, expected: dict[str, str]):
    """Every file in folder is on the signed list with the same hash, and every file on the list is there."""
    found = file_hashes(folder)
    extra = sorted(set(found) - set(expected))
    missing = sorted(set(expected) - set(found))
    changed = sorted(k for k in set(found) & set(expected) if found[k] != expected[k])
    if extra or missing or changed:
        first = (extra or missing or changed)[0]
        raise BadRelease(f"the files of the update do not agree with the signed list ({len(extra)} more, "
                         f"{len(missing)} missing, {len(changed)} changed; first: {first})")
