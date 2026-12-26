"""Convert the BDF fonts in sim/fonts to the PCF the board reads from /fonts.

    ./.venv/bin/python make_fonts.py

PCF holds the same glyphs in binary with an index, so the board can go straight
to the ones it needs. Parsing the text of a BDF took it three seconds a card.
The overall bounding box is carried over as it was, rather than measured again,
because the templates space their lines by it.
"""

import pathlib
import struct
import sys

SOURCE = pathlib.Path(__file__).resolve().parent / "fonts"
TARGET = SOURCE.parents[1] / "fonts"

ACCELERATORS, METRICS, BITMAPS, ENCODINGS = 1 << 1, 1 << 2, 1 << 3, 1 << 5
BIG_ENDIAN = 0b1100 # bytes and bits both most significant first
PAD_TO_WORD = 0b10 # rows padded to 4 bytes, the only layout the reader takes
INK_BOUNDS = 0x100


def read_bdf(path):
    """Read a BDF.

    Returns:
        A tuple of its bounding box, ascent, descent, and glyphs as a dict of
        code point to (advance, (width, height, x, y), rows as bytes).
    """
    box = ascent = descent = None
    glyphs = {}
    lines = iter(path.read_text("latin-1").splitlines())
    for line in lines:
        key, _, rest = line.partition(" ")
        if key == "FONTBOUNDINGBOX":
            box = tuple(int(n) for n in rest.split())
        elif key == "FONT_ASCENT":
            ascent = int(rest)
        elif key == "FONT_DESCENT":
            descent = int(rest)
        elif key == "ENCODING":
            code = int(rest.split()[0])
        elif key == "DWIDTH":
            advance = int(rest.split()[0])
        elif key == "BBX":
            bounds = tuple(int(n) for n in rest.split())
        elif key == "BITMAP":
            rows = [bytes.fromhex(next(lines)) for _ in range(bounds[1])]
            if 0 <= code <= 0xFFFF:
                glyphs[code] = (advance, bounds, rows)
    return box, ascent, descent, glyphs


def metrics(advance, bounds):
    """Pack a glyph's measurements."""
    width, height, x, y = bounds
    return struct.pack(">5hH", x, x + width, advance, height + y, -y, 0)


def to_pcf(font):
    """Build a PCF from what read_bdf() returned."""
    box, ascent, descent, glyphs = font
    codes = sorted(glyphs)

    bounds = metrics(0, box)
    accelerators = struct.pack("<I", BIG_ENDIAN | INK_BOUNDS) + struct.pack(
        ">8B3I", 0, 0, 0, 0, 0, 0, 0, 0, ascent, descent, 0) + bounds * 4

    table = struct.pack("<I", BIG_ENDIAN) + struct.pack(">I", len(codes))
    table += b"".join(metrics(*glyphs[code][:2]) for code in codes)

    data, offsets = b"", []
    for code in codes:
        _, (width, _, _, _), rows = glyphs[code]
        offsets.append(len(data))
        stride = (width + 31) // 32 * 4
        data += b"".join(row[:stride].ljust(stride, b"\0") for row in rows)
    sizes = [0, 0, len(data), 0] # one for each padding; only ours is read
    bitmaps = struct.pack("<I", BIG_ENDIAN | PAD_TO_WORD) + struct.pack(
        f">I{len(codes)}I4I", len(codes), *offsets, *sizes) + data

    high = [code >> 8 for code in codes]
    low = [code & 0xFF for code in codes]
    grid = [codes.index(row << 8 | column) if row << 8 | column in glyphs else 0xFFFF
            for row in range(min(high), max(high) + 1)
            for column in range(min(low), max(low) + 1)]
    encodings = struct.pack("<I", BIG_ENDIAN) + struct.pack(
        f">5h{len(grid)}H", min(low), max(low), min(high), max(high), 0, *grid)

    tables = ((ACCELERATORS, accelerators), (METRICS, table),
              (BITMAPS, bitmaps), (ENCODINGS, encodings))
    head, body = b"\x01fcp" + struct.pack("<I", len(tables)), b""
    start = len(head) + 16 * len(tables)
    for kind, content in tables:
        content += bytes(-len(content) % 4)
        head += struct.pack("<IIII", kind, struct.unpack("<I", content[:4])[0],
                            len(content), start + len(body))
        body += content
    return head + body


def main():
    """Convert every font. Returns a process exit status."""
    for path in sorted(SOURCE.rglob("*.bdf")):
        target = TARGET / path.relative_to(SOURCE).with_suffix(".pcf")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(to_pcf(read_bdf(path)))
        print(f"{target.relative_to(TARGET.parent)}  {target.stat().st_size // 1024}K")
    return 0


if __name__ == "__main__":
    sys.exit(main())
