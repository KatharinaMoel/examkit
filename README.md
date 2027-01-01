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
  sentence behind its answer (see Quotes and public trainers below).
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
The public trainers (see Quotes and public trainers below) are deployed next to it, under `/trainers/`.

A second workflow (`.github/workflows/security.yml`) scans the git history for secrets (gitleaks) and
the workflow files for known weaknesses (zizmor). Actions are pinned to a commit hash.

`example/` is the small fixture the tests build; it is not published.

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

## Quotes and public trainers

With `"quotes": "required"` in `exam.json` every card carries a `quote`: a passage that stands word for word in its source.
`engine/build.py` compares it with the text snapshot in `sources/` (only white space may differ; whole sentences, list items
or table cells; up to three passages of the same file, joined by ` […] `) and refuses the exam when one quote is wrong, a card
has no source, or a source has no checked open licence. `sources.json` names title, address, licence, attribution and revision of each
snapshot; the page shows them under every answer. `"notice"` (required) is the line that says the trainer is unofficial.

A machine can check that a quote is verbatim, not that it proves the answer. That is checked by AI agents that did not write the card (no human expert has reviewed the cards);
the result of the last reading is in `trainers/<id>/review.json` and on the overview page.

```bash
python3 engine/snapshot.py pool.json pool/          # licensed sources -> text snapshots + sources.json
python3 engine/site.py trainers                     # build all trainers and the overview into trainers/build/
```

The trainers in `trainers/` are unofficial study aids. Their questions are our own; none comes from an exam or a question catalogue. Only the
quoted snapshots are in the repository. They are converted to plain text (markup, images and navigation removed, variables resolved), and `[…]` in a
quote marks an omission. Licences: see [trainers/LICENSES.md](trainers/LICENSES.md).

## Privacy of the public pages

The pages set no cookies and count no visitors. Fonts are inside each page, and Mermaid lies next to it, so a visit asks no
other server (files and licences: [engine/vendor/README.md](engine/vendor/README.md)). `pages/datenschutz.html` is the privacy page.
`"privacy_url"` in `exam.json` and `trainers/site.json` puts a link to it in the footer. The name and
contact details never enter the repository: `engine/privacy.py` takes them from the repository secrets `PRIVACY_NAME`,
`PRIVACY_ADDRESS`, `PRIVACY_EMAIL` and `PRIVACY_AUTHORITY`. On `main` the workflow fails while one is missing.
The same script writes a rule into every published page that lets the browser load files from this site only. It also stops when it
finds an outside address in the markup or the formula script (MathJax), because those would be missing on the page. If you publish your own copy, write your own privacy page.

## Math

Formulas are opt-in per exam: set `"math": "mathjax"` in `exam.json` (any other value is a build
error). Without the key the page is built exactly as before.

- Delimiters: `$...$` and `\(...\)` inline, `$$...$$` and `\[...\]` display. An inline `$` must not
  touch whitespace on its inner side and the closing `$` must not be followed by a digit, so
  "costs $5 and $6" stays text; `\$` is a literal dollar.
- Rendering: MathJax 3.2.2 with SVG output, one script from cdnjs
  (`https://cdnjs.cloudflare.com/ajax/libs/mathjax/3.2.2/es5/tex-svg.js`) and no stylesheet. A
  page with formulas is the only one that asks another server by itself. TeX extensions that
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
- **Boxes** start folded into a thin bar with one line of counts; a tap on the bar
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
a diagram has no rendered `<svg>` (the script failed or is missing), the run names the note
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
Quotes (2027-01-01): optional word-for-word quotes (`exam.json` `"quotes": "required"`, card `quote`, `sources.json`), checked against the source file.
Contrast and colour scheme (2026-12-01): `--edge` token for controls (WCAG 3:1), darker dark ground, switch Auto/Light/Dark,
tour pop-up with accent border and arrow.
Cards tab header (2026-12-01): one row with filter button, listen mode and "⋯"; filter and More sheets (`<dialog>`),
boxes folded into a bar, icon-only colour scheme switch. Quick filters (2026-12-01): priority 1
and mistakes as switches below the deck button, decks can be mixed, count of cards in play, "Mistakes only" ends.
