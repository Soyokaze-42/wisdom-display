"""Card layouts, chosen by the headings of a sheet tab.

Each template names the columns it needs. find() gives a tab the first one in
TEMPLATES whose columns it has, ignoring case and order, so adding a layout is a
matter of writing a class and listing it. docs/templates.md shows them all.

A template is built with the row, keyed by its own column names; two functions,
greetings(), listing phrases for the time of day, and notices(x, bottom),
building any warnings; and today's date, worded longest first, or empty to leave
it out. It leaves its displayio.Group in g.

Attributes:
    WIDTH: Panel width in pixels.
    HEIGHT: Panel height in pixels.
    FAMILIES: Font families to draw one of at random, with their line spacing.
    TEMPLATES: Every layout a sheet can use, most specific first.
"""

import borders
import displayio
import gc
from adafruit_bitmap_font import bitmap_font
from adafruit_display_text import label, wrap_text_to_pixels
from random import choice

WIDTH = 800
HEIGHT = 480

# line_spacing is a multiple of the font's own bounding box, and those boxes are
# not comparable: the brush face's swashes make its box 54px where the others are 34
# to 42, so a single shared value would collapse the leading everywhere but
# the brush face and drop descenders onto the next line's ascenders. These all give
# the brush face's 40.5px baseline pitch.
FAMILIES = (("brush", 0.75),
            ("bookplain", 1.191),
            ("reader", 0.964),
            ("vollkorn", 1.125))
# Named by otf2bdf point size, which is not the pixel height: the 22pt face is
# 30px. Largest first, because layouts step down through them until they fit.
FONT_SIZES = (22, 20, 18, 16)


def faces(family):
    """List a family's faces, largest first.

    Args:
        family: Family name, which is also its directory and file basename.

    Returns:
        A tuple of font paths, one per size in FONT_SIZES.
    """
    return tuple([f"/fonts/{family}/{family}{size}.pcf" for size in FONT_SIZES])


def load_face(path, texts):
    """Load a face along with every glyph a card will need from it.

    The file is read in order that way, rather than back and forth for each
    glyph as labels ask for them.

    Args:
        path: Path to the font.
        texts: Everything that will be drawn with it.

    Returns:
        The font.
    """
    font = bitmap_font.load_font(path)
    # Labels measure themselves by "Mj'", and wrapping can add a hyphen.
    font.load_glyphs(set(ord(char) for char in "Mj' -." + "".join(texts) if char != "\n"))
    return font


