"""Turn a pasted table into a finished trainer page.

The page builder/index.html lets people without Python or a terminal make a trainer. It runs this module
and the unchanged engine in the browser with Pyodide (Python compiled to WebAssembly), so there is only
one engine and the tests can call the same code directly.

How it works: read_table() turns the text into cards and names every row with a problem. exam_files() fills
the fields that engine/validate.py requires, write_exam() writes them as an exam folder, and make_trainer()
builds that folder with engine/build.py.

Every card needs a source that exists. Here the source is the pasted table itself, stored as a file of the
exam. That says where the card comes from, not that it is true. So each card also shows in words what the
table gives as proof (link, quote or nothing) and that nobody has checked it.
"""
import contextlib
import hashlib
import io
import json
import pathlib
import re
import sys
import tempfile
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from engine import build  # noqa: E402

TEXTS = json.loads((HERE / "texts.json").read_text(encoding="utf-8"))
SOURCE_FILE = "pasted-table.tsv"
COLUMNS = ("question", "answer", "link", "quote")   # the order that counts when the table has no column names
COLUMN_NAMES = {
    "question": {"question", "questions", "q", "front", "term", "frage", "fragen", "vorderseite", "begriff"},
    "answer": {"answer", "answers", "a", "back", "definition", "antwort", "antworten", "rückseite"},
    "link": {"link", "links", "url", "source", "source link", "source url", "quelle", "quellen", "quellenlink"},
    "quote": {"quote", "quotes", "citation", "zitat", "zitate"},
}
ROWS_ABOVE_HEADER = 2
PROOFS = ("quote", "link", "none")
# A cell in quote marks, as spreadsheets copy a cell with a line break. Without a tab inside, a single
# stray quote mark cannot swallow the cells behind it.
QUOTED_CELL = re.compile(r'"((?:[^"\t]|"")*)"(?=[\t\n]|\Z)')
FORMULA = re.compile(r"=[\w(+\-\"'$@{]")   # "= 5" and "=> then" are normal text
WEB_LINK = re.compile(r"https?://\S+", re.I)


def split_table(text):
    """Rows of cells from tab-separated text, as spreadsheets and web tables put it on the clipboard."""
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    rows, row, at = [], [], 0
    while True:
        quoted = QUOTED_CELL.match(text, at)
        # Quote marks around plain text, such as "Welcome", belong to the text.
        if quoted and ("\n" in quoted.group(1) or '""' in quoted.group(1)):
            cell, at = quoted.group(1).replace('""', '"'), quoted.end()
        else:
            end = re.compile(r"[\t\n]|\Z").search(text, at).start()
            cell, at = text[at:end], end
        row.append(cell.strip())
        if at == len(text):
            return rows + [row]
        if text[at] == "\n":
            rows.append(row)
            row = []
        at += 1


