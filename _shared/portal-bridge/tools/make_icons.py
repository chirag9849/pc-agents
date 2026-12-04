"""Draw the Portal Bridge icons: a Sui-black square with an electric-blue up-triangle.

Pure standard library (no Pillow): the PNG is written by hand with zlib + struct.
Edges are anti-aliased by 4x4 supersampling. Run from anywhere:

    python tools/make_icons.py

Writes icons/icon16.png, icon32.png, icon48.png and icon128.png next to manifest.json.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

BLACK = (4, 5, 9)        # --sui-black
BLUE = (30, 108, 255)    # --sui-blue  #1e6cff
SIZES = (16, 32, 48, 128)
SS = 4                   # supersamples per axis

# Triangle in unit coordinates (apex up), the same proportions as the .sui-tag triangle.
APEX = (0.5, 0.21)
LEFT = (0.2, 0.74)
RIGHT = (0.8, 0.74)


def _inside(x: float, y: float) -> bool:
    """Point-in-triangle by the sign of the three edge cross products."""
    def side(a, b):
        return (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
    s1, s2, s3 = side(APEX, RIGHT), side(RIGHT, LEFT), side(LEFT, APEX)
    return (s1 >= 0 and s2 >= 0 and s3 >= 0) or (s1 <= 0 and s2 <= 0 and s3 <= 0)


def render(size: int) -> bytes:
    """Raw RGBA scanlines, each prefixed with PNG filter byte 0."""
    rows = bytearray()
    n = SS * SS
    for py in range(size):
        rows.append(0)
        for px in range(size):
            hits = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = (px + (sx + 0.5) / SS) / size
                    y = (py + (sy + 0.5) / SS) / size
                    hits += _inside(x, y)
            t = hits / n
            rows.extend(round(BLACK[i] + (BLUE[i] - BLACK[i]) * t) for i in range(3))
            rows.append(255)
    return bytes(rows)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(size: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)   # 8-bit RGBA, no interlace
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(render(size), 9)) + _chunk(b"IEND", b""))


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "icons"
    out.mkdir(exist_ok=True)
    for s in SIZES:
        path = out / f"icon{s}.png"
        path.write_bytes(png(s))
        print(f"wrote {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
