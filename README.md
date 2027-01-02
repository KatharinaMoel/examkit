# examkit

Build a flashcard trainer, a notes reader and a printable study pack for any
exam from plain JSON cards and Markdown notes. Opinionated, built for my own
certification prep (AWS), shared in case it is useful.

## Principles

- **Engine/content split**: the engine is generic and public; exam content and
  sources live in `exams/<id>/`, which never enters this repository.
- **Every card is sourced**: `build.py` refuses a card whose `src` does not
  resolve to a guide item, a note heading or a source file; source folders
  can carry trust tiers (see Source tiers below), and a card can quote the
  sentence behind its answer (see Quotes below).
- **Model knowledge is visible**: cards that rest on an LLM's memory are
  marked as such, on the card and in the build summary.
- **Explain-then-run**: the build prints each step with a one-line explanation.

## Quickstart

    python3 -m pip install --user -r requirements.txt   # python-markdown
    python3 engine/build.py example            # builds example/build/index.html
    python3 engine/build.py example --check    # validate only
    python3 engine/print.py example            # notes as PDF: example/build/print/ (needs headless Chrome)
    python3 engine/print.py example --html-only
    python3 -m pytest -q

## Demo

**Try it: <https://katharinamoel.github.io/examkit/>**

The demo exam "Cloud Basics (Demo)" in `demo/` is built by GitHub Actions (`.github/workflows/demo.yml`)
together with its print pack and published to this repository's GitHub Pages site on every push to `main`.
Its content was written for the demo. "Take the tour" (or the address ending in `#tour`) walks through the
page; steps for features that only work inside claude.ai (AI check, Claude voice, card feedback, sync)
say so. Progress there lives only in your browser.

A second workflow (`.github/workflows/security.yml`) scans the git history for secrets (gitleaks) and
the workflow files for known weaknesses (zizmor). Actions are pinned to a commit hash.

`example/` is the small fixture the tests build; it is not published.

## Make a trainer from a table

