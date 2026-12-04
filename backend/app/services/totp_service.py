"""
Pure-Python RFC 6238 TOTP (Google Authenticator / Authy / 1Password compatible)
and offline ISO/IEC 18004 QR Code SVG generator (zero external dependencies).
Secrets never leave the host machine.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import List, Optional
from urllib.parse import quote


# ---------------------------------------------------------------------------
# RFC 6238 TOTP (HMAC-SHA1, 6 digits, 30-second period)
# ---------------------------------------------------------------------------

def generate_totp_secret(num_bytes: int = 20) -> str:
    """Generate a 160-bit Base32 TOTP secret (no padding)."""
    raw = secrets.token_bytes(num_bytes)
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def format_secret_human(secret: str) -> str:
    """Format Base32 secret in 4-char groups for easy manual entry."""
    clean = secret.replace(" ", "").upper()
    return " ".join(clean[i : i + 4] for i in range(0, len(clean), 4))


def _decode_base32_secret(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").replace("-", "").upper()
    padding = (-len(cleaned)) % 8
    return base64.b32decode(cleaned + ("=" * padding), casefold=True)


def get_totp_code(
    secret: str,
    for_time: Optional[float] = None,
    step: int = 30,
    digits: int = 6,
) -> str:
    """Compute the RFC 6238 6-digit TOTP code for a given timestamp."""
    ts = time.time() if for_time is None else for_time
    counter = int(ts // step)
    key = _decode_base32_secret(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def verify_totp_code(
    secret: str,
    code: str,
    window: int = 1,
    step: int = 30,
    digits: int = 6,
    for_time: Optional[float] = None,
) -> bool:
    """Verify a user-supplied TOTP code allowing +/- `window` time steps for clock skew."""
    if not secret or not code:
        return False
    normalized = "".join(ch for ch in str(code) if ch.isdigit())
    if len(normalized) != digits:
        return False
    ts = time.time() if for_time is None else for_time
    try:
        for offset in range(-window, window + 1):
            expected = get_totp_code(secret, for_time=ts + (offset * step), step=step, digits=digits)
            if secrets.compare_digest(normalized, expected):
                return True
    except Exception:
        return False
    return False


def build_otpauth_uri(
    secret: str,
    account_name: str,
    issuer: str = "CrossPanel",
    digits: int = 6,
    period: int = 30,
) -> str:
    """Build standard otpauth://totp URI recognized by all authenticator apps."""
    label = f"{quote(issuer)}:{quote(account_name)}"
    return (
        f"otpauth://totp/{label}"
        f"?secret={secret.strip().upper()}"
        f"&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={digits}&period={period}"
    )


# ---------------------------------------------------------------------------
# Minimal Self-Contained ISO/IEC 18004 QR Code Generator (Byte Mode, ECC-L/M)
# Supports versions 1..10 (up to 213 UTF-8 bytes at ECC-M, ample for otpauth://)
# ---------------------------------------------------------------------------

# Version table for ECC Level M: (version, total_codewords, ec_codewords_per_block, num_blocks_g1, data_cw_g1, num_blocks_g2, data_cw_g2)
_QR_VER_M = [
    (1, 26, 10, 1, 16, 0, 0),
    (2, 44, 16, 1, 28, 0, 0),
    (3, 70, 26, 1, 44, 0, 0),
    (4, 100, 18, 2, 32, 0, 0),
    (5, 134, 24, 2, 43, 0, 0),
    (6, 172, 16, 4, 27, 0, 0),
    (7, 196, 18, 4, 31, 0, 0),
    (8, 242, 22, 2, 38, 2, 39),
    (9, 292, 22, 3, 36, 2, 37),
    (10, 346, 26, 4, 43, 1, 44),
    (11, 404, 30, 1, 50, 4, 51),
    (12, 466, 22, 6, 36, 2, 37),
]

_ALIGN_POS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
    11: [6, 30, 54],
    12: [6, 32, 58],
}

# Precompute GF(256) log/exp tables with primitive poly 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coeff in enumerate(poly):
            next_poly[j] ^= coeff
            next_poly[j + 1] ^= _gf_mul(coeff, factor)
        poly = next_poly
    return poly


def _rs_remainder(data: List[int], ec_len: int) -> List[int]:
    gen = _rs_generator_poly(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data) :]


