# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A CircuitPython firmware project, not a hosted application. It drives an 800x480 UC8179 e-ink panel (Seeed XIAO ePaper Display) from a Seeed Xiao ESP32-S3 Sense, showing a randomly chosen biblical proverb four times a day and then deep-sleeping. A fifth wake, at midnight, changes the date in the header.

Target runtime per `boot_out.txt`: **Adafruit CircuitPython 10.0.3**, board ID `seeed_xiao_esp32_s3_sense`.

## Development workflow

`code.py` only starts `wisdom.py`, because CircuitPython compiles `code.py` on every wake. `sim/build.py` makes `build/`, a copy of the drive with our modules compiled to `.mpy`; plain `.py` works too, a second or so slower to wake. **A `.py` beats a `.mpy` of the same name**, so never leave both on the board, or it runs the stale one. The working directory mirrors the device's `CIRCUITPY` filesystem, except for `sim/`, `docs/`, `README.md`, `LICENSE`, `THIRD_PARTY.md`, `CLAUDE.md`, `.github/` and `settings.toml.example`, which are host-side only and must never be copied to the board.

**Deploy** = copy changed files to the mounted volume:

```bash
cp wisdom.py /Volumes/CIRCUITPY/
```

**Check which board that is first.** If more than one CircuitPython board is
plugged in, the mount names are assigned in connection order, and the proverbs
board can end up at `/Volumes/CIRCUITPY 1` while an unrelated board takes
`/Volumes/CIRCUITPY`. Tell them apart by the UID in
`cat /Volumes/CIRCUITPY*/boot_out.txt`.

The board reboots and runs `code.py` automatically on write. To see output, attach to the serial console (`screen /dev/tty.usbmodem* 115200`, or the Mu editor); on error the board drops to the REPL instead of sleeping.

**The cached rows exist only on the device, not in this repo**: `/data/` for the "Wisdom Passages" tab, `/secret_messages/` for "Secret Messages", and `/sheet_<crc32 of the name>/` for any other. They are populated at runtime from Google Sheets. Inspect them at `/Volumes/CIRCUITPY/data/` when debugging data problems — don't add them here.

### The filesystem-mode gotcha

`boot.py` decides who owns the filesystem, and both sides can never write at once. It reads buttons D1 and D2 at boot: unless **both** read low, it calls `storage.remount("/", readonly=False)`, which gives the *microcontroller* write access and makes the host mount **read-only**. That is the normal running state — the firmware needs to write downloaded TSVs.

