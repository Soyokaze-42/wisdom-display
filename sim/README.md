# Desktop card preview

Renders the e-ink cards from `wisdom.py` to a PNG on your Mac, so layout changes
can be checked without flashing the board.

This is **not** a CircuitPython simulator. It imports the real `wisdom.py` and
drives the real `adafruit_display_text` / `adafruit_bitmap_font` libraries
against the real fonts in `../fonts/`, so wrapping, glyph metrics and
anchoring are computed by the same code that runs on the device. Only the
hardware beneath is faked.

**Simulated:** font loading, text wrapping, label geometry, the `displayio`
group tree, and the 800x480 panel geometry.

**Not simulated:** wifi, NTP, the Google Sheets download, `microcontroller.nvm`,
deep sleep, and the UC8179 panel. Those are stubbed only far enough to let
`wisdom.py` import. Nothing here validates the sync or power paths.

## Setup

```sh
python3.11 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

Needs Python 3.11+; `wisdom.py` uses a PEP 701 f-string that 3.9 cannot parse.

## Use

```sh
./.venv/bin/python preview.py                    # random fixture proverb
./.venv/bin/python preview.py --longest          # worst case in the fixtures
./.venv/bin/python preview.py --row 3 --hour 14  # specific row, specific UTC hour
./.venv/bin/python preview.py --secret           # the Pigpen cipher card
./.venv/bin/python preview.py --battery 3.3 --synced-days 30  # the warnings
./.venv/bin/python preview.py --problem "Some text"  # the no-proverbs card
./.venv/bin/python preview.py --border dashed    # force one border
./.venv/bin/python preview.py --border all       # one card per border
./.venv/bin/python preview.py --family vollkorn  # force one font family
./.venv/bin/python preview.py --family all       # the same row in every family
./.venv/bin/python preview.py --all              # one PNG per fixture row
./.venv/bin/python preview.py --text "some new proverb" --passage "Proverbs 1:1"
```

A card draws its font family at random, the same way it draws its border, so
two runs of the same row will not match. Pin one with `--family NAME` whenever
the point is to compare something else. `--family all` renders the row once per
family, named `row3-brush.png` and so on.

`--hour` sets the RTC hour **in UTC**, which is what the board's clock holds;
`greeting()` converts to local using `TZ_OFFSET` and `TZ_DST_RULE`. Use
`--utc "2027-03-14 08:00"` to pin an exact instant, which is how to look at a
card either side of a daylight saving transition.

Both settings are read with `os.getenv`, so on the host they come from the
environment rather than `settings.toml`:

```sh
TZ_OFFSET=-5 TZ_DST_RULE=none ./.venv/bin/python preview.py --row 1
```

Output lands in `out/`. Content that runs past a panel edge gets a red rule
drawn on that edge and an `*** OVERFLOWS PANEL ***` note on stdout.

## Checking real data

The fixtures in `fixtures/` are a small hand-written sample. To run against the
900 real rows, mount the board and point at it:

```sh
./.venv/bin/python preview.py --data-dir /Volumes/CIRCUITPY --audit --family all
```

`--audit` measures every row and lists the ones whose citation line falls off
the bottom of the panel, and exits non-zero if any does. `Passage` steps
down through a family's four faces until the passage fits, so a row reported
here means even the 16 point face was not enough. Without `--family` it audits
every family in turn, which is what you want after adding a long proverb, a
family, or anything that changes the height budget.

All four families currently clear all 899 rows.

## Templates

```sh
./.venv/bin/python preview.py --templates   # redraw docs/templates/*.png
./.venv/bin/python test_templates.py
```

The test checks that headings choose the right template, that awkward rows stay
inside the border in every font, and that `docs/templates.md` covers them all.

## Time arithmetic

```sh
./.venv/bin/python test_time.py
```

Checks `dst_offset()` against Python's `zoneinfo` hour by hour across ten
years for each daylight saving rule and several part-hour zones, confirms the
derived US transition dates, and walks the refresh schedule through both transitions to confirm the sleeps come out at 23 and 25 hours.
Run it after touching anything in the time functions.

Note that `preview.py` replaces `time.localtime` and `time.mktime` with UTC
based versions, because CircuitPython has no host timezone and CPython's
versions would otherwise make every result here reflect the Mac's own zone.

## Sync, shuffle and warnings

```sh
./.venv/bin/python test_sync.py
./.venv/bin/python test_cards.py
./.venv/bin/python test_features.py
```

The first runs the real download code against a fake network, including a wrong
tab name and tabs turned off in `SHEETS`. The second covers the no-repeat shuffle,
the low battery and old data warnings, and the card shown with no proverbs. The
third covers dates, hours, the buttons, holding, sync retries and the phone
settings page, which it uses over real sockets on this computer.

## Notes

- `.venv/` and `out/` are host-side only. Never copy this directory to
  `CIRCUITPY` — it is not device content and the flash is small.
- Text is drawn black-on-white to match how the panel reads, regardless of the
  `Label` color, which defaults to white.
