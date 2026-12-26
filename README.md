# Wisdom Display

An e-ink card that shows something worth reading from a Google Sheet: a proverb,
a quotation, a word of the day, a riddle. It changes four times a day and sleeps
in between, so it runs on a battery.

![A passage card](docs/templates/passage.png)

- **Any sheet.** Each tab's column headings choose its layout. There are
  [nine templates](docs/templates.md).
- **Weights and hours.** Mix several tabs, and keep some for certain hours.
- **Dated rows** for birthdays and holidays.
- **Three buttons** to go forward, back, or hold a card. See
  [using the display](docs/using.md).
- **Setup from a phone** by QR code.
- **A built-in guide** on first start, or when Forward is held.

## Hardware

- Seeed XIAO ESP32-S3 on Seeed's EE04 e-paper board
- 7.5 inch 800x480 black and white panel with a UC8179 controller
- A lithium battery

This is what comes in the TRMNL 7.5" DIY kit. Other boards will need the pins in
`wisdom.py` changed.

## Install

Download the zip from the
[latest release](https://github.com/Soyokaze-42/wisdom-display/releases/latest)
and follow `INSTALL.txt` inside it. In short: install
[CircuitPython](https://circuitpython.org/board/seeed_xiao_esp32_s3_sense/) 10.x
for the XIAO ESP32-S3 Sense, copy the files to its drive, press Reset, and set the
Wi-Fi and time zone from your phone.

It starts with the
[example sheet](https://docs.google.com/spreadsheets/d/1CHYAH7-oLvA7nURuIe3Qu4G9JAj_ZnEuounN6fw0hLM/edit),
which has a tab for every template. To show your own words, open the example,
choose File > Make a copy, and edit the copy. Share it so that anyone with the
link can view it, and put its link in `SHEET_ID`. Anyone with the link can read
every tab, so keep private things out of it. A tab's headings choose its
[template](docs/templates.md).

After that the board owns its own drive, and the computer sees it as read only.
Hold the two buttons farthest from reset while pressing reset to change files
again. The first download takes about four minutes for 900 rows.

### From the source

Copy `settings.toml.example` to `settings.toml` and put in your Wi-Fi details and
time zone. Then copy everything to the `CIRCUITPY` drive except `sim`, `docs`,
`README.md`, `LICENSE`, `THIRD_PARTY.md`, `CLAUDE.md`, `.github` and
`settings.toml.example`. Copy `boot.py` last.

To wake about a second faster, compile the program first and copy what is in
`build` instead: `sim/build.py` says how.

## Development

`sim/` draws the cards on a computer and holds the tests. See
[its README](sim/README.md). GitHub runs the tests on every push and pull request.
`CLAUDE.md` describes how it all works.

## Licence

The code is under the [MIT licence](LICENSE). The fonts and libraries have their
own: see [THIRD_PARTY.md](THIRD_PARTY.md).
