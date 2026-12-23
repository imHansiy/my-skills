#!/usr/bin/env python3
"""纯 Python QR Code 编码器（字节模式，纠错级别 M）。

只依赖标准库，支持版本 1-25，足够容纳阿里云扫码登录链接。
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import List

# 每个版本的总码字数（数据码字 + 纠错码字）。
_TOTAL_CODEWORDS = {
    1: 26, 2: 44, 3: 70, 4: 100, 5: 134, 6: 172, 7: 196, 8: 242,
    9: 292, 10: 346, 11: 404, 12: 466, 13: 532, 14: 581, 15: 655,
    16: 733, 17: 815, 18: 901, 19: 991, 20: 1085, 21: 1156, 22: 1258,
    23: 1364, 24: 1474, 25: 1588,
}

# 纠错级别 M: version -> (分块数, 每块纠错码字数)
_ECC_M = {
    1: (1, 10), 2: (1, 16), 3: (1, 26), 4: (2, 18), 5: (2, 24),
    6: (4, 16), 7: (4, 18), 8: (4, 22), 9: (5, 22), 10: (5, 26),
    11: (5, 30), 12: (8, 22), 13: (9, 22), 14: (9, 24), 15: (10, 24),
    16: (10, 28), 17: (11, 28), 18: (13, 26), 19: (14, 26), 20: (16, 26),
    21: (17, 26), 22: (17, 28), 23: (18, 28), 24: (20, 28), 25: (21, 28),
}

# 校正图形中心坐标
_ALIGNMENT = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
    11: [6, 30, 54], 12: [6, 32, 58], 13: [6, 34, 62], 14: [6, 26, 46, 66],
    15: [6, 26, 48, 70], 16: [6, 26, 50, 74], 17: [6, 30, 54, 78],
    18: [6, 30, 56, 82], 19: [6, 30, 58, 86], 20: [6, 34, 62, 90],
    21: [6, 28, 50, 72, 94], 22: [6, 26, 50, 74, 98],
    23: [6, 30, 54, 78, 102], 24: [6, 28, 54, 80, 106],
    25: [6, 32, 58, 84, 110],
}


@dataclass
class QrCode:
    version: int
    size: int
    modules: List[List[bool]]
    mask: int = 0

    def ascii(self, border: int = 4) -> str:
        lines = []
        size = self.size
        for y in range(-border, size + border):
            parts = []
            for x in range(-border, size + border):
                dark = 0 <= x < size and 0 <= y < size and self.modules[y][x]
                parts.append("██" if dark else "  ")
            lines.append("".join(parts))
        return "\n".join(lines)


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z & 0xFF


def _rs_divisor(degree: int) -> List[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: List[int], divisor: List[int]) -> List[int]:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _data_capacity(version: int) -> int:
    total = _TOTAL_CODEWORDS[version]
    blocks, ecc = _ECC_M[version]
    data_codewords = total - blocks * ecc
    count_bits = 8 if version <= 9 else 16
    return (data_codewords * 8 - 4 - count_bits) // 8


def _choose_version(byte_len: int) -> int:
    for version in range(1, 26):
        if byte_len <= _data_capacity(version):
            return version
    raise ValueError("数据过长，超出 QR 版本 25 的容量")


def _build_codewords(data: bytes, version: int) -> List[int]:
    total = _TOTAL_CODEWORDS[version]
    blocks, ecc_len = _ECC_M[version]
    data_codewords = total - blocks * ecc_len

    bits: List[int] = []

    def append_bits(value: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    append_bits(0b0100, 4)  # 字节模式
    append_bits(len(data), 8 if version <= 9 else 16)
    for b in data:
        append_bits(b, 8)

    capacity_bits = data_codewords * 8
    # 终止符最多 4 位
    for _ in range(min(4, capacity_bits - len(bits))):
        bits.append(0)
    # 补齐到字节边界
    while len(bits) % 8:
        bits.append(0)

    codewords = []
    for i in range(0, len(bits), 8):
        value = 0
        for bit in bits[i:i + 8]:
            value = (value << 1) | bit
        codewords.append(value)

    pad = 0xEC
    while len(codewords) < data_codewords:
        codewords.append(pad)
        pad = 0x11 if pad == 0xEC else 0xEC

    # 分块并计算纠错码
    raw_codewords = total
    short_block_len = raw_codewords // blocks
    num_short_blocks = blocks - raw_codewords % blocks
    divisor = _rs_divisor(ecc_len)

    dat_offset = 0
    blocks_data: List[List[int]] = []
    for i in range(blocks):
        dat_len = short_block_len - ecc_len + (0 if i < num_short_blocks else 1)
        dat = codewords[dat_offset:dat_offset + dat_len]
        dat_offset += dat_len
        ecc = _rs_remainder(dat, divisor)
        if i < num_short_blocks:
            dat = dat + [0]
        blocks_data.append(dat + ecc)

    # 交错排列
    result: List[int] = []
    for i in range(len(blocks_data[0])):
        for j, block in enumerate(blocks_data):
            if i != short_block_len - ecc_len or j >= num_short_blocks:
                result.append(block[i])
    assert len(result) == total
    return result


def _mask_condition(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return x * y % 2 + x * y % 3 == 0
    if mask == 6:
        return (x * y % 2 + x * y % 3) % 2 == 0
    return ((x + y) % 2 + x * y % 3) % 2 == 0


def _draw_format_bits(modules: List[List[bool]], size: int, mask: int) -> None:
    # 纠错级别 M 的两位值为 00
    data = (0b00 << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    bits = ((data << 10) | rem) ^ 0x5412

    def get_bit(i: int) -> bool:
        return ((bits >> i) & 1) != 0

    for i in range(6):
        modules[i][8] = get_bit(i)
    modules[7][8] = get_bit(6)
    modules[8][8] = get_bit(7)
    modules[8][7] = get_bit(8)
    for i in range(9, 15):
        modules[8][14 - i] = get_bit(i)
    for i in range(8):
        modules[8][size - 1 - i] = get_bit(i)
    for i in range(8, 15):
        modules[size - 15 + i][8] = get_bit(i)
    modules[size - 8][8] = True  # 固定暗模块


def _draw_version_bits(modules: List[List[bool]], size: int, version: int) -> None:
    if version < 7:
        return
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    bits = (version << 12) | rem
    for i in range(18):
        bit = ((bits >> i) & 1) != 0
        a = size - 11 + i % 3
        b = i // 3
        modules[b][a] = bit
        modules[a][b] = bit


def _remainder_bits(version: int) -> int:
    if version == 1:
        return 0
    if version <= 6:
        return 7
    if version <= 13:
        return 0
    if version <= 20:
        return 3
    if version <= 27:
        return 4
    if version <= 34:
        return 3
    return 0


def _build_matrix(codewords: List[int], version: int) -> tuple[List[List[bool]], int]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    is_function = [[False] * size for _ in range(size)]

    def set_function(x: int, y: int, dark: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            modules[y][x] = dark
            is_function[y][x] = True

    # 时序图形
    for i in range(size):
        set_function(6, i, i % 2 == 0)
        set_function(i, 6, i % 2 == 0)

    def draw_finder(cx: int, cy: int) -> None:
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                dist = max(abs(dx), abs(dy))
                set_function(cx + dx, cy + dy, dist != 2 and dist != 4)

    draw_finder(3, 3)
    draw_finder(size - 4, 3)
    draw_finder(3, size - 4)

    positions = _ALIGNMENT[version]
    for i, x in enumerate(positions):
        for j, y in enumerate(positions):
            if (i == 0 and j == 0) or (i == 0 and j == len(positions) - 1) or (
                i == len(positions) - 1 and j == 0
            ):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_function(x + dx, y + dy, max(abs(dx), abs(dy)) != 1)

    _draw_format_bits(modules, size, 0)
    _draw_version_bits(modules, size, version)
    if version >= 7:
        for i in range(18):
            a = size - 11 + i % 3
            b = i // 3
            is_function[b][a] = True
            is_function[a][b] = True
    # 标记格式信息区域为功能模块
    for i in range(9):
        if i != 6:
            is_function[i][8] = True
            is_function[8][i] = True
    for i in range(8):
        is_function[8][size - 1 - i] = True
    for i in range(8, 15):
        is_function[size - 15 + i][8] = True
    is_function[size - 8][8] = True

    # 放置数据位
    bit_index = 0
    total_bits = len(codewords) * 8
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - vert if upward else vert
                if not is_function[y][x]:
                    bit = 0
                    if bit_index < total_bits:
                        bit = (codewords[bit_index >> 3] >> (7 - (bit_index & 7))) & 1
                    bit_index += 1
                    modules[y][x] = bit != 0
        right -= 2
    assert bit_index == total_bits + _remainder_bits(version)

    # 选择掩码
    best_mask = 0
    best_penalty = None
    best_modules = None
    for mask in range(8):
        candidate = [row[:] for row in modules]
        for y in range(size):
            for x in range(size):
                if not is_function[y][x] and _mask_condition(mask, x, y):
                    candidate[y][x] = not candidate[y][x]
        _draw_format_bits(candidate, size, mask)
        penalty = _penalty(candidate)
        if best_penalty is None or penalty < best_penalty:
            best_penalty = penalty
            best_mask = mask
            best_modules = candidate
    assert best_modules is not None
    return best_modules, best_mask


def _penalty(modules: List[List[bool]]) -> int:
    size = len(modules)
    score = 0

    # 规则 1：行/列中连续同色 >= 5
    for y in range(size):
        run_color = modules[y][0]
        run_len = 1
        for x in range(1, size):
            if modules[y][x] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += run_len - 2
                run_color = modules[y][x]
                run_len = 1
        if run_len >= 5:
            score += run_len - 2
    for x in range(size):
        run_color = modules[0][x]
        run_len = 1
        for y in range(1, size):
            if modules[y][x] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += run_len - 2
                run_color = modules[y][x]
                run_len = 1
        if run_len >= 5:
            score += run_len - 2

    # 规则 2：2x2 同色块
    for y in range(size - 1):
        for x in range(size - 1):
            c = modules[y][x]
            if c == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                score += 3

    # 规则 3：类定位图形 1:1:3:1:1
    pattern = [True, False, True, True, True, False, True]
    for y in range(size):
        row = modules[y]
        for x in range(size - 6):
            if row[x:x + 7] == pattern:
                before = x >= 4 and not any(row[x - 4:x])
                after = x + 11 <= size and not any(row[x + 7:x + 11])
                if before or after:
                    score += 40
    for x in range(size):
        col = [modules[y][x] for y in range(size)]
        for y in range(size - 6):
            if col[y:y + 7] == pattern:
                before = y >= 4 and not any(col[y - 4:y])
                after = y + 11 <= size and not any(col[y + 7:y + 11])
                if before or after:
                    score += 40

    # 规则 4：明暗比例
    dark = sum(1 for row in modules for cell in row if cell)
    total = size * size
    percent = dark * 100 / total
    score += int(abs(percent - 50) // 5) * 10
    return score


def encode(data: str | bytes) -> QrCode:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    version = _choose_version(len(raw))
    codewords = _build_codewords(raw, version)
    modules, mask = _build_matrix(codewords, version)
    return QrCode(version=version, size=len(modules), modules=modules, mask=mask)


def write_png(path: str | Path, code: QrCode, scale: int = 8, border: int = 4) -> Path:
    size = code.size
    n = size + 2 * border
    width = height = n * scale
    rows = bytearray()
    for y in range(height):
        my = y // scale - border
        rows.append(0)  # 过滤器类型
        for x in range(width):
            mx = x // scale - border
            dark = 0 <= mx < size and 0 <= my < size and code.modules[my][mx]
            rows.append(0 if dark else 255)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(rows), 9))
    png += chunk(b"IEND", b"")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(png)
    return target


def write_svg(path: str | Path, code: QrCode, scale: int = 8, border: int = 4) -> Path:
    size = code.size
    n = size + 2 * border
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{n * scale}" height="{n * scale}" '
        f'viewBox="0 0 {n} {n}" shape-rendering="crispEdges">',
        f'<rect width="{n}" height="{n}" fill="#fff"/>',
        '<path fill="#000" d="',
    ]
    for y in range(size):
        x = 0
        while x < size:
            if code.modules[y][x]:
                start = x
                while x < size and code.modules[y][x]:
                    x += 1
                parts.append(f"M{start + border},{y + border}h{x - start}v1h-{x - start}z")
            else:
                x += 1
    parts.append('"/></svg>')
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(parts), encoding="utf-8")
    return target