A page in `builder/` makes a trainer from a pasted table, without Python or a terminal for the person who uses it.
The unchanged engine runs in the browser with [Pyodide](https://pyodide.org/). This is a first version: it is not
published anywhere, and you start it on your own computer.

1. Put the page together. The first run downloads Pyodide 314.0.8 (6.8 MB) and compares its checksum:

       python3 builder/make.py

2. Start a local web server:

       python3 -m http.server 8011 --bind 127.0.0.1 --directory builder/build/site

3. Open <http://127.0.0.1:8011/>, press "Use the sample table", then "Make my trainer".

Verify: the page shows "Your trainer is ready" with the buttons "Open the trainer here" and "Download as a file".

- **Table:** copy the cells from a spreadsheet, so that tabs separate them. The columns are question, answer, source
  link and quote, in this order or with column names in the first row. Up to two title rows, each with only one
  filled cell, may stand above the column names; the page ignores them and names each one. Only question and answer
  are mandatory.
- **Problems** name their row, and such a row is left out: an empty question or answer, a formula, a second row with
  the same question but another answer, too few or too many cells. Row 1 is the first row of the pasted text.
- **Proof:** the source of every card is the pasted table itself (`source:pasted-table.tsv`). That says where the card
  comes from, not that it is true. So each card shows "Quote, not checked", "Link, not checked" or "No proof", and the
  page and the trainer count them. A link or quote cell without a letter or digit, such as `-`, counts as empty. A link
  counts only if the cell has nothing else in it. Nobody opens the link or compares the quote. The link is shown as text.
- **Progress** hangs on the name of the trainer and the text of each question. With the same name, a corrected table
  keeps the progress of every question that did not change; new rows and another order do not matter. A changed
  question starts as a new card. Another name starts from zero. Do not use one name for two tables. The page refuses
  the name of the sample trainer for any other table.
- **Files:** everything that the page loads is in `builder/build/site/`. The table is not sent anywhere. The finished
  trainer loads its fonts from Google Fonts, like every page that the engine builds.
- **Browsers:** tried in desktop Chrome 159 and Firefox 162. Nobody has tried Safari or a phone yet.

## Source tiers

`exam.json` may map each first-level folder of `sources/` to a trust tier:

    "source_tiers": {"exam-guide": "primary", "classroom": "official", "podcasts": "hypothesis"}

Once the key is set, a `source:<path>` src must live in a listed folder (`sources/<folder>/<file>`, no
`./`, `../` or absolute paths), and only `primary` and `official` folders can back a card. A
`hypothesis` source (podcasts, third-party courses) is refused: cite a primary/official source and
mention the origin in `ctx`. Without the key, any existing file under `sources/` is accepted. With or
without the key, a `source:` must be a file (not a directory) given as a plain relative path: `./`, `../`,
absolute paths and symlinks that point outside `sources/` are always refused. The build
summary and `build.json` (`by_tier`) count cards per tier (`guide`, `note`, and `source` when no tiers
are set).

## Math

Formulas are opt-in per exam: set `"math": "mathjax"` in `exam.json` (any other value is a build
error). Without the key the page is built exactly as before.

- Delimiters: `$...$` and `\(...\)` inline, `$$...$$` and `\[...\]` display. An inline `$` must not
  touch whitespace on its inner side and the closing `$` must not be followed by a digit, so
  "costs $5 and $6" stays text; `\$` is a literal dollar.
- Rendering: MathJax 3.2.2 with SVG output, one script from cdnjs
  (`https://cdnjs.cloudflare.com/ajax/libs/mathjax/3.2.2/es5/tex-svg.js`) and no stylesheet, so the
  page still loads scripts only from cdnjs and stylesheets only from Google Fonts. TeX extensions that
  MathJax autoloads come from the same cdnjs folder. Offline, the TeX source stays visible.
- Where: card front and back (question, answer, quote, context, conflict, source), the AI verdict, the history,
  the Notes tab (navigation and text), the Coverage tab and the Plan tab. A changed region is typeset
  again after every re-render; a hidden tab is typeset when it is shown (`engine/template/math.html`).
- Notes: before Markdown runs, every formula outside code is swapped for a placeholder and put back
  afterwards, HTML-escaped and wrapped in `<span class="math">`, so `_`, `*`, `\\` and `|` (also in
  table cells) reach MathJax unchanged. Code spans and fenced blocks are never formulas.
- A formula wider than the screen scrolls inside its own text block (shaded right edge); the page never gets wider.
- Read aloud: `window.examkitSayMath` in `engine/template/math.html` turns TeX into English or German words
  (`$\sigma^\vee\cap\mathbb Z^2$` → "sigma dual intersected with Z squared"). It knows the common commands; an
  unknown one is spoken by its name. It is a reading aid, not a TeX engine.
- Print pack: pages with formulas load MathJax and typeset inside Chrome's page time
  (`--budget-ms`); afterwards every `<span class="math">` must hold MathJax output, otherwise the run
  names the note and exits 1 (like the Mermaid check).

## Origins

Optional: say where a card's content comes from (covered in the lecture, needed in an exercise, extra
reading), independent of its priority `p`. `exam.json` lists the allowed values in order, like `decks`:

    "origins": {"vl": "Vorlesung", "uebung": "Übung", "literatur": "Literatur", "voraussetzung": "Voraussetzung"}

A card may then carry `origin` (one of these keys) and `origin_detail` (short free text):

    {"id": "...", "origin": "uebung", "origin_detail": "hw01 1.1", ...}

- Validation: keys are lowercase letters, digits, `-` or `_`; labels are non-empty strings. A card's
  `origin` must be a listed key, `origin_detail` a non-empty string next to an `origin`. A card with
  `origin` in an exam without `origins` is a build error.
- Build summary and `build.json`: cards per origin (`by_origin`, config order, non-zero only) and
  without origin (`no_origin`). The Coverage tab shows the per-origin card counts inside each item.
- Page: the card front shows the label and `origin_detail` as a small badge; a chip row ("Any origin",
  one chip per used origin, "no origin" when some cards have none) filters the cards like the deck chips
  (single choice). The choice is kept locally as `ui.origin` next to `ui.deck` in the existing state;
  older states without it load as "Any origin", and the reset box names the active origin filter.
