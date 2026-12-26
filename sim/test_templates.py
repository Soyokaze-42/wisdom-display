"""Check that headings choose the right template, and that awkward rows fit.

    ./.venv/bin/python test_templates.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preview import HEIGHT, PROJECT, SAMPLES, install_stubs, load_code, measure_content

install_stubs()
mod = load_code()
templates = mod.templates
failures = []


def check(name, got, want):
    """Record a failure unless got equals want."""
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")


def name_of(headings):
    """The name of the template for some headings, or None."""
    found = templates.find(headings)
    return found and found.__name__


# --- choosing ----------------------------------------------------------------
check("a sample for every template", sorted(SAMPLES),
      sorted(t.__name__ for t in templates.TEMPLATES))
for name, row in SAMPLES.items():
    check(f"{name} chosen", name_of(row), name)
    check(f"{name} chosen in any order", name_of(list(row)[::-1]) , name)
    template = getattr(templates, name)
    if template.columns:
        check(f"{name} needs only its required columns", name_of(template.columns), name)
check("case and spaces ignored", name_of([" quote", "AUTHOR "]), "Quote")
check("extra columns ignored", name_of(["Id", "Question", "Answer", "Notes"]), "Question")
check("one column is not enough", name_of(["Foo", ""]), None)
check("nothing", name_of([]), None)

# --- fitting -----------------------------------------------------------------
long_text = "The quick brown fox jumps over the lazy dog, again and again. " * 40
warning = lambda x, bottom: [mod.borders.low_battery(x, bottom - 18)]
longest = ("Wednesday, September 30", "Wednesday, Sep 30")


def clear_of_date(group, dates):
    """Whether the date is drawn, with all other text below it or well to its left."""
    labels = [part for part in group if hasattr(part, "text")]
    dated = [part for part in labels if part.text in dates]
    if len(dated) != 1:
        return False
    edge = dated[0].x + dated[0].bounding_box[0]
    return all(part.y > dated[0].y or part.x + part.bounding_box[0] + part.width <= edge - 30
               for part in labels if part is not dated[0])


for name, sample in SAMPLES.items():
    check(f"{name} is dated", clear_of_date(
        templates.build(sample, mod.greetings, lambda x, b: [], dates=longest).g, longest), True)
    template = getattr(templates, name)
    if name == "Cipher":
        continue # keeps its own fixed positions
    rows = {"sample": sample, "all long": {key: long_text for key in sample},
            "all empty": {key: "" for key in sample},
            "unbroken": {key: "W" * 200 for key in sample},
            "required only": {key: value for key, value in sample.items()
                              if not template.columns or key in template.columns}}
    if name == "List":
        rows["many items"] = {"Title": "Long", "Items": "an item; " * 60}
    if name == "Passage":
        # A citation is a line, never a paragraph.
        rows = {"sample": sample, "long": dict(sample, Text=long_text),
                "required only": rows["required only"]}
    for family in templates.FAMILIES:
        every, templates.FAMILIES = templates.FAMILIES, (family,)
        for kind, row in rows.items():
            for notices, dates in ((lambda x, bottom: [], ()), (warning, ()),
                                   (lambda x, bottom: [], longest), (warning, longest)):
                group = templates.build(row, mod.greetings, notices, dates=dates).g
                if dates:
                    check(f"{name}, {kind}, {family[0]} clear of the date",
                          clear_of_date(group, dates), True)
                box = measure_content(group)
                if box[0] is None:
                    continue
                # Glyph boxes may lean a little outside the text column.
                inside = (box[0] >= 26 and box[2] <= 774 and box[1] >= 20
                          and box[3] <= HEIGHT - mod.borders.MARGIN)
                check(f"{name}, {kind}, {family[0]} inside the border {box}", inside, True)
        templates.FAMILIES = every

# --- the guide ---------------------------------------------------------------
manual = (PROJECT / "docs/using.md").read_text()
for page, (title, *points) in enumerate(templates.GUIDE):
    group = templates.Guide(page).g
    box = measure_content(group)
    check(f"guide page {page + 1} inside the border {box}", box[0] >= 26 and box[2] <= 774
          and box[1] >= 20 and box[3] <= HEIGHT - mod.borders.MARGIN, True)
    text = " ".join(part.text for part in group if hasattr(part, "text"))
    check(f"guide page {page + 1} is complete", [word for point in points
          for word in point.split() if word not in text.split()], [])
    check(f"guide page {page + 1} pictured", f"(guide{page + 1}.png)" in manual
          and (PROJECT / f"docs/guide{page + 1}.png").exists(), True)

# --- the documentation -------------------------------------------------------
page = (PROJECT / "docs/templates.md").read_text()
for template in templates.TEMPLATES:
    name = template.__name__
    check(f"{name} documented", f"## {name}" in page, True)
    check(f"{name} pictured", f"(templates/{name.lower()}.png)" in page
          and (PROJECT / f"docs/templates/{name.lower()}.png").exists(), True)
    section = page.split(f"## {name}\n", 1)[-1].split("\n## ")[0]
    for column in template.columns + getattr(template, "optional", ()):
        check(f"{name} lists {column}", f"`{column}`" in section, True)

print("FAILURES:\n  " + "\n  ".join(failures) if failures else "all checks passed")
sys.exit(1 if failures else 0)
