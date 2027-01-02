"""Verbatim quotes: every card carries a sentence from an openly licensed source, checked word for word.

Opt-in per exam: ``exam.json`` ``"quotes": "required"`` plus ``"notice"`` (who the page is not affiliated
with) and a ``sources.json`` next to it that describes every quoted file:

    {"kubernetes/pods.txt": {"title": "Pods", "url": "https://...", "license": "CC BY 4.0",
                             "license_url": "https://...", "attribution": "The Kubernetes Authors",
                             "revision": "kubernetes/website@03dcb4c7f68c"}}

A card then needs ``quote``: one passage, or several from the same source joined by `` […] `` in the order of
the source. Only white space may differ from the source; the page breaks the lines where the source does, so two list items never look
like one sentence. Each passage starts and ends at the border of a
sentence, a line, a list item or a table cell, which stops many cuts that would change the meaning, not all (see review_notes). The check finds
wrong words, not weak evidence: whether the quote supports the answer stays a question for a reader.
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
MIN_WORDS = 4   # a shorter quote is found almost anywhere; allowed only when it is a whole line (Art. 31 GG) or table cell of the source
HTTPS_RE = re.compile(r"https://(?:(?![<>\"'])[!-~])+")
# a token that may precede a passage inside its line: bullet, number, letter in brackets, heading mark, table bar
LEAD_RE = re.compile(r"^(?:[-•▪ο|]|#{1,6}|\(?[0-9]{1,3}[a-z]?[.)]|\(?[a-z]{1,4}[.)]|\([0-9ivxA-Z]{1,5}\))$")
END_RE = re.compile(r"[.!?][\"'”’»“)\]]*$")
# a dot that ends an abbreviation or a German ordinal ("31. Dezember") is not the end of a sentence
ABBR_RE = re.compile(r"^[(\[\"'„“]*(?:e\.g|i\.e|vs|cf|approx|Sec|Secs|No|Nos|Fig|para|Abs|Nr|Nrn|Art|Artt|Satz|Buchst|Abschn|Kap|Anl|bzw|ca|ggf|sog|vgl|inkl|evtl|z\.B|d\.h|u\.a|o\.ä|(?-i:z|d|u|o)|§+)\.$", re.I)
MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember Jahrhundert Lebensjahr".split()
# what must not stand before "label:" or right after ";": there the cut could turn the meaning around
TURN_RE = re.compile(r"\b(?:false|wrong|incorrect|untrue|myth|not|never|no|except|unless|but|however|provided|only|falsch|nicht|kein\w*|nur|aber|jedoch|sofern|sei denn)\b", re.I)
# words that open an exception; skipped by […] they need a second look (review_notes)
EXCEPT_RE = re.compile(r"(?:^|[.!?;:]\s+|\n)((?:However|Except|Unless|But|Exception|Dies gilt nicht|Das gilt nicht|Satz \d+ gilt nicht|Abweichend|Ausgenommen|Es sei denn|Jedoch)\b[^.\n]{0,160})")


def words(text):
    """[(word, starts a line, ends a line)] of a text in NFC."""
    out = []
    for line in unicodedata.normalize("NFC", text).splitlines():
        ws = line.split()
        out += [(w, i == 0, i == len(ws) - 1) for i, w in enumerate(ws)]
    return out


def parts(quote):
    return [" ".join(unicodedata.normalize("NFC", p).split()) for p in quote.split(GAP)]


def _sentence_end(ws, i):
    """True when word i closes a sentence and is not an abbreviation or a date inside one."""
    w = ws[i][0]
    if not END_RE.search(w) or ABBR_RE.match(w):
        return False
    if ws[i][2] or not w.endswith("."):
        return True
    nxt = ws[i + 1][0]
    return not ((nxt[:1].islower() and len(w) <= 5 and not w[:-1].isupper()) or (re.fullmatch(r"\d{1,2}\.", w) and nxt.strip(".,;") in MONTHS))


def _label(ws, i):
    """True when word i ends a short label ("Shared storage:") without a word from TURN_RE, or ends with ";"."""
    w = ws[i][0]
    if w.endswith(";"):
        return True
    if not w.endswith(":"):
        return False
    k = i
    while k > 0 and not ws[k][1] and not _sentence_end(ws, k - 1):
        k -= 1
    return i - k < 14 and not TURN_RE.search(" ".join(x[0] for x in ws[k:i + 1]))


def _starts(ws, i):
    while True:
        if ws[i][1] or ws[i][0] == "|" or ws[i - 1][0] == "|" or _sentence_end(ws, i - 1) or _label(ws, i - 1):
            return True
        if not LEAD_RE.match(ws[i - 1][0]):
            return False
        i -= 1


def _ends(ws, j):
    if ws[j][2] or ws[j][0] == "|" or ws[j + 1][0] == "|" or _sentence_end(ws, j):
        return True
    return ws[j][0].endswith(":") or (ws[j][0].endswith(";") and not TURN_RE.search(" ".join(x[0] for x in ws[j + 1:j + 7])))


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
        if len(quote.split()) < MIN_WORDS and not (
                (ws[i][1] or ws[i - 1][0] == "|") and (ws[pos - 1][2] or ws[pos][0] == "|")):
            return f"quote must have at least {MIN_WORDS} words, unless it is a whole line or table cell of the source"
    return None


def shown(quote, text):
    """The checked quote with the line breaks of its source, as the page shows it."""
    ws, pos, out = words(text), 0, []
    for p in parts(quote):
        i, _ = find(ws, p, pos)
        pos = i + len(p.split())
        out.append(ws[i][0] + "".join(("\n" if first else " ") + w for w, first, _ in ws[i + 1:pos]))
    return f" {GAP} ".join(out)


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
            if isinstance(s.get(k), str) and not HTTPS_RE.fullmatch(s[k]):
                errors.append(f"sources.json {path}: {k} must start with https:// and hold no space, quote mark or bracket < >")
        if s.get("license") not in LICENSES:
            errors.append(f"sources.json {path}: license '{s.get('license')}' is not on the list of checked licences {LICENSES}")
    return m, errors


def check(cards, exam, exam_dir):
    """All quote errors of an exam with exam.quotes."""
    if exam.get("quotes") not in MODES:
        hint = " (the object with label and licence was replaced: describe each quoted file in sources.json)" if isinstance(exam.get("quotes"), dict) else ""
        return [f"exam.quotes: must be one of {', '.join(MODES)} or absent{hint}"]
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
        if "quote_url" in c:
            errors.append(f"{label}: quote_url is not used, the link comes from sources.json")
        if path not in manifest:
            errors.append(f"{label}: source '{path}' is not described in sources.json")
        if path not in texts:
            root = (pathlib.Path(exam_dir) / "sources").resolve()
            f, texts[path] = (root / path).resolve(), None
            if f.is_relative_to(root) and f.is_file():   # anything else is reported by validate.resolve_src
                try:
                    texts[path] = f.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError) as e:
                    errors.append(f"{label}: quote cannot be checked, '{path}' cannot be read as UTF-8 text ({type(e).__name__})")
        if texts[path] is not None:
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


def review_notes(cards, exam_dir):
    """Quotes that are verbatim but deserve a second reader: [(card id, reason)].

    A program cannot tell whether a cut misleads. It can point at the cuts where that happens most."""
    out = []
    for c in cards:
        if not isinstance(c.get("quote"), str) or not str(c.get("src")).startswith("source:"):
            continue
        f = pathlib.Path(exam_dir) / "sources" / c["src"].removeprefix("source:")
        if not f.is_file():
            continue
        text, pos, last = unicodedata.normalize("NFC", f.read_text(encoding="utf-8")), 0, None
        for p in parts(c["quote"]):
            m = re.compile(r"\s+".join(map(re.escape, p.split()))).search(text, pos)
            if not m:
                break
            if last is not None:
                skipped = text[last:m.start()]
                if re.search(r"^#{1,6} ", skipped, re.M):
                    out.append((c["id"], "[…] crosses a heading"))
                x = EXCEPT_RE.search("\n" + skipped.lstrip())
                if x:
                    out.append((c["id"], f"[…] skips: {x.group(1)}"))
            pos = last = m.end()
        else:
            x = EXCEPT_RE.match("\n" + text[pos:].lstrip()) if pos else None
            if x:
                out.append((c["id"], f"goes on with: {x.group(1)}"))
    return out


def cited(cards, exam_dir):
    """Manifest entries of the files the cards quote, for the page."""
    manifest, _ = load_manifest(exam_dir)
    return {p: manifest[p] for p in sorted({c["src"].removeprefix("source:") for c in cards})}


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from engine.validate import load_cards
    print("list quotes whose cut deserves a second reader (a hint, not an error)")
    for d in sys.argv[1:]:
        cs = load_cards(pathlib.Path(d) / "cards")
        for cid, why in review_notes(cs, d):
            print(f"{d}: {cid}: {why}")
