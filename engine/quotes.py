"""Verbatim quotes: every card carries a sentence from an openly licensed source, checked word for word.

Opt-in per exam: ``exam.json`` ``"quotes": "required"`` plus ``"notice"`` (who the page is not affiliated
with) and a ``sources.json`` next to it that describes every quoted file:

    {"kubernetes/pods.txt": {"title": "Pods", "url": "https://...", "license": "CC BY 4.0",
                             "license_url": "https://...", "attribution": "The Kubernetes Authors",
                             "revision": "kubernetes/website@03dcb4c7f68c"}}

A card then needs ``quote``: one passage, or several from the same source joined by `` […] `` in the order of
the source. Only white space may differ from the source. Each passage starts and ends at the border of a
sentence, a line, a list item or a table cell, so that a cut cannot turn its meaning around. The check finds
wrong words; whether the quote supports the answer stays a question for a reader.
"""
import json
import pathlib
import re
import unicodedata

MODES = ("required",)
GAP = "[…]"
UNRESOLVED = "\u27e6?\u27e7"   # see engine/snapshot.py: text that could not be resolved
META = ("title", "url", "license", "license_url", "attribution", "revision")
# Licences that allow republishing with attribution. Anything else is refused until someone has checked it.
LICENSES = ("CC BY 4.0", "Apache-2.0", "MIT",
            "US government work, public domain (17 U.S.C. § 105)", "Amtliches Werk, gemeinfrei (§ 5 Abs. 1 UrhG)")
MIN_PART, MAX_QUOTE, MAX_SAME_QUOTE, MAX_PARTS = 12, 700, 3, 3
# a token that may precede a passage inside its line: bullet, number, letter in brackets, heading mark, table bar
LEAD_RE = re.compile(r"^(?:[-•▪ο|]|#{1,6}|\(?[0-9]{1,3}[a-z]?[.)]|\(?[a-z]{1,4}[.)]|\([0-9ivxA-Z]{1,5}\))$")
END_RE = re.compile(r"[.!?:;][\"'”’»“)\]]*$")


def words(text):
    """[(word, starts a line, ends a line)] of a text in NFC."""
    out = []
    for line in unicodedata.normalize("NFC", text).splitlines():
        ws = line.split()
        out += [(w, i == 0, i == len(ws) - 1) for i, w in enumerate(ws)]
    return out


def parts(quote):
    return [" ".join(unicodedata.normalize("NFC", p).split()) for p in quote.split(GAP)]


def _starts(ws, i):
    while True:
        if ws[i][1] or ws[i][0] == "|" or ws[i - 1][0] == "|" or END_RE.search(ws[i - 1][0]):
            return True
        if not LEAD_RE.match(ws[i - 1][0]):
            return False
        i -= 1


def _ends(ws, j):
    return ws[j][2] or ws[j][0] == "|" or bool(END_RE.search(ws[j][0])) or ws[j + 1][0] == "|"


def find(ws, part, start=0):
    """(index of the first word, None) of a passage at or after ``start``, or (None, reason)."""
    want = part.split()
    found = False
    for i in range(start, len(ws) - len(want) + 1):
        if ws[i][0] == want[0] and all(ws[i + k][0] == w for k, w in enumerate(want)):
            found = True
            if _starts(ws, i) and _ends(ws, i + len(want) - 1):
                return i, None
    return None, ("starts or ends in the middle of a sentence" if found else "is not in the source word for word")


def check_quote(quote, text):
    """Error string or None for one quote against the full text of its source."""
    if not isinstance(quote, str) or not quote.strip():
        return "quote missing (a sentence from the source, word for word)"
    if len(quote) > MAX_QUOTE:
        return f"quote has {len(quote)} characters, at most {MAX_QUOTE}"
    if UNRESOLVED in quote:
        return "quote holds text the snapshot could not resolve"
    ps = parts(quote)
    if len(ps) > MAX_PARTS:
        return f"quote has {len(ps)} passages, at most {MAX_PARTS}"
    ws, pos = words(text), 0
    for p in ps:
        if len(p) < MIN_PART:
            return f"quote passage '{p}' is shorter than {MIN_PART} characters"
        i, why = find(ws, p, pos)
        if why:
            return f"quote passage '{p[:80]}' {why}" + (f" after the passage before it" if pos else "")
        pos = i + len(p.split())
    return None