So if `cp` to `/Volumes/CIRCUITPY` fails with a read-only error, that is expected behavior, not a broken board: hold both buttons while resetting to hand write access back to the computer. `boot_out.txt` records which mode the last boot chose (its wording is from the host's perspective — "Computer access is Read Only!!" means the micro can write).

Note that D1 and D2 are doubly used: they are boot-mode keys here *and*, with D4, the `PinAlarm` wake pins in `wisdom.py`.

## Architecture

`wisdom.py` holds the data layer, hardware and schedule, with the card layouts in `templates.py` and the border artwork in `borders.py`. `portal.py` is the settings page and `safemode.py` runs after a crash. They change together, so deploy all of them:

Every setting is read through `_setting()`, which looks the key up in `settings_tui.SETTINGS` and runs the console's own `parse()` over it, so the console and the firmware cannot disagree about defaults or bounds and a hand-edited `settings.toml` cannot brick the board. Add a setting there, not here.

**`Source` / `WisdomData`** — the data layer. `SOURCES` holds one `Source` per tab listed in `SHEETS`, and `weighted_choice()` picks between them in proportion to their weights; 0 is off and not downloaded. A tab's headings, not its name, decide its layout (`templates.find()`). `WisdomData.sync_if_due()` syncs from Google Sheets only if this is a cold boot (`alarm.wake_alarm is None`) or more than a week has passed. The last-sync timestamp is persisted across deep sleep as a packed 8-byte `struct` at the start of `microcontroller.nvm` — after it come `State` (sync retries, hold, watchdog count and the last eight cards) and then `draw_from_deck()`'s shuffles, one bit per row per source, so every row of a source comes up before any repeats. Changing either layout means changing its magic. Those NVM slots are the only durable state besides the TSV files. A sync also runs if an enabled source has no cached rows, or if the stamp is in the future, which means the clock was lost.

Sync downloads each enabled tab of one spreadsheet as CSV and **explodes them into one file per row** in that source's directory: `0.tsv` holds the header, `N.tsv` holds row N. This trades filesystem overhead for the ability to read a single random proverb without parsing 900 rows into RAM. Consequences worth knowing:

- The sheet and its tabs come from `SHEET_ID` and `SHEETS`. Tabs are fetched **by name through the `gviz` endpoint, which answers an unknown name with the first tab under a 200**, so `download_data()` refuses a body identical to a tab already fetched in that sync. A misspelled name is only caught if the first tab is listed too. It also refuses a web page, which is what a sheet that is not shared returns, and headings no template suits. `/export` gives TSV directly but only takes a gid. `csv_rows()` converts to the cached TSV. gviz also types each column by majority and blanks cells that disagree, so keep every column text.
- Row counts are written to `/counts.tsv` at sync time and read back from there, because listing a 900-entry directory on every wake costs real RAM. The count is only trusted if the row it names still reads; otherwise the code falls back to `len(os.listdir(path)) - 1`.
- Writes are skipped when content is unchanged, to limit flash wear.
- Tabs dropped from `SHEETS` have their directories deleted, but only after a sync in which every enabled tab succeeded. The stamp needs that too.
- Rows dropped from the sheet are deleted after each download, so the cache cannot outlive the spreadsheet. That sweep is why a download is refused unless it returns a header **and** at least one row: an empty or truncated body under a 200, which is how the export endpoint answers some throttling and auth conditions, would otherwise delete every cached row and leave the next wake nothing to draw. The cost is that a sheet deliberately emptied to its header keeps serving the old rows.
- The NVM stamp is written only when NTP actually set the clock. It is read back as an age, so stamping it from an unset RTC would claim a sync from decades ago, or suppress the next one for a week if the clock ran ahead.

**`templates.py`** — layout. `TEMPLATES` lists every layout, most specific first, and `find()` gives a tab the first whose `columns` it has, ending in `Record`, which takes any table of two or more columns. `docs/templates.md` pictures each one; `sim/test_templates.py` fails if a template is missing from it. Most subclass `Flow`, which stacks `Block`s of text and steps the face down until they fit, so a new layout is a `blocks()` method. It places lines by baseline and by the shared pitch rather than by font box, for the reason `line_spacing` differs per family.

`Passage` and `Cipher` predate `Flow` and are laid out by hand. Each builds a `displayio.Group` of `label.Label`s positioned in absolute pixels against the 800x480 panel. `Passage` positions its labels with `anchor_point`/`anchored_position` rather than `.x`/`.y`, because the layout stacks bounding boxes and needs their true edges — `Label.y` sits near the baseline, not the top, so mixing the two silently loses the ascent. **The citation is the one exception, and deliberately so**: `set_citation()` puts it one line pitch below the verse's last baseline by stepping `.y`, because there the baseline is exactly what is wanted. `Label.y` is a fixed offset from the baseline for a given face, so stepping it holds the rhythm whatever glyphs are present; hanging the citation's box off the bottom of the verse's box instead let the glyphs of both move it, and it sat up to 18px high — right on only 376 of the 3596 row/family pairs. `bottom()` measures the citation's lowest ink, and that, not the verse's height, is what the fit loop tests against the panel. The greeting and the date share a line with a hairline beneath it (without a set clock there is no date and the greeting is centred; `Flow` puts the date at the top right, on a line of its own unless a `titled` layout has a title short enough to share it, and `Cipher` puts it there in the signature's face); the gaps either side of that rule are deliberately unequal. The band that rule sits below is measured from **the tallest phrase `greetings()` could have returned, and every character a date can hold**, not the one drawn — `Label` height follows the glyphs present, so sizing it to the pick slid the rule and the whole passage up to 8px between refreshes and made `--audit` irreproducible. `wrap_text_to_pixels` handles line breaking. `Passage` draws one of the four `FAMILIES` at random per card, then steps down through that family's four faces (22, 20, 18, 16) and takes the first where the wrapped text plus the citation fits the panel, so the whole card scales together. It measures rather than guessing from character count, because the line count depends on where words break; of the 899 current rows, Brush holds 22 on 885, Reader on 888, Vollkorn on 898 and bookplain on all of them, and none of the four ever needs to go below 20. `Cipher` is an easter egg rendered in a Pigpen cipher font, shown with 1% probability by default through its weight in `SHEETS`; it anchors by corner for the same reason.

