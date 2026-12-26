# Card templates

The first row of a sheet tab holds its column names, and those choose the
template its rows are drawn on. There is nothing else to set: add a tab with one
of the sets of columns below, then list it in `SHEETS` in `settings.toml`.

```toml
SHEETS = "Wisdom Passages:80, Quotes:15, Riddles:5"
```

| Template | Required columns | Optional columns |
|---|---|---|
| [Passage](#passage) | `Text`, `Passage` | `Version` |
| [Cipher](#cipher) | `Message`, `Signature` | |
| [Quote](#quote) | `Quote`, `Author` | `Source` |
| [Definition](#definition) | `Word`, `Definition` | `Type`, `Example` |
| [Question](#question) | `Question`, `Answer` | |
| [List](#list) | `Title`, `Items` | |
| [Article](#article) | `Title`, `Text` | `Source` |
| [Number](#number) | `Number`, `Label` | `Detail` |
| [Record](#record) | any two or more others | |

- Any template can also have a `Date` column, which keeps a row for one day. See
  [Using the display](using.md#rows-for-particular-days).
- Capitals and column order do not matter, and extra columns are ignored.
- If a tab suits more than one template, the one highest in the table wins.
- Empty cells are left out and the card closes up around them.
- Long text steps down through four sizes, and is cut short with `...` if it
  still does not fit.
- Every template shows today's date at the top right.
- The border and font are picked at random for each card. The pictures all use
  the same ones so the layouts can be compared.
- Format number and date columns as plain text (Format > Number > Plain text).
  Google guesses a type for each column and can blank cells that do not match.
- The fonts cover Western European letters and common punctuation. Other
  scripts and emoji are not drawn.

## Passage

A passage with its citation, under a greeting for the time of day and the date.

- Required: `Text`, `Passage`
- Optional: `Version`, shown in brackets after the citation

![Passage template](templates/passage.png)

## Cipher

A secret message in a Pigpen cipher, with a readable signature. The cipher face
has letters only, so leave out punctuation and numbers.

- Required: `Message`, `Signature`

![Cipher template](templates/cipher.png)

## Quote

A quotation and who said it. Quotation marks are added if there are none.

- Required: `Quote`, `Author`
- Optional: `Source`, shown after the author

![Quote template](templates/quote.png)

## Definition

A word of the day, or a term and its meaning.

- Required: `Word`, `Definition`
- Optional: `Type`, such as noun; `Example`, a sentence using it

![Definition template](templates/definition.png)

## Question

Riddles, trivia and flash cards. The card first shows "Press the button next
to reset for the answer" beneath the rule. This is how it looks once the button is pressed:

- Required: `Question`, `Answer`

![Question template](templates/question.png)

## List

Recipes, packing lists and steps. Separate the items with semicolons.

- Required: `Title`, `Items`

![List template](templates/list.png)

## Article

A title and a paragraph, for facts, notes and tips.

- Required: `Title`, `Text`
- Optional: `Source`

![Article template](templates/article.png)

## Number

One big figure and what it counts.

- Required: `Number`, `Label`
- Optional: `Detail`

![Number template](templates/number.png)

## Record

Any other table. The first column is the title, and each remaining column is
listed with its name. A column called `Date` is not shown, so call it something
else if it is there to be read.

- Required: at least two named columns that do not match a template above

![Record template](templates/record.png)

## Adding a template

Write a class in `templates.py` with `columns`, `optional` and `blocks()`, and
add it to `TEMPLATES`. Then add a row to `SAMPLES` in `sim/preview.py`, a section
here, and draw its picture:

```sh
sim/.venv/bin/python sim/preview.py --templates
sim/.venv/bin/python sim/test_templates.py
```