def load_manifest(exam_dir):
    """(manifest, errors) from <exam_dir>/sources.json."""
    f = pathlib.Path(exam_dir) / "sources.json"
    if not f.is_file():
        return {}, ["sources.json: missing (exam.quotes needs title, url, license and attribution of every quoted file)"]
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return {}, [f"sources.json: not valid JSON ({e})"]
    if not isinstance(m, dict):
        return {}, ["sources.json: must be an object {\"<folder>/<file>\": {...}}"]
    errors = []
    for path, s in m.items():
        if not isinstance(s, dict):
            errors.append(f"sources.json {path}: must be an object")
            continue
        for k in META:
            if not isinstance(s.get(k), str) or not s[k].strip():
                errors.append(f"sources.json {path}: {k} missing")
        for k in ("url", "license_url"):
            if isinstance(s.get(k), str) and not s[k].startswith("https://"):
                errors.append(f"sources.json {path}: {k} must start with https://")
        if s.get("license") not in LICENSES:
            errors.append(f"sources.json {path}: license '{s.get('license')}' is not on the list of checked licences {LICENSES}")
    return m, errors


def check(cards, exam, exam_dir):
    """All quote errors of an exam with exam.quotes."""
    if exam.get("quotes") not in MODES:
        return [f"exam.quotes: must be one of {', '.join(MODES)} or absent"]
    manifest, errors = load_manifest(exam_dir)
    if not isinstance(exam.get("notice"), str) or not exam["notice"].strip():
        errors.append("exam.notice: missing (say that the page is unofficial and with whom it is not affiliated)")
    texts, questions, quotes = {}, {}, {}
    for c in cards:
        if not isinstance(c, dict) or "_raw" in c:
            continue
        label = f"{c.get('id')} ({c.get('_file', '?')})"
        src = c.get("src") if isinstance(c.get("src"), str) else ""
        path = src.removeprefix("source:")
        if c.get("ctx_src") == "model":
            errors.append(f"{label}: ctx_src 'model' is not allowed with exam.quotes")
        if not c.get("covers"):
            errors.append(f"{label}: covers missing (name the topic of the exam description)")
        if not src.startswith("source:"):
            errors.append(f"{label}: src must be source:<path> with exam.quotes")
            continue
        if path not in manifest:
            errors.append(f"{label}: source '{path}' is not described in sources.json")
        if path not in texts:
            f = pathlib.Path(exam_dir) / "sources" / path
            texts[path] = f.read_text(encoding="utf-8") if f.is_file() else None
        if texts[path] is not None:   # a missing file is reported by validate.resolve_src
            msg = check_quote(c.get("quote"), texts[path])
            if msg:
                errors.append(f"{label}: {msg} [{path}]")
        q = re.sub(r"\W+", " ", str(c.get("q"))).strip().lower()
        if q in questions:
            errors.append(f"{label}: same question as {questions[q]}")
        questions.setdefault(q, c.get("id"))
        quotes.setdefault((path, " ".join(str(c.get("quote")).split())), []).append(c.get("id"))
    for ids in quotes.values():
        if len(ids) > MAX_SAME_QUOTE:
            errors.append(f"the same quote backs {len(ids)} cards, at most {MAX_SAME_QUOTE}: {', '.join(map(str, ids))}")
    return errors


def cited(cards, exam_dir):
    """Manifest entries of the files the cards quote, for the page."""
    manifest, _ = load_manifest(exam_dir)
    return {p: manifest[p] for p in sorted({c["src"].removeprefix("source:") for c in cards})}
