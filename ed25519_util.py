"""Minimal pure-Python RFC 8032 Ed25519 signing helper (no external packages).

Provides:
- generate_keypair() -> (private_key_hex, public_key_hex)
- sign_message(private_key_hex, message_bytes) -> signature_hex
- verify_message(public_key_hex, message_bytes, signature_hex) -> bool
"""

import hashlib
import secrets

# Ed25519 curve constants (RFC 8032 Section 5.1)
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _modp_inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * _modp_inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = (x * _I) % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_BY = 4 * _modp_inv(5) % _P
_BX = _recover_x(_BY, 0)
_BASE = (_BX, _BY, 1, (_BX * _BY) % _P)
_NEUTRAL = (0, 1, 1, 0)


def _point_add(p, q):
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = 2 * _D * t1 * t2 % _P
    d = 2 * z1 * z2 % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _point_mul(scalar: int, point):
    result = _NEUTRAL
    addend = point
    while scalar > 0:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        scalar >>= 1
    return result


def _point_encode(point) -> bytes:
    x, y, z, _ = point
    z_inv = _modp_inv(z)
    x = (x * z_inv) % _P
    y = (y * z_inv) % _P
    encoded = bytearray(y.to_bytes(32, "little"))
    encoded[31] |= (x & 1) << 7
    return bytes(encoded)


def _point_decode(data: bytes):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _P)


def _expand_secret(seed: bytes) -> tuple[int, bytes]:
    h = bytearray(_sha512(seed))
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    scalar = int.from_bytes(h[:32], "little")
    prefix = bytes(h[32:])
    return scalar, prefix


def generate_keypair() -> tuple[str, str]:
    """Return (private_seed_hex, public_key_hex) for a new Ed25519 agent identity."""
    seed = secrets.token_bytes(32)
    scalar, _ = _expand_secret(seed)
    public_key = _point_encode(_point_mul(scalar, _BASE))
    return seed.hex(), public_key.hex()


def sign_message(private_key_hex: str, message: bytes) -> str:
    """Sign message bytes with an Ed25519 private seed hex string."""
    seed = bytes.fromhex(private_key_hex)
    if len(seed) != 32:
        raise ValueError("Ed25519 private seed must be 32 bytes.")
    scalar, prefix = _expand_secret(seed)
    public_key = _point_encode(_point_mul(scalar, _BASE))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_point = _point_encode(_point_mul(r, _BASE))
    k = int.from_bytes(_sha512(r_point + public_key + message), "little") % _L
    s = (r + k * scalar) % _L
    return (r_point + s.to_bytes(32, "little")).hex()


def verify_message(public_key_hex: str, message: bytes, signature_hex: str) -> bool:
    """Verify an Ed25519 signature. Returns True only if valid."""
    try:
        public_key = bytes.fromhex(public_key_hex)
        signature = bytes.fromhex(signature_hex)
    except ValueError:
        return False
    if len(public_key) != 32 or len(signature) != 64:
        return False

    a_point = _point_decode(public_key)
    r_bytes = signature[:32]
    r_point = _point_decode(r_bytes)
    s = int.from_bytes(signature[32:], "little")
    if a_point is None or r_point is None or s >= _L:
        return False

    k = int.from_bytes(_sha512(r_bytes + public_key + message), "little") % _L
    lhs = _point_mul(s, _BASE)
    rhs = _point_add(r_point, _point_mul(k, a_point))
    return _point_encode(lhs) == _point_encode(rhs)
