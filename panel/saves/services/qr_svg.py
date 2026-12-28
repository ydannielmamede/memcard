"""Gerador QR Code ISO/IEC 18004 (Byte mode, ECC Level M, versões 1–10) em SVG puro."""

from __future__ import annotations

# (data_codewords, ec_codewords_per_block, num_blocks_g1, data_cw_g1, num_blocks_g2, data_cw_g2)
_VERSION_SPECS_M: dict[int, tuple[int, int, int, int, int, int]] = {
    1: (16, 10, 1, 16, 0, 0),
    2: (28, 16, 1, 28, 0, 0),
    3: (44, 26, 1, 44, 0, 0),
    4: (64, 18, 2, 32, 0, 0),
    5: (86, 24, 2, 43, 0, 0),
    6: (108, 16, 4, 27, 0, 0),
    7: (124, 18, 4, 31, 0, 0),
    8: (154, 22, 2, 38, 2, 39),
    9: (182, 22, 3, 36, 2, 37),
    10: (216, 26, 4, 43, 1, 44),
}

_ALIGNMENT_CENTERS: dict[int, list[int]] = {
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
}

# GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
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


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _GF_EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, a in enumerate(poly):
            for k, b in enumerate(factor):
                nxt[j + k] ^= _gf_mul(a, b)
        poly = nxt
    return poly


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data) :]


def _select_version(byte_len: int) -> int:
    for ver in range(1, 11):
        cap = _VERSION_SPECS_M[ver][0]
        count_bits = 8 if ver <= 9 else 16
        needed_bits = 4 + count_bits + byte_len * 8
        if (needed_bits + 7) // 8 <= cap:
            return ver
    raise ValueError(f"Conteúdo muito longo para QR Code v1–10 ({byte_len} bytes).")


def _encode_codewords(payload: bytes, version: int) -> list[int]:
    data_cw, ec_per_block, b1, d1, b2, d2 = _VERSION_SPECS_M[version]
    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    count_bits = 8 if version <= 9 else 16
    push(len(payload), count_bits)
    for byte in payload:
        push(byte, 8)

    total_bits = data_cw * 8
    term_len = min(4, total_bits - len(bits))
    push(0, term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    raw: list[int] = []
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i : i + 8]:
            v = (v << 1) | b
        raw.append(v)

    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(raw) < data_cw:
        raw.append(pad_bytes[idx % 2])
        idx += 1

    # Split into RS blocks and interleave
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    pos = 0
    for _ in range(b1):
        blk = raw[pos : pos + d1]
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per_block))
        pos += d1
    for _ in range(b2):
        blk = raw[pos : pos + d2]
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per_block))
        pos += d2

    out: list[int] = []
    max_d = max(len(b) for b in data_blocks)
    for i in range(max_d):
        for blk in data_blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_per_block):
        for blk in ec_blocks:
            out.append(blk[i])
    return out


def _bch_format_bits(ec_level_bits: int, mask: int) -> int:
    data = (ec_level_bits << 3) | mask
    rem = data << 10
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= 0x537 << (i - 10)
    return ((data << 10) | rem) ^ 0x5412


def _bch_version_bits(version: int) -> int:
    rem = version << 12
    for i in range(17, 11, -1):
        if (rem >> i) & 1:
            rem ^= 0x1F25 << (i - 12)
    return (version << 12) | rem


def _build_base_matrix(version: int) -> tuple[list[list[int | None]], list[list[bool]]]:
    size = 17 + 4 * version
    grid: list[list[int | None]] = [[None] * size for _ in range(size)]
    func: list[list[bool]] = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            func[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    on = (
                        dr in (0, 6)
                        or dc in (0, 6)
                        or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    set_fn(r, c, 1 if on else 0)
                else:
                    set_fn(r, c, 0)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        set_fn(6, i, val)
        set_fn(i, 6, val)

    # Alignment patterns
    centers = _ALIGNMENT_CENTERS[version]
    for cy in centers:
        for cx in centers:
            if func[cy][cx]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    on = max(abs(dr), abs(dc)) in (0, 2)
                    set_fn(cy + dr, cx + dc, 1 if on else 0)

    # Dark module
    set_fn(4 * version + 9, 8, 1)

    # Reserve format info modules
    for i in range(9):
        if i != 6:
            set_fn(8, i, 0)
            set_fn(i, 8, 0)
    for i in range(8):
        set_fn(8, size - 1 - i, 0)
        set_fn(size - 1 - i, 8, 0)

    # Version info (v >= 7)
    if version >= 7:
        vbits = _bch_version_bits(version)
        for i in range(18):
            bit = (vbits >> i) & 1
            a = size - 11 + (i % 3)
            b = i // 3
            set_fn(a, b, bit)
            set_fn(b, a, bit)

    return grid, func


def _mask_bit(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _apply_format(grid: list[list[int]], mask: int) -> None:
    size = len(grid)
    # Level M indicator bits = 00
    f = _bch_format_bits(0b00, mask)
    for i in range(6):
        grid[8][i] = (f >> (14 - i)) & 1
    grid[8][7] = (f >> 8) & 1
    grid[8][8] = (f >> 7) & 1
    grid[7][8] = (f >> 6) & 1
    for i in range(6):
        grid[5 - i][8] = (f >> (5 - i)) & 1

    for i in range(8):
        grid[8][size - 1 - i] = (f >> i) & 1
    for i in range(7):
        grid[size - 7 + i][8] = (f >> (14 - i)) & 1


def _penalty(grid: list[list[int]]) -> int:
    size = len(grid)
    score = 0
    # Rule 1: runs >= 5
    for line in grid:
        run = 1
        for i in range(1, size):
            if line[i] == line[i - 1]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    return score


def build_qr_matrix(text: str) -> list[list[bool]]:
    payload = text.encode("utf-8")
    version = _select_version(len(payload))
    codewords = _encode_codewords(payload, version)
    bit_stream: list[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bit_stream.append((cw >> shift) & 1)

    base, func = _build_base_matrix(version)
    size = len(base)

    # Zig-zag data placement
    bit_idx = 0
    upward = True
    c = size - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                col = c + dc
                if not func[r][col]:
                    bit = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    base[r][col] = bit
                    bit_idx += 1
        upward = not upward
        c -= 2

    best_score = None
    best_grid: list[list[int]] = []
    for mask in range(8):
        cand = [
            [
                (base[r][c] ^ (1 if (not func[r][c] and _mask_bit(mask, r, c)) else 0)) or 0
                for c in range(size)
            ]
            for r in range(size)
        ]
        _apply_format(cand, mask)
        sc = _penalty(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_grid = cand

    return [[bool(cell) for cell in row] for row in best_grid]


def render_qr_svg(data: str, *, module_size: int = 6, border: int = 3) -> str:
    """Renderiza um QR Code SVG local, sem dependências externas e com quiet zone branca."""
    matrix = build_qr_matrix(data)
    n = len(matrix)
    total = (n + border * 2) * module_size
    parts: list[str] = []
    for r, row in enumerate(matrix):
        y = (r + border) * module_size
        for c, dark in enumerate(row):
            if dark:
                x = (c + border) * module_size
                parts.append(f"M{x},{y}h{module_size}v{module_size}h-{module_size}z")
    path_d = "".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{total}" height="{total}" shape-rendering="crispEdges" '
        f'role="img" aria-label="QR Code de pareamento">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<path d="{path_d}" fill="#0b0c0e"/>'
        f"</svg>"
    )
