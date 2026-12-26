# Using the display

## The date

Every card has today's date at the top right. The display wakes at midnight to
change it and keeps the same card; new cards still come at your `REFRESH_HOURS`.
The date is left out until the clock has been set over Wi-Fi.

## Buttons

In order, the controls are the power switch, Reset, Keep, Back and Forward.

| Button | Press | Hold for five seconds |
|---|---|---|
| Forward, farthest from reset | A new card, or if you have gone back, the next one towards the newest | Opens the [guide](#the-guide) |
| Back, in the middle | The previous card; press again to go further back, through the last eight cards | |
| Keep, next to reset | Shows the answer to a question. On any other card, or once the answer is showing, holds the card in place | Opens the settings page |

A held card says "Held" at the bottom left. It stays for a day, changing at the
first scheduled refresh after that, or until any button is pressed. Pressing the
button next to reset again lets it go without changing it. Its greeting and date
still keep up with the day.

The panel takes a few seconds to redraw, and a press made
meanwhile takes effect when it finishes. If you press several times during one
redraw, only the last counts. Reset is
not needed in normal use; it restarts the display and downloads the sheet again.

The power switch cuts the battery off. The panel keeps showing its last card,
because it only needs power to change.

## The guide

The display explains itself the first time it starts, and whenever you hold
Forward for five seconds. Forward and Back turn the pages, and Keep, or Forward
on the last page, closes it and brings back the card that was showing. If you
leave it open, the next new card replaces it.

![Page 1](guide1.png)
![Page 2](guide2.png)
![Page 3](guide3.png)
![Page 4](guide4.png)
![Page 5](guide5.png)

## Settings from a phone

Hold the button next to reset for five seconds. A board with no Wi-Fi network set opens
this by itself, after the guide the first time.

![Setup screen](setup.png)

Scan the code to join the display's own network, and the settings page should
open. If it does not, go to the address shown. Choose your Wi-Fi network, enter
its password, and save. The display restarts and downloads its cards, which can
take a few minutes the first time.

The password for the display's network changes each time and is only shown on the
panel. The page closes after ten minutes without use, or when the button farthest
from reset is pressed.

## Rows for particular days

Add a `Date` column to any tab, whatever its template. A row with a date is kept
for that day and shown from midnight, at every refresh on it. Rows with an empty date come up on
any other day as usual.

| Date | Shown |
|---|---|
| `12-25` or `12/25` | every year, month first |
| `2027-03-14` or `3/14/2027` | that day only |

- Format the column as plain text first (Format > Number > Plain text), or
  Google Sheets may turn `12-25` into a date in the current year only.
- If several rows share a day they take turns. Pressing the button for a new card shows
  something other than the day's card.
- Dated rows ignore weights and hours, but a tab with a weight of 0 stays off.
- New dates are picked up at the weekly sync. Reset the board to sync at once.

## Tabs for part of the day

In `SHEETS`, add hours after a tab's weight:

```toml
SHEETS = "Wisdom Passages:10, Riddles:5@17-21, Bedtime:5@21-6"
```

`17-21` means from 17:00 until just before 21:00, local time, and `21-6` crosses
midnight. What counts is when the card is drawn, so the hours need to include one
of your `REFRESH_HOURS`. If no tab is open, all of them are used.

## Notes at the bottom of a card

| Note | Meaning |
|---|---|
| Battery symbol | Below 3.5 V; charge it soon |
| Held | The card is staying put |
| Could not join Wi-Fi | Check the network, or change it from a phone |
| Could not reach the sheet | Joined Wi-Fi, but the download failed |
| No rows in "Tab" | That tab is misspelled, empty, or has unsuitable headings |
| Clock not set, Not synced yet | It has not reached the internet since losing power |
| Last synced N days ago | More than two weeks |

After a failed sync the display keeps showing the cards it has, and waits longer
between tries each time to save the battery, up to about a week. A reset tries
again at once.