**`build_card()` / `Problem` / `notices()`** — what the panel says when something is wrong. A source with no cached rows raises `NoRows` and is passed over; if none is left a `templates.Problem` gives the reason, from `WisdomData.problem`. `notices()` adds a small low battery icon and an old-data or lost-clock line at the bottom left of a proverb, on the citation's row. The battery is read through the EE04 carrier's divider: ADC on D0, enabled by D5 high. It is measured once, at the start of a run: after a sync and a draw together the ADC was seen stuck at full scale. The factor of two is inferred from Seeed's sample code; a charging cell reads a plausible 4.17 V, but it has not been checked against a meter.

**`CardDisplay`** — hardware. The pin assignments in its class body are for the XIAO ePaper Display carrier and are not the board's defaults; `rotation=180` and `black_bits_inverted=False` are panel-specific and were tuned empirically. The SPI bus and panel are built in `__init__` rather than the class body so the panel is not powered up while data loading is still going. `show()` waits on `display.busy` before returning, because `refresh()` only *starts* the update and deep sleeping mid-update leaves the panel half drawn. It drives the panel itself instead of using `adafruit_uc8179`, whose `always_toggle_chip_select` costs two seconds a card. Refreshes are quick (1.5s, the panel's own hot-weather waveform) except at midnight, every eighth button press (`THOROUGH_EVERY`), after a reset and for the setup screen. Those use the standard 3.8s one, which clears the ghosting quick ones leave; the owner asked for midnight to be the only scheduled one. After each refresh the controller is put in deep sleep, which only a reset ends. Repeated *partial* refreshes left a ghost that outlasted several full ones.

**Midnight** — `next_wake()` adds local midnight to `REFRESH_HOURS`. `build_card()` then redraws the same card without syncing, so `REFRESH_HOURS` still decides when cards change and the sync backoff still counts refreshes. A card dated today, or no longer today, does change then. `card_day()` reads a minute ahead because a wake can come slightly early and would otherwise leave yesterday's date up until morning. If 0 is in `REFRESH_HOURS` it is an ordinary refresh.

**`borders.py`** — decorative frames, one picked at random per card. Each is a `displayio.Group` built from filled `Bitmap`s in single-tile `TileGrid`s, or one small tile repeated along a run for the dashed styles, so a whole frame costs about a kilobyte rather than the 48K a full-panel bitmap would need. `borders.MARGIN` is how much room at each edge the cards must leave clear, and `Passage` subtracts it from the height budget — so raising it can push long passages down to a smaller face. Add a design by writing the function and adding it to `BORDERS`.

**`greeting_hour()` / `greetings()` / `greeting()` / `time_diff()`** — the sleep schedule. These pick the greeting text and the seconds until the next wake. `greetings()` returns the whole set for the hour because `Passage` needs to measure it; `greeting()` picks one.

### Time: UTC on the wire, local on the panel

The RTC always holds **UTC**. `adafruit_ntp.NTP` is constructed with `tz_offset=0` so that is explicit and cannot drift if the library starts honoring `CIRCUITPY_NTP_TZ_OFFSET`, which it currently ignores.

Everything user-facing is computed in local time from two settings in `settings.toml`:

- `TZ_OFFSET` — hours from UTC in **standard** (winter) time: an int, or quoted text such as `"5:30"` for part hours, since CircuitPython's `settings.toml` has no floats. `wisdom.py` holds it in seconds as `UTC_OFFSET`.
- `TZ_DST_RULE` — `"US"`, `"EU"` (and the UK), `"AU"` (its south-eastern states), `"NZ"`, or `"none"` to stay on standard time all year.

`dst_offset()` derives the transitions from `DST_RULES` — for the US, 02:00 local standard on the second Sunday in March, to 02:00 local daylight on the first Sunday in November — rather than tabulating dates, so it does not expire. The EU changes everywhere at 01:00 UTC, and summer in Australia and New Zealand spans the new year. If a law changes, that table is the only place to edit; a new rule also goes in the `TZ_DST_RULE` options in `settings_tui.py`.

`REFRESH_HOURS` is in **local wall clock time**, so the schedule holds its place across a daylight saving change; the interval spanning a transition is 23 or 25 hours rather than 24. `greetings()` reads local hours and ends in an `else`, so it is total by construction.

The hour it reads comes from `greeting_hour()`, which is the middle of the stretch the card will hang there for — `time_diff() // 2` past now — not the moment it was drawn. A card is read for hours after it is written, so the wording has to suit the whole interval: one drawn at 05:00 that stays up until 11:00 is a morning card. This is also what keeps the wording right when `REFRESH_HOURS` is edited from the settings console, without `greeting()` knowing the schedule. Its own boundaries (6, 12, 17, 21) are the hours at which morning becomes afternoon and so on — facts about the day, not a second copy of the schedule — so **don't "fix" them to match `REFRESH_HOURS`**; they are deliberately independent, and on the default schedule the two agree at every hour anyway.