class Passage():
    """A passage of text and its citation, under a greeting and the date.

    Labels are anchored by corner rather than placed with .x/.y: the layout
    stacks bounding boxes, and Label.y sits near the baseline, not the top.
    """

    wrapped_text_width = 700
    text_left = 50
    greeting_top = 46 # top of the greeting's bounding box
    divider_thickness = 1
    # A rule under a heading belongs nearer the heading than the body, so these
    # are deliberately unequal rather than a symmetric pair.
    divider_gap_above = 8
    divider_gap_below = 15
    header_gap = 40 # least room between the greeting and the date
    # Every character a date can hold, to measure the header by.
    date_glyphs = "ADFJMNOSTWabcdeghilmnoprstuvy, 0123456789"
    columns = ("Text", "Passage")
    optional = ("Version",)

    @staticmethod
    def set_citation(text_area, passage_area, line_spacing, lines):
        """Sit the citation on the verse's own baseline grid.

        One line pitch below the verse's last baseline, so the citation reads
        as the next line of the block. Label.y is a fixed offset from the
        baseline for a given face, which makes it the coordinate to step;
        hanging the citation's box off the bottom of the verse's box instead
        let the glyphs of both move it, and it rode up to 18px high.

        Args:
            text_area: The positioned verse label.
            passage_area: The citation label, already anchored for x.
            line_spacing: The family's leading, as passed to the verse label.
            lines: How many lines the verse wrapped to.
        """
        # adafruit_display_text steps a line by int(box height * line_spacing);
        # match it exactly or the citation drifts as lines are added.
        pitch = int(text_area.font.get_bounding_box()[1] * line_spacing)
        passage_area.y = text_area.y + lines * pitch

    @staticmethod
    def bottom(area):
        """Find the panel y of a label's lowest ink.

        Args:
            area: A positioned Label.

        Returns:
            The y of the last row the label can put ink on.
        """
        return area.y + area.bounding_box[1] + area.height

    def __init__(self, row, greetings, notices, dates=()):
        """Lay out the card.

        Args:
            row: Cells keyed by column.
            greetings: Function listing phrases for the time of day.
            notices: Function building the warnings.
            dates: Today's date worded longest first, or empty to leave it out.
        """
        margin = 5 # slack left below the citation
        floor = HEIGHT - borders.MARGIN - margin
        family, line_spacing = choice(FAMILIES)
        # Drawn once, outside the fit loop: picking per attempt would spend a
        # time_diff() on each and resize the greeting band as it went.
        phrases = greetings()
        citation = row["Passage"]
        if row["Version"]:
            citation += f" ({row['Version']})"
        greeting_text = choice(phrases)

        # Step down the faces until the passage fits. Measuring beats guessing
        # from the character count, because the number of lines depends on
        # where the words happen to break.
        for font_path in faces(family):
            gc.collect() # a rejected face and its labels are dead; reclaim them
            font = load_face(font_path, [row["Text"], citation, self.date_glyphs] + phrases)

            greeting_area = label.Label(font, text=greeting_text)
            greeting_area.anchor_point = (0.5, 0.0) # centred over the text column
            greeting_area.anchored_position = (
                self.text_left + self.wrapped_text_width // 2, self.greeting_top)

            # With a date the greeting moves left to share the line with it.
            date_area = None
            for text in dates:
                date_area = label.Label(font, text=text)
                if (greeting_area.width + self.header_gap + date_area.width
                        <= self.wrapped_text_width):
                    break
            if date_area:
                greeting_area.anchor_point = (0.0, 0.0)
                greeting_area.anchored_position = (self.text_left, self.greeting_top)
                date_area.anchor_point = (1.0, 0.0)
                date_area.anchored_position = (
                    self.text_left + self.wrapped_text_width, self.greeting_top)
                date_area.y = greeting_area.y # the same baseline

            wrapped_lines = wrap_text_to_pixels(row["Text"], self.wrapped_text_width, font=font)
            # The band under the greeting is measured from the tallest phrase
            # that could have come up, or any date, not the pick. Label height
            # follows the glyphs present, so measuring the pick would slide the
            # rule and the passage under it between refreshes, and would leave
            # sim/preview.py --audit unable to reproduce its own numbers.
            band = max(label.Label(font, text=phrase).height
                       for phrase in phrases + [self.date_glyphs])
            divider_y = self.greeting_top + band + self.divider_gap_above
            text_y = divider_y + self.divider_thickness + self.divider_gap_below

            text_area = label.Label(font, text="\n".join(wrapped_lines),
                                    line_spacing=line_spacing)
            text_area.anchor_point = (0.0, 0.0)
            text_area.anchored_position = (self.text_left, text_y)

            passage_area = label.Label(font, text=citation)
            passage_area.anchor_point = (1.0, 0.0) # sets x; y comes from the grid
            passage_area.anchored_position = (750, text_y)
            self.set_citation(text_area, passage_area, line_spacing,
                              len(wrapped_lines))
            if self.bottom(passage_area) <= floor:
                break
        else:
            # Nothing fit even at the smallest face; trim rather than draw off
            # the panel. No row in the current sheet reaches this.
            while len(wrapped_lines) > 1 and self.bottom(passage_area) > floor:
                wrapped_lines = wrapped_lines[:-1]
                text_area = label.Label(font, text="\n".join(wrapped_lines) + "...",
                                        line_spacing=line_spacing)
                text_area.anchor_point = (0.0, 0.0)
                text_area.anchored_position = (self.text_left, text_y)
                self.set_citation(text_area, passage_area, line_spacing,
                                  len(wrapped_lines))

        self.g = displayio.Group()
        self.g.append(borders.random_border(WIDTH, HEIGHT))
        self.g.append(greeting_area)
        if date_area:
            self.g.append(date_area)
        self.g.append(borders.hairline(self.text_left, divider_y,
                                       self.wrapped_text_width, self.divider_thickness))
        self.g.append(text_area)
        self.g.append(passage_area)
        # Bottom left, on the citation's line, which is otherwise empty there.
        for notice in notices(self.text_left, floor):
            self.g.append(notice)


class Cipher():
    """A message in a Pigpen cipher face, with a readable signature.

    Anchored by corner for the reason Passage is: Label.y sits near the
    baseline, so a height compared against a gap measured from the top edge
    comes out adrift.
    """

    columns = ("Message", "Signature")
    optional = ()

    wrapped_text_width = 680
    text_left = 60
    text_top = 90
    signature_top = 420
    date_top = 46

    def __init__(self, row, greetings, notices, dates=()):
        font = bitmap_font.load_font("/fonts/pigpen/pigpen24.pcf")
        font_signature = bitmap_font.load_font("/fonts/vollkorn/vollkorn16.pcf")

        wrapped_lines = wrap_text_to_pixels(row['Message'], self.wrapped_text_width, font=font)

        # Keep the cipher clear of the signature. No ellipsis: the Pigpen font
        # has no punctuation to render one with.
        budget = self.signature_top - self.text_top - 5
        text_area = label.Label(font, text="\n".join(wrapped_lines))
        while len(wrapped_lines) > 1 and text_area.height > budget:
            wrapped_lines = wrapped_lines[:-1]
            text_area = label.Label(font, text="\n".join(wrapped_lines))

        text_area.anchor_point = (0.0, 0.0)
        text_area.anchored_position = (self.text_left, self.text_top)

        message_area = label.Label(font_signature, text=row['Signature'])
        message_area.anchor_point = (0.0, 0.0)
        message_area.anchored_position = (self.text_left, self.signature_top)

        self.g = displayio.Group()
        self.g.append(borders.random_border(WIDTH, HEIGHT))
        self.g.append(text_area)
        self.g.append(message_area)
        if dates:
            date_area = label.Label(font_signature, text=dates[0])
            date_area.anchor_point = (1.0, 0.0)
            date_area.anchored_position = (
                self.text_left + self.wrapped_text_width, self.date_top)
            self.g.append(date_area)


class Block():
    """A run of text in a Flow layout.

    Attributes:
        text: What to show.
        align: "left", "center" or "right".
        scale: Whole number enlargement of the face, for headlines.
        gap: Space above, as a fraction of a line.
        bullet: Mark hung in the margin of the first line, indenting the rest.
        rule: Whether to draw a hairline above.
    """

    def __init__(self, text, align="left", scale=1, gap=0, bullet="", rule=False):
        self.text = text
        self.align = align
        self.scale = scale
        self.gap = gap
        self.bullet = bullet
        self.rule = rule


class Flow():
    """A layout that stacks blocks of text, shrinking the face until they fit.

    Subclasses give columns, optional and blocks(). Blocks with no text are left
    out, so an empty cell closes up rather than leaving a hole.
    """

    columns = ()
    optional = ()
    centred = False # down the panel, rather than starting at the top
    titled = False # opens with a title, which can share the date's line

    left = 50
    width = 700
    top = 46
    indent = 34 # of a bulleted block
    notice_height = 26
    header_gap = 40 # least room between a title and the date
    families = None # to choose from, if not all of FAMILIES

    def blocks(self, row):
        """List the Blocks for a row, top to bottom."""
        raise NotImplementedError

    def frame(self):
        """Build the border."""
        return borders.random_border(WIDTH, HEIGHT)

    def wrap(self, block, font):
        """Break a block's text into lines that fit across the card."""
        width = self.width - (self.indent if block.bullet else 0)
        return wrap_text_to_pixels(block.text, width // block.scale, font=font)

    @staticmethod
    def measure(blocks, wrapped, pitch):
        """Find the height of the whole stack in pixels."""
        height = 0
        for index, block in enumerate(blocks):
            height += len(wrapped[index]) * pitch * block.scale
            if index:
                height += int(block.gap * pitch)
        return height

    def __init__(self, row, greetings, notices, dates=()):
        self.g = displayio.Group()
        self.g.append(self.frame())
        floor = HEIGHT - borders.MARGIN - 5
        for notice in notices(self.left, floor):
            self.g.append(notice)
        if len(self.g) > 1:
            floor -= self.notice_height # keep the text clear of them
        date = "".join(dates[:1]) # there is always width for the longest

        blocks = [block for block in self.blocks(row) if block.text.strip()]
        family, line_spacing = choice(self.families or FAMILIES)
        for font_path in faces(family):
            gc.collect() # a rejected face is dead; reclaim it
            font = load_face(font_path, [date] + [block.text + block.bullet for block in blocks])
            pitch = int(font.get_bounding_box()[1] * line_spacing)
            wrapped = [self.wrap(block, font) for block in blocks]
            # A short title goes on the left of the date's line, and otherwise
            # the date has the line to itself.
            shared = bool(date and self.titled and blocks and not blocks[0].rule
                          and len(wrapped[0]) == 1
                          and label.Label(font, text=wrapped[0][0]).width + self.header_gap
                          + label.Label(font, text=date).width <= self.width)
            top = self.top + (pitch if date and not shared else 0)
            room = floor - top
            height = self.measure(blocks, wrapped, pitch)
            if height <= room:
                break
        else:
            # Too long even at the smallest face, so trim whichever block is
            # tallest, then drop blocks from the end.
            while blocks and height > room:
                tallest = max(range(len(blocks)),
                              key=lambda i: len(wrapped[i]) * blocks[i].scale)
                if len(wrapped[tallest]) > 1:
                    lines = wrapped[tallest][:-1]
                    # In place of the last letters, as the line may be full.
                    lines[-1] = lines[-1][:-3].rstrip() + "..."
                    wrapped[tallest] = lines
                else:
                    blocks.pop()
                    wrapped.pop()
                height = self.measure(blocks, wrapped, pitch)

        if date:
            self.place(font, date, self.left, self.top + pitch * 3 // 4, "right", 1)
        if shared and blocks:
            blocks[0].align = "left"
        y = top
        if self.centred: # on the whole card, unless that would meet the date
            y = max(top, (self.top + floor - height) // 2)
        for index, block in enumerate(blocks):
            if index:
                gap = int(block.gap * pitch)
                if block.rule:
                    self.g.append(borders.hairline(self.left, y + gap // 2, self.width))
                y += gap
            step = pitch * block.scale
            # Baselines are placed by the pitch, which the families share, not
            # by their boxes, which they do not.
            baseline = y + step * 3 // 4
            x = self.left
            if block.bullet:
                self.place(font, block.bullet, x, baseline, "left", 1)
                x += self.indent
            for line in wrapped[index]:
                self.place(font, line, x, baseline, block.align, block.scale)
                baseline += step
            y += len(wrapped[index]) * step

    def place(self, font, text, x, baseline, align, scale):
        """Add one line of text to the card."""
        area = label.Label(font, text=text, scale=scale, base_alignment=True)
        anchor = {"left": 0.0, "center": 0.5, "right": 1.0}[align]
        area.anchor_point = (anchor, 0.0) # sets x; y is the baseline
        area.anchored_position = (x if align == "left" else
                                  int(self.left + self.width * anchor), 0)
        area.y = baseline
        self.g.append(area)


def quoted(text):
    """Put curly quotes round text, unless it has quotes already or is empty."""
    text = text.strip()
    if not text or text[0] in "\"\u201c\u2018'":
        return text
    return "\u201c" + text + "\u201d"


class Quote(Flow):
    """A quotation, centred, with who said it."""

    columns = ("Quote", "Author")
    optional = ("Source",)
    centred = True

    def blocks(self, row):
        credit = ", ".join([part for part in (row["Author"], row["Source"]) if part.strip()])
        return [Block(quoted(row["Quote"]), align="center"),
                Block("\u2014 " + credit if credit else "", align="right", gap=0.6)]


class Definition(Flow):
    """A word, what it means and how it is used."""

    columns = ("Word", "Definition")
    optional = ("Type", "Example")
    centred = True

    def blocks(self, row):
        return [Block(row["Word"], scale=2),
                Block(row["Type"]),
                Block(row["Definition"], gap=0.7, rule=True),
                Block(quoted(row["Example"]), gap=0.5)]


class Question(Flow):
    """A question, and beneath a rule its answer or how to reveal it."""

    columns = ("Question", "Answer")
    centred = True
    hint = "Press the button next to reset for the answer"

    def __init__(self, row, greetings, notices, dates=(), revealed=True):
        self.revealed = revealed
        super().__init__(row, greetings, notices, dates)

    def blocks(self, row):
        answer = row["Answer"] if self.revealed else self.hint
        return [Block(row["Question"], align="center"),
                Block(answer, align="center", gap=1, rule=True)]


class List(Flow):
    """A title over bullet points, separated by semicolons in the cell."""

    columns = ("Title", "Items")
    titled = True

    def blocks(self, row):
        items = [item.strip() for item in row["Items"].split(";") if item.strip()]
        return [Block(row["Title"], align="center")] + [
            Block(item, bullet="\u2022", gap=0.2 if index else 0.7, rule=not index)
            for index, item in enumerate(items)]


class Article(Flow):
    """A title over a paragraph."""

    columns = ("Title", "Text")
    optional = ("Source",)
    titled = True

    def blocks(self, row):
        return [Block(row["Title"], align="center"),
                Block(row["Text"], gap=0.7, rule=True),
                Block(row["Source"], align="right")]


class Number(Flow):
    """One big figure and what it counts."""

    columns = ("Number", "Label")
    optional = ("Detail",)
    centred = True

    def blocks(self, row):
        return [Block(row["Number"], align="center", scale=3),
                Block(row["Label"], align="center"),
                Block(row["Detail"], align="center", gap=0.7, rule=True)]


class Record(Flow):
    """Any other table: the first column as a title, the rest as a list."""

    titled = True

    @staticmethod
    def suits(headings):
        """Whether there are at least two named columns to show."""
        return len([name for name in headings if Record.shown(name)]) >= 2

    @staticmethod
    def shown(name):
        """Whether a column is for showing: named, and not the Date schedule."""
        return name.strip().lower() not in ("", "date")

    def blocks(self, row):
        cells = [(name, value) for name, value in row.items() if self.shown(name)]
        rest = [(name, value) for name, value in cells[1:] if value.strip()]
        return [Block(cells[0][1], align="center")] + [
            Block(name + ": " + value, gap=0.2 if index else 0.7, rule=not index)
            for index, (name, value) in enumerate(rest)]


class Problem():
    """A plain message, for when there is nothing to show. Not for sheets."""

    text_left = 60
    wrapped_text_width = 680
    text_top = 150

    def __init__(self, title, message):
        font = bitmap_font.load_font("/fonts/bookplain/bookplain22.pcf")
        lines = [title, ""]
        lines += wrap_text_to_pixels(message, self.wrapped_text_width, font=font)
        lines.append("")
        lines += wrap_text_to_pixels(
            "It will try again at the next refresh. To try now, press the button "
            "farthest from reset. To change the Wi-Fi network, hold the one next to "
            "reset for five seconds.",
            self.wrapped_text_width, font=font)
        text_area = label.Label(font, text="\n".join(lines), line_spacing=1.0)
        text_area.anchor_point = (0.0, 0.0)
        text_area.anchored_position = (self.text_left, self.text_top)

        self.g = displayio.Group()
        self.g.append(borders.single(borders.palette(), WIDTH, HEIGHT))
        self.g.append(text_area)


def qr_code(data, box):
    """Draw a QR code.

    Args:
        data: The bytes to encode.
        box: The most its sides may measure, in pixels.

    Returns:
        A displayio.Group to position, and the length of its sides.
    """
    import adafruit_miniqr # only ever needed by Setup and Guide

    code = adafruit_miniqr.QRCode(error_correct=adafruit_miniqr.L)
    code.add_data(data)
    code.make()
    size = code.matrix.width
    bitmap = displayio.Bitmap(size, size, 2)
    for y in range(size):
        for x in range(size):
            if code.matrix[x, y]:
                bitmap[x, y] = 1
    scale = box // size
    holder = displayio.Group(scale=scale)
    holder.append(displayio.TileGrid(bitmap, pixel_shader=borders.palette()))
    return holder, size * scale


PROJECT_URL = "https://github.com/Soyokaze-42/wisdom-display"

# The pages of the guide: a title, then the points under it. State has room to
# remember six pages.
GUIDE = (
    ("Finding the buttons",
     "Start at the power switch. The buttons after it are Reset, Keep, Back and "
     "Forward, in that order.",
     "Press Forward, the last button, for the next page.",
     "Press Back for the page before.",
     "Press Keep to leave this guide.",
     "The screen takes about five seconds to change."),
    ("Everyday use",
     "New cards appear on a schedule during the day.",
     "To see another card now, press Forward.",
     "To return to an earlier card, press Back.",
     "To keep a card for a day, press Keep. Press it again to let the card go.",
     "To see the answer to a riddle, press Keep."),
    ("Settings and Wi-Fi",
     "To open the settings, hold Keep for five seconds. Then follow the steps on "
     "the screen.",
     "You will use your phone to set the Wi-Fi, time zone and cards.",
     "To read this guide again, hold Forward for five seconds."),
    ("Power and charging",
     "If a battery symbol appears on a card, charge the display with a USB cable.",
     "When the power is off, the last card stays on the screen. This is normal.",
     "If the display seems stuck, press Reset. It will restart and download your "
     "cards again."),
    ("Using your own cards",
     "To use your own Google Sheet, put its link in the settings.",
     "New rows appear within a week. To get them now, press Reset.",
     "The first cards take a few minutes.",
     "Scan this code for more help."),
)


class Guide(Flow):
    """A page of GUIDE, on how to use the display. Not for sheets."""

    titled = True
    families = (("bookplain", dict(FAMILIES)["bookplain"]),)
    code_box = 190 # the QR code's side at most, on the last page

    def __init__(self, page):
        self.first, self.last = page == 0, page == len(GUIDE) - 1
        super().__init__(GUIDE[page], None, self.footer,
                         (f"{page + 1} of {len(GUIDE)}",))
        if self.last:
            code, side = qr_code(PROJECT_URL.encode(), self.code_box)
            code.x = self.left + self.width - side
            code.y = (HEIGHT - side) // 2 + 10
            self.g.append(code)

    def frame(self):
        return borders.single(borders.palette(), WIDTH, HEIGHT)

    def footer(self, x, bottom):
        """Say what the buttons do here, where a card has its warnings."""
        text = "     ".join(["Forward: finish" if self.last else "Forward: next page"]
                            + ([] if self.first else ["Back: previous page"])
                            + ["Keep: close"])
        area = label.Label(bitmap_font.load_font("/fonts/vollkorn/vollkorn16.pcf"), text=text)
        area.anchor_point = (0.0, 1.0)
        area.anchored_position = (x, bottom)
        return [area]

    def wrap(self, block, font):
        width = self.width
        if self.last and block.bullet:
            self.width -= self.code_box + 20 # beside the code
        lines = super().wrap(block, font)
        self.width = width
        return lines

    def blocks(self, row):
        return [Block(row[0])] + [
            Block(point, bullet="\u2022", gap=0.3 if index else 0.7, rule=not index)
            for index, point in enumerate(row[1:])]


class Setup():
    """How to reach the board's own network and settings page. Not for sheets."""

    left = 50
    top = 46
    code_box = 300 # the QR code's side at most

    def __init__(self, network, password, address):
        font = bitmap_font.load_font("/fonts/bookplain/bookplain22.pcf")
        self.g = displayio.Group()
        self.g.append(borders.single(borders.palette(), WIDTH, HEIGHT))

        holder, side = qr_code(f"WIFI:T:WPA;S:{network};P:{password};;".encode(),
                               self.code_box)
        holder.x = WIDTH - self.left - side
        holder.y = (HEIGHT - side) // 2
        self.g.append(holder)

        width = holder.x - self.left - 30
        lines = []
        for text in ("Display settings", "",
                     "1. Scan the code with a phone to join its network, or join it by hand:",
                     f"{network}", f"password {password}", "",
                     "2. If no page opens, go to", f"http://{address}"):
            lines += wrap_text_to_pixels(text, width, font=font) or [""]
        area = label.Label(font, text="\n".join(lines), line_spacing=1.0)
        area.anchor_point = (0.0, 0.5)
        area.anchored_position = (self.left, HEIGHT // 2)
        self.g.append(area)


TEMPLATES = (Passage, Cipher, Quote, Definition, Question, List, Article, Number,
             Record)


def find(headings):
    """Choose the template for a tab.

    Args:
        headings: The tab's column headings, or a row keyed by them.

    Returns:
        A template class, or None if there are not even two named columns.
    """
    names = [name.strip().lower() for name in headings]
    for template in TEMPLATES:
        if template is Record:
            if Record.suits(names):
                return Record
        elif all([column.lower() in names for column in template.columns]):
            return template
    return None


def build(row, greetings, notices, revealed=True, dates=()):
    """Lay out a row on the template its headings call for.

    Args:
        row: Cells keyed by heading, in sheet order.
        greetings: Function listing phrases for the time of day.
        notices: Function building the warnings, given x and bottom.
        revealed: Whether a Question shows its answer.
        dates: Today's date worded longest first, or empty to leave it out.

    Returns:
        The template, whose g is the displayio.Group to show.
    """
    template = find(row)
    if template is not Record:
        given = {name.strip().lower(): value for name, value in row.items()}
        row = {column: given.get(column.lower(), "")
               for column in template.columns + template.optional}
    if template is Question:
        return Question(row, greetings, notices, dates, revealed)
    return template(row, greetings, notices, dates)