- Without `origins` the page is built exactly as before: the origin code (`engine/template/origin.html`
  and the `/*ORIGIN_...*/` hooks in the template) and the `origin_*` UI strings are left out.

## Quotes

Optional: show the sentence of the source behind an answer. `exam.json` names the quoted source:

    "quotes": {"label": "Example Docs by Example Inc.", "folder": "docs", "licence": "CC BY 4.0",
               "licence_url": "https://creativecommons.org/licenses/by/4.0/",
               "version": "abc1234", "checked": "2027-01-01", "required": true}

A card may then carry `quote` and `quote_url` (an `https://` link to the passage) next to a `source:` src:

    {"id": "...", "src": "source:docs/branches.md", "quote": "A branch is a parallel version of a repository.",
     "quote_url": "https://example.org/branches", ...}

- Validation: the quote must stand word for word in the source file, inside one paragraph, list item, table row,
  heading or code block, and have at least 4 words. The source is read as a reader sees it (Markdown links, emphasis, code marks,
  escapes, comments and line breaks do not count); the quote is compared exactly as the page shows it, so write it
  without markup. Letter case and punctuation count, and it must not start or end inside a word or number.
- `label` (work and author) and `licence` are mandatory, the other keys optional. The page shows them for every
  quote, so all quoted files must come from this one source; `folder` enforces that (`sources/<folder>/`).
  `required: true` makes a card without `quote` or `quote_url` a build error. Use it for licences such as CC BY that
  ask for a link.
- Page: the solution shows the quote with link, licence, version and the date of your copy of the source (`checked`,
  written by hand in `exam.json`), and says that it is an excerpt without formatting.
- Build summary and `build.json` (`quotes`) count the cards with and without a quote.
- **Limit:** the build shows that the words exist in your copy of the source. It cannot tell if they support the
  answer or if the quote stops before an important "only if …", and it does not open the link. Text hidden in
  HTML attributes of the source is not recognised as hidden. Let someone who did not write the cards read them.

## Guided tour

`exam.json` may list tour steps; the page then gets a "Take the tour" button in the title row:

    "tour": [{"selector": "#ans", "title": "Answer first", "text": "Type before you look."},
             {"selector": ".grade", "before": "#flip", "title": "Grade yourself", "text": "..."},
             {"selector": "#coverage-out", "tab": "coverage", "title": "Coverage", "text": "...", "needs_claude": false}]

- `selector` (CSS) is the element the step points at; `tab` (`cards`, `coverage`, `notes`, `plan`) opens a tab
  first; `before` is clicked first when the target is not visible yet (e.g. `#flip` to show the grading buttons);
  `needs_claude: true` adds the badge "Only inside claude.ai". Unknown keys are build errors.
- A step whose target is missing is skipped. Esc closes the tour, the arrow keys step through it. It never
  starts by itself, except when the address ends in `#tour`.
- Without `tour` the page is built exactly as before: `engine/template/tour.html` and the `tour_*` UI
  strings are left out.

## Colour scheme

The title row has a switch Auto | Light | Dark (three icons, named in `aria-label` and `title`). Auto follows the device (or the theme the claude.ai
viewer sets on the page); Light and Dark override it. The choice is kept per page and device under
`<storage_key>-theme` and applied by a small script in `<head>` before the first paint; Mermaid diagrams
are drawn again in the new colours. Control borders use their own token `--edge`, so chips, buttons and
fields keep at least 3:1 against the page in both schemes; `tests/test_theme.py` recomputes the WCAG
contrast of the tokens.

## Cards tab header

Two rows above the card: the deck button, listen mode and a "⋯" button; below them the two quick filters.