Changing timezone is a `settings.toml` edit and changing the schedule is `REFRESH_HOURS`. Neither should require touching the arithmetic. `sim/test_time.py` checks all of it against Python's tz database.

## Constraints

- `lib/` holds pre-compiled `.mpy` modules from the Adafruit bundle. These are **version-locked to the CircuitPython major version** — a 10.x board needs the 10.x bundle, and mixing them produces import errors that look like corruption. Replace them from the matching bundle, don't hand-edit.
- Fonts are PCF bitmaps under `fonts/`, **generated by `sim/make_fonts.py` from the BDF sources in `sim/fonts/`**; the board took three seconds a card to parse BDF. They are named by the otf2bdf point size at 100dpi, which is not the pixel height (`brush22` is 30px). `faces()` **derives the path from the family name** — `/fonts/NAME/NAME<size>.pcf` — so a new family needs its directory and every file basename to match the name in `FAMILIES`, at all four sizes, or the card fails to load a face mid-boot. Loading is not free; `Passage` loads one face per fit attempt and calls `gc.collect()` between them.
- Each family also carries its own `line_spacing`, because that value is a multiple of the font's own bounding box rather than a pixel measure, and the boxes are not comparable: Brush's swashes make its box 54px where the other three are 34 to 42. The values in `FAMILIES` all reproduce Brush's original 40.5px baseline pitch. Reusing one number across families collapses the leading on all but Brush and drops descenders onto the next line's ascenders.
- Flash is the binding constraint. A 900K `display-ruler-1280x720.bmp` and 528K of unreferenced faces (an older script face, `bitmaptica`, `mister-n`, `mobitec`, `tiberian`) have both been dropped for room; `fonts/` is now 888K. Brush 20/18/16, and all four faces of the other families, are subset to Latin-1 plus common punctuation rather than the full coverage Brush's 22 carries (196K by itself). Regenerate with `otf2bdf -p SIZE -r 100 -l "32_126,160_255,8211_8230"` against the upstream variable font, into `sim/fonts/`, then run `sim/make_fonts.py`.
- Layout changes can be checked on the host (see Desktop preview below). Everything else — sync, NVM, sleep, the panel itself — can only be verified by deploying and watching the serial console.
- `wisdom.py` is kept parseable by desktop Python so the preview harness can import it. Avoid PEP 701 constructs such as nested same-type quotes inside f-strings; CircuitPython 10 accepts them but Python below 3.12 cannot parse the file at all.

- A board that has never reached NTP starts at 2000-01-01 00:00 UTC, which is 1999 in the Americas, and `mktime()` raises `OverflowError` before 2000. Local time goes through `utc_now()` for that reason.
- Strings are UTF-8 with no index, so `text[n]` walks from the start. Split a large string before indexing into it; `csv_rows()` does.
- A first sync takes about four minutes, nearly all of it writing one file per row at 0.2s each. Each row also takes a whole 1K cluster, so there is room for roughly 2000 rows beyond the current 900.

## Buttons, dates and the setup page

`docs/using.md` describes these for whoever owns the display; keep it in step.

- `build_card(button, cold)` decides what a run draws and returns None to leave the panel alone. A button is answered without syncing first.
- A history entry is `(source key, row, seed)`. `lay_out()` seeds the PRNG with it so that redrawing a card to reveal or hold it keeps its font and border. **The PRNG is therefore in a known state after any layout**; call `seed_random()` before choosing again, and use `os.urandom` for anything secret.
- One run draws many cards on USB, so everything opened for a draw has to be closed: use `show_card()`, not `CardDisplay` directly.
- `Buttons` queues presses from the background, so one made during a redraw is acted on after it; only the latest counts. It owns the button pins until `close()`, which has to come before the wake alarms are set.
- On USB the board never really sleeps, so `wait_on_usb()` watches the buttons there and the main loop goes round again. On battery each press is a wake.
- `turn_guide()` runs the how-to pages, `templates.GUIDE`, on the first cold boot and
  when `NEW` is held. The page is in `STATE.guide`, three bits of the flags byte, so
  the board sleeps while it is read; six pages at most. The first boot shows it before
  any sync, so the sync comes when it closes. Its last page links to `PROJECT_URL`.