def _same(text):
    """What makes two questions the same: all letters, but not the kind of white space or Unicode form."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _column(name):
    name = _same(name).casefold().rstrip(":")
    return next((column for column, names in COLUMN_NAMES.items() if name in names), None)


def _find_header(filled):
    """Index in ``filled`` of the row with the column names, or None. Other rows, such as a title, may stand above it."""
    for i, (_, cells) in enumerate(filled[:ROWS_ABOVE_HEADER + 1]):
        if {"question", "answer"} <= {_column(name) for name in cells}:
            # A row above with several cells can be a card. If no row follows, the names are most likely a card
            # too, such as "front" and "back" in a list of words.
            only_titles = all(sum(map(bool, above)) == 1 for _, above in filled[:i])
            return i if only_titles or i + 1 < len(filled) else None
    return None


def read_table(text, language="en"):
    """Cards, problems and notes of a pasted table.

    A problem keeps its row out of the trainer, or the whole table if no row can be read. A note is only
    information. Rows are counted as in the pasted table: the first one is row 1, also if it has the column
    names, and a cell with line breaks is still one row.
    """
    texts = TEXTS[language]
    cards, problems, notes = [], [], []

    def add(items, code, row=None, **values):
        items.append({"row": row, "code": code, "text": texts[code].format(row=row, **values)})

    def result():
        return {"text": text, "cards": cards, "problems": problems, "notes": notes,
                "counts": {proof: sum(c["proof"] == proof for c in cards) for proof in PROOFS}}

    rows = [(n, cells) for n, cells in enumerate(split_table(text), 1)]
    while rows and not any(rows[-1][1]):
        rows.pop()
    filled = [(n, cells) for n, cells in rows if any(cells)]
    if not filled:
        add(problems, "nothing_pasted")
        return result()
    if not any("\t" in line for line in text.strip("\r\n").splitlines()):
        add(problems, "one_column")
        return result()

    start = filled[0][0]
    place = dict(zip(COLUMNS, range(len(COLUMNS))))
    header = _find_header(filled)
    if header is not None:
        first, head = filled[header]
        for n, cells in filled[:header]:
            add(notes, "title_ignored", n, title=" ".join(filter(None, cells)), names=first)
        found = [_column(name) for name in head]
        for column in COLUMNS:
            if found.count(column) > 1:
                add(problems, "column_twice", first, column=texts[column])
                return result()
        place = {column: found.index(column) for column in COLUMNS if column in found}
        filled = filled[header + 1:]
        for i in range(max(len(cells) for _, cells in [(first, head), *filled])):
            name = head[i] if i < len(head) else ""
            if i not in place.values() and (name or any(len(cells) > i and cells[i] for _, cells in filled)):
                add(notes, "column_ignored", first, name=name or i + 1)
        if not filled:
            add(problems, "only_header")
            return result()
    else:
        # One known name alone is most likely a header. Two equal ones are a vocabulary row ("Antwort", "answer"),
        # and a single letter can be a word.
        known = [(column, name) for name in filled[0][1]
                 if (column := _column(name)) in ("question", "answer") and len(name) > 1]
        if len(known) == 1:
            [(column, name)] = known
            add(problems, "column_missing", start, found=name,
                missing=texts["answer" if column == "question" else "question"])
            return result()

    seen = {}
    for n, cells in filled:
        cell = {column: cells[i] if i < len(cells) else "" for column, i in place.items()}
        for column in ("link", "quote"):
            if not any(map(str.isalnum, cell.get(column, ""))):
                cell[column] = ""   # people write "-" or "?" when they have no source
        problems_before = len(problems)
        if len(cells) == 1:
            add(problems, "one_cell", n)
            continue
        if header is None and any(cells[len(COLUMNS):]):
            add(problems, "too_many_cells", n)
        for column in place:
            if FORMULA.match(cell[column]):
                add(problems, "formula", n, column=texts[column])
        for column in ("question", "answer"):
            if not cell[column]:
                add(problems, f"{column}_empty", n)
        if len(problems) > problems_before:
            continue
        question = _same(cell["question"])
        if question in seen:
            other_row, other_answer = seen[question]
            if other_answer == _same(cell["answer"]):
                add(notes, "double_same", n, first=other_row)
            else:
                add(problems, "double_other", n, first=other_row)
            continue
        seen[question] = n, _same(cell["answer"])
        link, quote = cell["link"], cell["quote"]
        is_link = bool(WEB_LINK.fullmatch(link))
        if link and not is_link:
            add(notes, "no_link", n, cell=link)
        cards.append({"row": n, "q": cell["question"], "a": cell["answer"], "link": link, "quote": quote,
                      "proof": "quote" if quote else "link" if is_link else "none"})
    empty = len([1 for n, cells in rows if n > start and not any(cells)])
    if empty:
        add(notes, "empty_rows", count=empty)
    return result()


def _proof_text(card, texts):
    """What the back of the card says about its proof."""
    lines = []
    if card["quote"]:
        lines.append(texts["card_quote"].format(quote=card["quote"]))
    if card["proof"] == "none":
        lines.append(texts["card_none_words" if card["link"] else "card_none"])
    if WEB_LINK.fullmatch(card["link"]):
        lines.append(texts["card_link"].format(link=card["link"]))
    elif card["link"]:
        lines.append(texts["card_source_words"].format(source=card["link"]))
    return "\n".join(lines)


def exam_files(name, table, language):
    """The exam folder for a table, as {path: content}.

    Saved progress hangs on the storage key and the card ids. The key comes from the name of the trainer and
    an id from the question, so a corrected table with the same name keeps the progress of every question that
    did not change. An id from the row number would move progress to another card when a row is added.
    """
    texts, name = TEXTS[language], _same(name)
    if not name:
        raise ValueError(texts["name_missing"])
    if not table["cards"]:
        raise ValueError(texts["no_cards"])
    exam_id = f"table-{_hash(name.casefold())}"
    cards = [{"id": f"q-{_hash(_same(c['q']))}", "deck": "table", "q": c["q"], "a": c["a"],
              "key": [c["a"]],   # the table names no key terms
              "src": f"source:{SOURCE_FILE}",
              "p": 2,   # the table has no priorities; 1 and 3 would show a label on the card
              "ctx": _proof_text(c, texts), "ctx_src": "source", "origin": c["proof"]} for c in table["cards"]]
    return {
        "exam.json": {
            "id": exam_id, "title": name, "storage_key": f"examkit-{exam_id}-v1", "languages": ["de", "en"],
            "ui_language": language, "decks": {"table": texts["deck"]}, "notes_dir": "notes",
            "origins": {proof: texts[f"proof_{proof}"] for proof in PROOFS},
            "grading_prompt": texts["grading_prompt"]},
        "coverage.json": {"domains": [], "services": [], "concepts": []},
        "cards/table.json": cards,
        f"sources/{SOURCE_FILE}": table["text"],
    }


def write_exam(folder, files):
    """Write the files of exam_files() into a folder that engine/build.py can build."""
    for path, content in files.items():
        target = pathlib.Path(folder) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, indent=1) + "\n"
        target.write_text(content, encoding="utf-8", newline="")


def make_trainer(name, text, language):
    """The finished trainer as one HTML page."""
    files = exam_files(name, read_table(text, language), language)
    log, argv = io.StringIO(), sys.argv
    # A new folder for each call: the engine refuses an exam if cards of its last build are missing.
    with tempfile.TemporaryDirectory() as folder:
        write_exam(folder, files)
        sys.argv = ["build.py", folder]
        try:
            with contextlib.redirect_stderr(log), contextlib.redirect_stdout(log):
                build.main()
        except SystemExit as e:
            raise RuntimeError(f"the engine refused the exam:\n{log.getvalue()}") from e
        finally:
            sys.argv = argv
        return (pathlib.Path(folder) / "build" / "index.html").read_text(encoding="utf-8")


def handle_request(request):
    """Answer one request of the page (builder/worker.mjs), JSON in and JSON out.

    "problem" is something that the person can correct. Every other exception is a mistake in the code.
    """
    r = json.loads(request)
    if r["do"] == "check":
        reply = read_table(r["text"], r["language"])
    else:
        try:
            reply = {"html": make_trainer(r["name"], r["text"], r["language"])}
        except ValueError as e:
            reply = {"problem": str(e)}
    return json.dumps(reply, ensure_ascii=False)
