"""Draw the Pigpen cipher font used by the Cipher card, as a BDF.

    ./.venv/bin/python make_pigpen.py && ./.venv/bin/python make_fonts.py

A to I are the cells of a noughts and crosses grid, J to R the same with a dot.
S to V are the quarters of a cross, W to Z the same with a dot.
"""

import pathlib

WIDTH, HEIGHT, STROKE, ADVANCE = 22, 25, 3, 28
TARGET = pathlib.Path(__file__).resolve().parent / "fonts" / "pigpen" / "pigpen24.bdf"


def near(x, y, start, end):
    """Whether a pixel is within half a stroke of a line."""
    (ax, ay), (bx, by) = start, end
    dx, dy = bx - ax, by - ay
    along = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return (x - ax - along * dx) ** 2 + (y - ay - along * dy) ** 2 <= (STROKE / 2) ** 2 + 0.3


def letter(index):
    """Draw a letter, 0 for A, as rows of booleans."""
    edge = STROKE // 2
    left, right, top, bottom = edge, WIDTH - 1 - edge, edge, HEIGHT - 1 - edge
    if index < 18:
        row, column = divmod(index % 9, 3)
        dotted = index >= 9
        lines = []
        if column > 0:
            lines.append(((left, top), (left, bottom)))
        if column < 2:
            lines.append(((right, top), (right, bottom)))
        if row > 0:
            lines.append(((left, top), (right, top)))
        if row < 2:
            lines.append(((left, bottom), (right, bottom)))
        dot = (WIDTH - 1) / 2, (HEIGHT - 1) / 2
    else:
        middle_x, middle_y = (left + right) / 2, (top + bottom) / 2
        shape = (index - 18) % 4 # the cross's top, left, right and bottom
        dotted = index >= 22
        tip, one, two, dot = (
            ((middle_x, bottom), (left, top), (right, top), (middle_x, top + 6)),
            ((right, middle_y), (left, top), (left, bottom), (left + 5, middle_y)),
            ((left, middle_y), (right, top), (right, bottom), (right - 5, middle_y)),
            ((middle_x, top), (left, bottom), (right, bottom), (middle_x, bottom - 6)),
        )[shape]
        lines = [(one, tip), (two, tip)]
    return [[any(near(x, y, *line) for line in lines)
             or (dotted and (x - dot[0]) ** 2 + (y - dot[1]) ** 2 <= 7)
             for x in range(WIDTH)] for y in range(HEIGHT)]


def main():
    """Write the font."""
    glyphs = [(32, ADVANCE, (0, 0, 0, 0), [])]
    for index in range(26):
        rows = letter(index)
        for first in (ord("A"), ord("a")):
            glyphs.append((first + index, ADVANCE, (WIDTH, HEIGHT, 3, 0), rows))
    lines = ["STARTFONT 2.1", "FONT -display-pigpen-Medium-R-Normal--33-240-100-100-P-280-ISO10646-1",
             "SIZE 24 100 100", "FONTBOUNDINGBOX 26 29 0 -3", "STARTPROPERTIES 2",
             "FONT_ASCENT 25", "FONT_DESCENT 2", "ENDPROPERTIES", f"CHARS {len(glyphs)}"]
    for code, advance, box, rows in sorted(glyphs):
        lines += [f"STARTCHAR U+{code:04X}", f"ENCODING {code}", "SWIDTH 850 0",
                  f"DWIDTH {advance} 0", "BBX %d %d %d %d" % box, "BITMAP"]
        for row in rows:
            bits = "".join("1" if on else "0" for on in row).ljust(24, "0")
            lines.append("%06X" % int(bits, 2))
        lines.append("ENDCHAR")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text("\n".join(lines + ["ENDFONT", ""]))


if __name__ == "__main__":
    main()