- A failed sync waits `STATE.skip` wakes, doubling up to `MAX_SKIP`. It counts wakes because the clock may be lost.
- `Date` cells are parsed at sync into `/dates.tsv`, since reading 900 rows on each wake would be slow. `draw_from_deck()` is told to leave those rows out.
- `portal.py` serves the settings page. `handle()` is pure and tested on the host. The page is plain HTTP and carries the home Wi-Fi password, so the network must stay WPA2 with a random password, and stored passwords must never be put in the page.
- The watchdog runs only around `draw()`. Anything slow added there needs a `feed()`; anything that waits on a person belongs outside it. After one watchdog reset the run skips the network, and after two it only sleeps.
- `safemode.py` replaces CircuitPython's habit of sitting awake in safe mode after a crash or brownout with an hour or six of sleep.

## The serial console

A terminal on the USB serial port gets `settings_tui.py`, not the REPL. It edits
`settings.toml` in place — every entry in `SETTINGS` — and shows local time, next
refresh, row count, sync age and battery voltage. Use `r` rather than `s` after
changing the sheet, since the restart is what fetches it.

- **Press `q` to reach the REPL.** `code.py` then skips the draw and the deep
  sleep, because sleeping drops USB and takes the port with it.
- An idle timeout (`IDLE_TIMEOUT`, 180s) or a disconnected terminal instead
  falls through to the normal draw-and-sleep, so a board plugged in only to
  charge still does its job.
- **Attaching a terminal at any point while the board is on USB gets the
  console**, not the REPL. `code.py` reads `serial_connected` once on the way
  past, so a terminal attached after that would have missed it; `wait_on_usb()`
  keeps watching until the next refresh is due and hands over when one appears.
  This costs nothing, because `exit_and_deep_sleep_until_alarms()` does not
  really sleep while USB is connected either — it holds the connection open and
  waits for the same alarm. It is skipped entirely on battery, and skipped after
  an idle timeout, which says nobody is at the keyboard.
- **On battery the board is asleep almost always, and real deep sleep powers USB
  down — there is no port to open.** Press the D1 wake button with a terminal
  already attached, or connect during the few seconds after a scheduled refresh.
- Saving needs the microcontroller to own the filesystem, which is the normal
  state; if the host holds write access the console reports the failure rather
  than raising.

GitHub runs every `sim/test_*.py` on each push and pull request (`.github/workflows/tests.yml`).
Pushing a tag such as `v1.0.0` to the public repository also builds the zip people
install from, with `sim/release.py`, and publishes it (`release.yml`). That workflow
pins `mpy-cross` by version and checksum: change both along with `lib/`.

`sim/test_sync.py` checks the download against a fake network, and
`sim/test_cards.py` the shuffle, warnings and `Problem`, and
`sim/test_features.py` dates, hours, buttons, retries and the setup page. `sim/test_tui.py` drives the console through a fake terminal replaying scripted keys —
the only way to exercise it without deploying.

## Desktop preview

`sim/` renders the cards to a PNG on the host, so layout changes can be checked
without flashing. It imports the real `wisdom.py` and drives the real
`adafruit_display_text` and `bitmap_font` against the real fonts, stubbing
only the hardware beneath, so wrapping and anchoring match the device.

```sh
sim/.venv/bin/python sim/preview.py --longest
sim/.venv/bin/python sim/preview.py --family all --row 3
sim/.venv/bin/python sim/preview.py --audit --family all --data-dir "/Volumes/CIRCUITPY 1"
```

A card picks its font family at random, so anything that has to be repeatable
pins one with `--family NAME`, or sweeps them all with `--family all`.

`--audit` measures every row and reports any whose citation falls off the
panel, and exits non-zero if any does; run it with `--family all` after
touching anything in `Passage` or adding a family. It does not simulate
wifi, NTP, the sheet download, NVM or deep sleep. See `sim/README.md`.

## Care around the sleep path

An exception anywhere before `exit_and_deep_sleep_until_alarms()` leaves the
board awake and draining the battery, and recovery is by hand over the serial
REPL. Be conservative about edits on that path: the sync is wrapped in a
`try/except` for exactly this reason, and the `display.busy` wait is bounded so
a stuck busy pin cannot hang the board.

The draw itself is wrapped so that any remaining surprise still reaches the
alarm, rather than dropping to the REPL with the panel powered and no wake
set. It re-raises when a terminal is attached, since that means USB power and
someone watching — so a fault you can see on the console is one you can still
debug, and one you cannot see does not flatten the battery.

`settings.toml` holds WiFi credentials and is deliberately untracked; see
`settings.toml.example`.