def _encode_qr_matrix(text: str) -> List[List[bool]]:
    payload = text.encode("utf-8")
    n_bytes = len(payload)

    chosen = None
    for spec in _QR_VER_M:
        ver, _, _, b1, d1, b2, d2 = spec
        total_data_cw = b1 * d1 + b2 * d2
        count_bits = 8 if ver <= 9 else 16
        # 4 mode bits + count_bits + payload bits
        needed_bits = 4 + count_bits + n_bytes * 8
        if needed_bits <= total_data_cw * 8:
            chosen = spec
            break
    if chosen is None:
        raise ValueError("Payload too long for QR code")

    ver, total_cw, ec_per_blk, b1, d1, b2, d2 = chosen
    total_data_cw = b1 * d1 + b2 * d2
    count_bits = 8 if ver <= 9 else 16

    # Build bit stream: Byte mode (0100) + length + payload bytes
    bits: List[int] = []

    def append_bits(val: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    append_bits(0b0100, 4)
    append_bits(n_bytes, count_bits)
    for byte in payload:
        append_bits(byte, 8)

    cap_bits = total_data_cw * 8
    terminator = min(4, cap_bits - len(bits))
    append_bits(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: List[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        data_cw.append(val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[pad_idx])
        pad_idx ^= 1

    # Split into RS blocks & interleave
    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    pos = 0
    for _ in range(b1):
        blk = data_cw[pos : pos + d1]
        pos += d1
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_per_blk))
    for _ in range(b2):
        blk = data_cw[pos : pos + d2]
        pos += d2
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_per_blk))

    final_cw: List[int] = []
    max_data_len = max(d1, d2)
    for i in range(max_data_len):
        for blk in data_blocks:
            if i < len(blk):
                final_cw.append(blk[i])
    for i in range(ec_per_blk):
        for blk in ec_blocks:
            final_cw.append(blk[i])

    # Create module matrix & function mask
    size = ver * 4 + 17
    modules: List[List[bool]] = [[False] * size for _ in range(size)]
    is_func: List[List[bool]] = [[False] * size for _ in range(size)]

    def set_func(x: int, y: int, dark: bool) -> None:
        modules[y][x] = dark
        is_func[y][x] = True

    def draw_finder(cx: int, cy: int) -> None:
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                xx, yy = cx + dx, cy + dy
                if 0 <= xx < size and 0 <= yy < size:
                    dist = max(abs(dx), abs(dy))
                    set_func(xx, yy, dist != 2 and dist != 4)

    def draw_alignment(cx: int, cy: int) -> None:
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                set_func(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    # Timing patterns
    for i in range(size):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    # Finder patterns
    draw_finder(3, 3)
    draw_finder(size - 4, 3)
    draw_finder(3, size - 4)

    # Alignment patterns
    align = _ALIGN_POS[ver]
    for ay in align:
        for ax in align:
            if (ax == 6 and ay == 6) or (ax == 6 and ay == size - 7) or (ax == size - 7 and ay == 6):
                continue
            draw_alignment(ax, ay)

    # Reserve format info areas (will overwrite with actual format bits later)
    for i in range(9):
        if i != 6:
            set_func(8, i, False)
            set_func(i, 8, False)
    for i in range(8):
        set_func(size - 1 - i, 8, False)
        set_func(8, size - 1 - i, False)
    set_func(8, size - 8, True)  # Dark module

    # Version info for ver >= 7
    if ver >= 7:
        rem = ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        ver_bits = (ver << 12) | rem
        for i in range(18):
            bit = bool((ver_bits >> i) & 1)
            a = size - 11 + (i % 3)
            b = i // 3
            set_func(a, b, bit)
            set_func(b, a, bit)

    # Place data bits in zigzag
    code_bits: List[bool] = []
    for cw in final_cw:
        for shift in range(7, -1, -1):
            code_bits.append(bool((cw >> shift) & 1))

    bit_idx = 0
    upward = True
    right = size - 1
    while right >= 1:
        if right == 6:
            right -= 1
        for vert in range(size):
            y = (size - 1 - vert) if upward else vert
            for j in range(2):
                x = right - j
                if not is_func[y][x]:
                    dark = code_bits[bit_idx] if bit_idx < len(code_bits) else False
                    bit_idx += 1
                    modules[y][x] = dark
        upward = not upward
        right -= 2

    # Apply mask 0 ((x + y) % 2 == 0) — simple, fast, 100% spec compliant
    mask_id = 0
    for y in range(size):
        for x in range(size):
            if not is_func[y][x] and ((x + y) % 2 == 0):
                modules[y][x] = not modules[y][x]

    # Write format info for ECC Level M (00) + mask 0 (000) -> data = 0b00000
    fmt_data = (0b00 << 3) | mask_id
    rem = fmt_data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    fmt_bits = ((fmt_data << 10) | rem) ^ 0x5412

    for i in range(6):
        modules[i][8] = bool((fmt_bits >> i) & 1)
    modules[7][8] = bool((fmt_bits >> 6) & 1)
    modules[8][8] = bool((fmt_bits >> 7) & 1)
    modules[8][7] = bool((fmt_bits >> 8) & 1)
    for i in range(9, 15):
        modules[8][14 - i] = bool((fmt_bits >> i) & 1)

    for i in range(8):
        modules[8][size - 1 - i] = bool((fmt_bits >> i) & 1)
    for i in range(8, 15):
        modules[size - 15 + i][8] = bool((fmt_bits >> i) & 1)
    modules[size - 8][8] = True

    return modules


def generate_qr_svg_data_uri(text: str, border: int = 3) -> str:
    """Render an offline, scannable QR code as a base64 SVG data URI."""
    matrix = _encode_qr_matrix(text)
    size = len(matrix)
    total = size + border * 2
    rects: List[str] = []
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                rects.append(f'<rect x="{x + border}" y="{y + border}" width="1" height="1"/>')
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="220" height="220" shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g fill="#090d16">{"".join(rects)}</g>'
        f"</svg>"
    )
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"