- **Deck button** (`#filterbtn`) names the chosen decks ("All decks", "Security" or a mix like "Concepts,
  Security") and the origin. A tap opens the sheet (`#filtersheet`, a `<dialog>`) with the deck chips and the
  origin chips. Tap several deck chips to mix them; "All" clears the mix, and picking every deck is the same as all.
  One deck is stored as before (`ui.deck`); a mix goes into the new field `ui.decks` next to `deck: "alle"`, so an
  older page shows all decks rather than none.
- **Quick filters** (`#qfilters`): "Priority 1 only" and "Mistakes only" as switches (`aria-pressed`), one tap
  away; "Mistakes only" turns red while on. While any filter is on, the row says how many cards are in play
  ("13 of 21 cards") and × clears every filter. "Mistakes only" has an end: a card got wrong leaves it once it
  is back in box "almost", i.e. answered right after the mistake (computed from the stored fields); when none
  is left, the card area says so and offers to turn the filter off.
- **Listen mode** (`#listenbar`) shows only its play button until it runs; then the bar takes its own row with
  pause, answer by voice (`role="switch"`) and the thinking pause (select, 5/10/20 s).
- **⋯** opens the More sheet (`#moresheet`): history, save and load progress, reading voice, help (the former
  footer texts) and, set apart in red, reset.
- **Boxes** fold into a thin bar with one line of counts after the first grade of a session; a tap on the bar
  opens them for the rest of the session (memory only, nothing stored).

The ids of all moved controls stayed the same; only their parent changed. Sheets use `showModal()`, so focus
stays inside, Esc and a tap on the backdrop close them, and focus returns to the button that opened them.

## Mnemonics

A card may carry `memo`, a short memory aid (an image or a play on the name) shown on the back of the
card under its own label ("Mnemonic (memory aid, not a source)"). It needs no source because it adds no
fact: the answer and context stay the sourced part, and the memo only hooks onto them. It must be a
non-empty string.

## Progress file

"Save progress" writes a JSON file with every grade, the history and the plan ticks; "Load progress"
merges such a file into the current state (per card the newer grade wins). Card ids are permanent:
every real build records all ids ever built in `card-ids.json` next to `exam.json` (keep it with
the cards; `--check` never writes it), and `build.py` refuses a build when an id from that file or
from the previous `build.json` is gone unless `retired.json` names it with a reason. An id that was
never published (say a draft built once locally) may be removed from `card-ids.json` by hand; the
cost is that the retired check no longer knows that id, so it can come back with other content.

## Print pack

`engine/print.py` writes one HTML page and PDF per note plus `00-complete` into `build/print/`.
Images a note references by a relative path (inside the notes directory) are copied to
`build/print/assets/<slug>/` (file names carry a short hash of the source path); a missing or
outside image is a warning. After printing, every page with a Mermaid diagram is loaded again: if
a diagram has no rendered `<svg>` (mermaid.js did not load, e.g. offline), the run names the note
and exits 1. `--html-only` skips Chrome and this check.
Chrome runs with a temporary profile and is killed with all its processes on a timeout.

## Status

Session 1 (2026-10-07): validator, build, template with config placeholders.
Session 2a (2026-10-07): coverage tab (cards and notes per guide item, red/yellow/green),
notes tab (Markdown + Mermaid), UI language files `de`/`en`, hardening.
Session 2b (2026-10-07): progress export/import, retired.json, browser smoke test, print pack, GitHub Pages demo.
Math (2026-10-23): optional MathJax formulas (`exam.json` `math`), protected in notes, checked in the print pack.
Origins (2026-10-23): optional card origin (`exam.json` `origins`, card `origin`/`origin_detail`): badge, filter, counts.
Demo tour (2026-12-01): public demo `demo/` ("Cloud Basics (Demo)", 21 cards, 3 notes, plan with print-pack download)
and an optional guided tour (`exam.json` `tour`).
Quotes (2027-01-01): optional word-for-word quotes (`exam.json` `quotes`, card `quote`/`quote_url`), checked against the source file.
Contrast and colour scheme (2026-12-01): `--edge` token for controls (WCAG 3:1), darker dark ground, switch Auto/Light/Dark,
tour pop-up with accent border and arrow.
Cards tab header (2026-12-01): one row with filter button, listen mode and "⋯"; filter and More sheets (`<dialog>`),
boxes fold into a bar after the first grade, icon-only colour scheme switch. Quick filters (2026-12-01): priority 1
and mistakes as switches below the deck button, decks can be mixed, count of cards in play, "Mistakes only" ends.
Table to trainer (2027-01-01): page in `builder/` that runs the engine in the browser; first step, not published.
