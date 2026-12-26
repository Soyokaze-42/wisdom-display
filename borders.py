"""Decorative borders for the cards.

Every border in BORDERS takes (palette, width, height) and returns a
displayio.Group. They are built from filled Bitmaps in single-tile TileGrids,
or one small tile repeated along a run, so a whole frame costs about a kilobyte
rather than the 48K a full-panel bitmap would.

Attributes:
    MARGIN: Room at each edge the cards must leave clear.
    BORDERS: The designs random_border() chooses between.
"""

import displayio
from random import choice

MARGIN = 26 # pixels reserved at every edge for the border
BATTERY_WIDTH = 34
BATTERY_HEIGHT = 18
INK = 0xFFFFFF # matches the default adafruit_display_text Label colour


def _rule(palette, x, y, width, height):
    """Build a solid rectangle: one bitmap, one tile."""
    bitmap = displayio.Bitmap(width, height, 2)
    bitmap.fill(1)
    return displayio.TileGrid(bitmap, pixel_shader=palette, x=x, y=y)


def _frame(group, palette, width, height, inset, thickness):
    """Add a hollow rectangle, built from four rules, to group."""
    span_x = width - 2 * inset
    span_y = height - 2 * inset
    group.append(_rule(palette, inset, inset, span_x, thickness))
    group.append(_rule(palette, inset, height - inset - thickness, span_x, thickness))
    group.append(_rule(palette, inset, inset, thickness, span_y))
    group.append(_rule(palette, width - inset - thickness, inset, thickness, span_y))
    return group


def _run(palette, x, y, length, thickness, on, off, vertical=False):
    """Build a dashed line: one tile of the repeating unit, repeated.

    Args:
        palette: Two entry shader, ink at index 1.
        x: Left edge of the run.
        y: Top edge of the run.
        length: How far the run travels.
        thickness: Width across the run.
        on: Pixels of ink per period.
        off: Pixels of gap per period.
        vertical: Whether the run travels down rather than across.

    Returns:
        A displayio.TileGrid. A whole number of periods rarely divides the span
        exactly, so the run is centred and the remainder split between the two
        ends; flush would leave that corner of a frame visibly open.
    """
    period = on + off
    count = length // period
    if count < 1:
        count = 1
    lead = (length - count * period) // 2
    if vertical:
        y += lead
    else:
        x += lead
    if vertical:
        tile = displayio.Bitmap(thickness, period, 2)
        for across in range(thickness):
            for along in range(on):
                tile[across, along] = 1
        return displayio.TileGrid(tile, pixel_shader=palette, width=1, height=count,
                                  tile_width=thickness, tile_height=period, x=x, y=y)
    tile = displayio.Bitmap(period, thickness, 2)
    for along in range(on):
        for across in range(thickness):
            tile[along, across] = 1
    return displayio.TileGrid(tile, pixel_shader=palette, width=count, height=1,
                              tile_width=period, tile_height=thickness, x=x, y=y)


def _broken_frame(group, palette, width, height, inset, thickness, on, off):
    """Add a dashed hollow rectangle, with solid caps closing the corners."""
    span_x = width - 2 * inset
    span_y = height - 2 * inset
    far_x = width - inset - thickness
    far_y = height - inset - thickness
    for x in (inset, far_x):
        for y in (inset, far_y):
            group.append(_rule(palette, x, y, thickness, thickness))
    group.append(_run(palette, inset, inset, span_x, thickness, on, off))
    group.append(_run(palette, inset, height - inset - thickness, span_x, thickness, on, off))
    group.append(_run(palette, inset, inset, span_y, thickness, on, off, vertical=True))
    group.append(_run(palette, width - inset - thickness, inset, span_y, thickness, on, off,
                      vertical=True))
    return group


def single(palette, width, height):
    """One plain rule around the card."""
    return _frame(displayio.Group(), palette, width, height, 14, 2)


def double(palette, width, height):
    """A heavier outer rule with a hairline inside it."""
    group = _frame(displayio.Group(), palette, width, height, 12, 3)
    return _frame(group, palette, width, height, 21, 1)


def thick_thin(palette, width, height):
    """The classic printer's pairing: a bold rule with a hairline set well in."""
    group = _frame(displayio.Group(), palette, width, height, 12, 5)
    return _frame(group, palette, width, height, 24, 1)


def dashed(palette, width, height):
    """A dashed rule."""
    return _broken_frame(displayio.Group(), palette, width, height, 14, 3, 11, 7)


def dotted(palette, width, height):
    """A fine dotted rule."""
    return _broken_frame(displayio.Group(), palette, width, height, 15, 2, 2, 6)


def corners(palette, width, height):
    """Brackets at the four corners, leaving the sides open."""
    group = displayio.Group()
    inset, arm, thickness = 15, 70, 3
    near = inset
    far_x = width - inset - thickness
    far_y = height - inset - thickness
    start_x = width - inset - arm
    start_y = height - inset - arm
    for x, y in ((near, near), (start_x, near), (near, far_y), (start_x, far_y)):
        group.append(_rule(palette, x, y, arm, thickness))
    for x, y in ((near, near), (far_x, near), (near, start_y), (far_x, start_y)):
        group.append(_rule(palette, x, y, thickness, arm))
    return group


def hairline(x, y, width, thickness=1):
    """Build a thin solid rule, for separating parts of a card.

    Not a border, but it wants the same palette and the same one-bitmap
    one-tile construction, so it lives here rather than in wisdom.py.

    Args:
        x: Left edge of the rule.
        y: Top edge of the rule.
        width: How far the rule travels.
        thickness: Height of the rule.

    Returns:
        A displayio.TileGrid.
    """
    return _rule(palette(), x, y, width, thickness)


BORDERS = (single, double, thick_thin, dashed, dotted, corners)


def low_battery(x, y):
    """Build a nearly empty battery, BATTERY_WIDTH by BATTERY_HEIGHT pixels.

    Args:
        x: Left edge.
        y: Top edge.

    Returns:
        A displayio.Group.
    """
    ink = palette()
    group = displayio.Group(x=x, y=y)
    _frame(group, ink, BATTERY_WIDTH - 3, BATTERY_HEIGHT, 0, 2)
    group.append(_rule(ink, BATTERY_WIDTH - 3, 5, 3, BATTERY_HEIGHT - 10)) # terminal
    group.append(_rule(ink, 4, 4, 4, BATTERY_HEIGHT - 8)) # the last of the charge
    return group


def palette():
    """Build a two entry palette with the background transparent."""
    shader = displayio.Palette(2)
    shader[0] = 0x000000
    shader[1] = INK
    shader.make_transparent(0)
    return shader


def random_border(width, height):
    """Build one of BORDERS, chosen at random, as a displayio.Group."""
    return choice(BORDERS)(palette(), width, height)
