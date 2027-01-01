#!/usr/bin/env python3
"""Build one exam: validate cards, embed data into the template, write build/.

Usage: python3 engine/build.py <exam_dir> [--check]
Diagnostics go to stderr, the output path to stdout. Exit 1 on validation errors.
"""
import argparse
import datetime
import html as html_mod
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from engine import assets  # noqa: E402
from engine import validate as v  # noqa: E402
from engine import coverage as cov_mod  # noqa: E402
from engine import notes as notes_mod  # noqa: E402
from engine import suggest_lang  # noqa: E402
from engine import quotes as quotes_mod  # noqa: E402

TEMPLATE = HERE / "template" / "index.html"
MATH_SNIPPET = HERE / "template" / "math.html"
ORIGIN_SNIPPET = HERE / "template" / "origin.html"
TOUR_SNIPPET = HERE / "template" / "tour.html"
QUOTES_SNIPPET = HERE / "template" / "quotes.html"
UI_DIR = HERE / "template"
EMPTY_PLAN = {"stand": "", "links_alle": None, "tage": []}
# Origin hooks (exam.json "origins"): small code pieces at fixed spots of the page script; each one is
# empty without origins, so such a page is built exactly as before. The logic lives in origin.html.
ORIGIN_HOOKS = {
    "ORIGIN_FILTER": " && examkitOrigin.ok(c)",
    "ORIGIN_BADGE": "${examkitOrigin.badge(c)}",
    "ORIGIN_SAVE": ",origin:examkitOrigin.sel()",
    "ORIGIN_CLICK": "if(examkitOrigin.click(e)){ saveLocal(); ui.fachSeen = new Set(); ui.cur = null; next(); return; }",
    "ORIGIN_RESET": " + examkitOrigin.where()",
    "ORIGIN_COV": "${examkitOrigin.cov(t)}",
}
ORIGIN_UI_PREFIX = "origin_"   # UI strings only the origin snippet uses; left out of pages without origins
QUOTE_UI_PREFIX = "quote_"     # UI strings only the quotes snippet uses; left out of pages without quotes
QUOTE_HOOK = "${examkitQuotes.html(c, guessLang(c.quote))}"   # in solutionHTML; empty without exam.quotes
TOUR_UI_PREFIX = "tour_"       # UI strings only the tour snippet uses; left out of pages without a tour
TOUR_TABS = ("cards", "coverage", "notes", "plan")
TOUR_STEP_KEYS = {"selector", "tab", "before", "title", "text", "needs_claude"}
# Tour hook in the page script (empty without a tour): turns a revealed card back to its question side,
# so tour steps on the question side still find their targets after a step revealed the answer.
TOUR_HOOK = "\nwindow.examkitFront = ()=>{ if(ui.cur && ui.revealed){ ui.revealed = false; ui.verdict = null; render(); } };"
PLACEHOLDERS = ("TITLE", "FONTS", "CONFIG", "CARDS", "PLAN", "BUILD", "COVERAGE", "NOTES", "UI", "MATH", "ORIGIN", "TOUR", "THEME_KEY",
                "TOUR_HOOK", "QUOTES", "QUOTE_HTML", *ORIGIN_HOOKS)
PLACEHOLDER_RE = re.compile(r"/\*(" + "|".join(PLACEHOLDERS) + r")\*/")


def say(msg):
    print(msg, file=sys.stderr)


def jdump(obj):
    # "</" would end the <script> block early, "<!--" would switch the parser into script-escaped mode
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")


def git_head(path):
    try:
        return subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


def notes_head(notes_dir):
    try:
        top = subprocess.run(["git", "-C", str(notes_dir), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None
    return None if pathlib.Path(top).resolve() == HERE.parent.resolve() else git_head(notes_dir)


def ui_languages():
    return sorted(p.name[3:-5] for p in UI_DIR.glob("ui.*.json"))


def check_exam(exam):
    """Schema check for exam.json; returns a list of error strings."""
    errors = []
    for key in ("id", "title", "storage_key", "grading_prompt", "notes_dir", "ui_language"):
        if not isinstance(exam.get(key), str) or not exam.get(key):
            errors.append(f"exam.{key}: missing or not a non-empty string")
    decks = exam.get("decks")
    if not isinstance(decks, dict) or not decks:
        errors.append("exam.decks: missing or not a non-empty object")
    elif "alle" in decks:
        errors.append("exam.decks: key 'alle' is reserved")
    if not isinstance(exam.get("languages"), list):
        errors.append("exam.languages: missing or not a list")
    lang = exam.get("ui_language")
    if isinstance(lang, str) and lang and lang not in ui_languages():
        errors.append(f"exam.ui_language: '{lang}' has no {UI_DIR.name}/ui.{lang}.json (available: {', '.join(ui_languages())})")
    tts = exam.get("tts")
    if tts is not None and (not isinstance(tts, dict)
                            or not all(isinstance(k, str) and isinstance(val, str) for k, val in tts.items())):
        errors.append('exam.tts: must be an object mapping language code to BCP-47 tag, e.g. {"de": "de-DE"}')
    say_as = exam.get("say_as")   # read-aloud rewrites per language, e.g. {"de": {"IAM": "I A M"}}; the screen keeps the text
    if say_as is not None and (not isinstance(say_as, dict) or not all(
            isinstance(k, str) and isinstance(m, dict) and all(isinstance(w, str) and w and isinstance(s, str) for w, s in m.items())
            for k, m in say_as.items())):
        errors.append('exam.say_as: must map a language code to {written: spoken}, e.g. {"de": {"IAM": "I A M"}}')
    native = exam.get("say_native")   # acronyms that keep the German voice instead of the English one
    if native is not None and (not isinstance(native, list) or not all(isinstance(w, str) and w for w in native)):
        errors.append('exam.say_native: must be a list of acronyms, e.g. ["VPN", "KI"]')
    if "math" in exam and exam["math"] not in notes_mod.MATH_MODES:
        errors.append(f'exam.math: must be one of {", ".join(map(repr, notes_mod.MATH_MODES))} or absent (got {exam["math"]!r})')
    if "tour" in exam:
        errors += check_tour(exam["tour"])
    if "report_url" in exam and not (isinstance(exam["report_url"], str) and quotes_mod.HTTPS_RE.fullmatch(exam["report_url"]) and "?" not in exam["report_url"]):
        errors.append('exam.report_url: must be an https:// address without ?, which takes ?title= and &body=, e.g. "https://github.com/<owner>/<repo>/issues/new"')
    if "privacy_url" in exam and not (isinstance(exam["privacy_url"], str) and quotes_mod.HTTPS_RE.fullmatch(exam["privacy_url"])):
        errors.append("exam.privacy_url: must be an https:// address")
    return errors


def check_tour(tour):
    """exam.tour: a non-empty list of steps {selector, title, text, tab?, before?, needs_claude?}."""
    example = '[{"selector": "#flip", "title": "Show the answer", "text": "..."}]'
    if not isinstance(tour, list) or not tour:
        return [f"exam.tour: must be a non-empty list of steps, e.g. {example}"]
    errors = []
    for i, s in enumerate(tour, 1):
        where = f"exam.tour step {i}"
        if not isinstance(s, dict):
            errors.append(f"{where}: must be an object, e.g. {example}")
            continue
        unknown = sorted(set(s) - TOUR_STEP_KEYS)
        if unknown:
            errors.append(f"{where}: unknown key(s) {', '.join(unknown)} (allowed: {', '.join(sorted(TOUR_STEP_KEYS))})")
        for k in ("selector", "title", "text"):
            if not isinstance(s.get(k), str) or not s.get(k).strip():
                errors.append(f"{where}: '{k}' must be a non-empty string")
        if "before" in s and (not isinstance(s["before"], str) or not s["before"].strip()):
            errors.append(f"{where}: 'before' must be a non-empty CSS selector of an element to click first")
        if "tab" in s and s["tab"] not in TOUR_TABS:
            errors.append(f"{where}: 'tab' must be one of {', '.join(TOUR_TABS)} (got {s['tab']!r})")
        if "needs_claude" in s and not isinstance(s["needs_claude"], bool):
            errors.append(f"{where}: 'needs_claude' must be true or false")
    return errors


LEDGER = "card-ids.json"


def load_ledger(exam_dir):
    """Ids of every card ever built successfully, from <exam_dir>/card-ids.json. Returns (ids, errors).

    The ledger sits next to exam.json (not in build/), so it travels with the cards and the
    retired-id check also works on a fresh clone. A missing file is an empty ledger.
    """
    f = exam_dir / LEDGER
    if not f.exists():
        return set(), []
    repair = (f"repair {f} by hand: it must be a JSON list of card id strings, e.g. [\"id-a\", \"id-b\"] "
              "(the next real build adds the current ids again)")
    try:
        ids = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return set(), [f"{LEDGER}: not valid JSON ({e}); {repair}"]
    if not isinstance(ids, list):
        return set(), [f"{LEDGER}: not a list; {repair}"]
    bad = [i for i in ids if not isinstance(i, str)]
    if bad:
        return set(), [f"{LEDGER}: {len(bad)} entries are not strings ({', '.join(map(repr, bad[:5]))}); {repair}"]
    return set(ids), []


def write_ledger(exam_dir, previous_manifest, ids):
    """Add `ids` (and the previous build's ids) to card-ids.json, atomically: temp file, then os.replace."""
    ledger, _ = load_ledger(exam_dir)
    f = exam_dir / LEDGER
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(sorted(known_ids(ledger, previous_manifest) | set(ids)), ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    os.replace(tmp, f)


def known_ids(ledger, previous_manifest):
    """Union of the ledger and the previous build's ids; non-string entries are dropped."""
    previous = previous_manifest.get("ids") if isinstance(previous_manifest, dict) else None
    return set(ledger) | {i for i in (previous if isinstance(previous, list) else []) if isinstance(i, str)}


def check_retired(exam_dir, cards, previous_manifest):
    """Card ids are permanent: a known id that is gone must be listed in retired.json.

    Known ids are those in card-ids.json (see load_ledger) and in the previous build.json.
    retired.json is {"<card id>": "<reason>"}. Returns a list of error strings.
    """
    ledger, ledger_errors = load_ledger(exam_dir)
    if ledger_errors:
        return ledger_errors
    retired_file = exam_dir / "retired.json"
    retired = {}
    if retired_file.exists():
        try:
            retired = json.loads(retired_file.read_text(encoding="utf-8"))
        except ValueError as e:
            return [f"retired.json: not valid JSON ({e})"]
        if not isinstance(retired, dict) or not all(isinstance(k, str) and isinstance(r, str) and r.strip() for k, r in retired.items()):
            return ['retired.json: must be an object {"<card id>": "<reason>"} with non-empty reasons']
    live = {c["id"] for c in cards if isinstance(c.get("id"), str)}
    errors = [f"retired.json: {rid} is listed as retired but a live card still uses it" for rid in sorted(live & set(retired))]
    missing = sorted(known_ids(ledger, previous_manifest) - live - set(retired))
    if missing:
        errors.append(f"card ids missing since an earlier build ({LEDGER} or the previous build.json; "
                      "restore them or list them in retired.json): " + ", ".join(missing))
    return errors


TIER_ORDER = ("primary", "official", "guide", "note", "source")


def tier_counts(cards, source_tiers):
    """Cards per trust bucket (primary/official by source tier, guide, note, source without tiers); non-zero only."""
    counts = {}
    for c in cards:
        t = v.source_tier(c["src"], source_tiers)
        counts[t] = counts.get(t, 0) + 1
    return {t: counts[t] for t in sorted(counts, key=lambda t: (TIER_ORDER.index(t) if t in TIER_ORDER else len(TIER_ORDER), t))}


def render(template, values):
    """Substitute every placeholder in one pass, so placeholder text inside data stays untouched."""
    for name in PLACEHOLDERS:
        n = template.count(f"/*{name}*/")
        if n != 1:
            raise SystemExit(f"template: placeholder /*{name}*/ found {n} times")
    return PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


def origin_values(exam):
    """Placeholder values for the origin snippet and hooks: filled with exam.origins, all "" without."""
    on = bool(exam.get("origins"))
    values = {name: code if on else "" for name, code in ORIGIN_HOOKS.items()}
    values["ORIGIN"] = ORIGIN_SNIPPET.read_text(encoding="utf-8") if on else ""
    return values


def page_ui(ui, exam):
    """UI strings embedded in the page; origin_*, tour_* and quote_* only with exam.origins, exam.tour and exam.quotes."""
    drop = tuple(p for p, on in ((ORIGIN_UI_PREFIX, exam.get("origins")), (TOUR_UI_PREFIX, exam.get("tour")),
                                 (QUOTE_UI_PREFIX, exam.get("quotes"))) if not on)
    return {k: val for k, val in ui.items() if not (drop and k.startswith(drop))}


def tour_block(exam):
    """The guided tour for the page when exam.json lists "tour" steps, else "" (page unchanged)."""
    return TOUR_SNIPPET.read_text(encoding="utf-8") if exam.get("tour") else ""


def origin_counts(cards, origins):
    """(cards per origin key in config order, non-zero only; cards without origin)."""
    by = {k: sum(c.get("origin") == k for c in cards) for k in origins}
    return {k: n for k, n in by.items() if n}, sum("origin" not in c for c in cards)


def math_block(exam):
    """The MathJax loader for the page when exam.json sets "math": "mathjax", else "" (page unchanged)."""
    if exam.get("math") not in notes_mod.MATH_MODES:
        return ""
    return (MATH_SNIPPET.read_text(encoding="utf-8")
            .replace("__MATHJAX_URL__", notes_mod.MATHJAX_URL).replace("__MATHJAX_TEX__", notes_mod.MATHJAX_TEX))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exam_dir", type=pathlib.Path)
    ap.add_argument("--check", action="store_true", help="validate only, write nothing")
    a = ap.parse_args()
    ex = a.exam_dir.resolve()

    say(f"1. read config        exam.json, coverage.json, cards/*.json from {ex}")
    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    coverage = json.loads((ex / "coverage.json").read_text(encoding="utf-8"))
    cards = v.load_cards(ex / "cards")
    exam_errors = check_exam(exam)
    notes_dir = pathlib.Path(exam.get("notes_dir") or "notes").expanduser()
    if not notes_dir.is_absolute():
        notes_dir = ex / notes_dir
    sources_dir = ex / "sources"
    plan_file = ex / "plan.json"
    plan = json.loads(plan_file.read_text(encoding="utf-8")) if plan_file.exists() else EMPTY_PLAN

    previous_file = ex / "build" / "build.json"
    previous = {}
    if previous_file.exists():
        try:
            previous = json.loads(previous_file.read_text(encoding="utf-8"))
        except ValueError:
            say("   note: previous build.json unreadable, id check skipped")

    say(f"2. validate           {len(cards)} cards: fields, decks, priorities, languages, resolvable src, source tiers, quotes; ids against card-ids.json, the previous build and retired.json")
    errors = exam_errors + v.validate(cards, exam, coverage, notes_dir, sources_dir) + check_retired(ex, cards, previous)
    quoted = "quotes" in exam
    if quoted:
        say("   quotes             every quote word for word against sources/, licence and link from sources.json")
        errors += quotes_mod.check(cards, exam, ex)
    say(f"3. notes + coverage   render notes from {notes_dir}; count cards and notes per guide item")
    notes, note_errors = notes_mod.load_notes(notes_dir, exam)
    report, cov_errors = cov_mod.compute(coverage, cards, notes_dir, exam.get("origins") if isinstance(exam.get("origins"), dict) else None,
                                         quoted=quoted)
    errors += note_errors + cov_errors
    if errors:
        say("\n".join(errors))
        say(f"{len(errors)} error(s). Nothing written.")
        sys.exit(1)

    ui = json.loads((UI_DIR / f"ui.{exam['ui_language']}.json").read_text(encoding="utf-8"))
    for c in cards:
        c.pop("_file", None)
    cards.sort(key=lambda c: c["p"])
    model_cards = sum(c.get("ctx_src") == "model" for c in cards)
    by_deck = {}
    for c in cards:
        by_deck[c["deck"]] = by_deck.get(c["deck"], 0) + 1
    say(f"   ok: {len(cards)} cards, decks {by_deck}, model-knowledge cards: {model_cards}")
    by_tier = tier_counts(cards, exam.get("source_tiers"))
    say("   source tiers: " + ", ".join(f"{t} {n}" for t, n in by_tier.items()))
    origins = exam.get("origins")
    if origins:
        by_origin, no_origin = origin_counts(cards, origins)
        say("   origins: " + ", ".join([f"{origins[k]} ({k}) {n}" for k, n in by_origin.items()]
                                       + [f"without origin {no_origin}"]))
    for line in cov_mod.summary_lines(report):
        say(line)
    speech = suggest_lang.hints(cards, exam.get("languages"))
    if speech:
        say(f"   note: {len(speech)} card(s) may be read in the wrong language (question and solution disagree);"
            f" list: python3 engine/suggest_lang.py {ex}")
    if a.check:
        say("4. --check: done, nothing written")
        return

    manifest = {
        "exam_id": exam["id"], "exam_code": exam.get("exam_code"),
        "built_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        # notes_head: HEAD of whatever repo contains notes_dir - for a notes dir inside examkit
        # (e.g. example/notes) that would be examkit's own HEAD, so it is reported as None.
        "repo_head": git_head(HERE.parent), "notes_head": notes_head(notes_dir),
        "cards": len(cards), "ids": sorted(c["id"] for c in cards), "by_deck": by_deck, "model_cards": model_cards,
        "by_tier": by_tier,
        "by_priority": {p: sum(c["p"] == p for c in cards) for p in (1, 2, 3)},
        "coverage": report["summary"],
    }
    if origins:
        manifest["by_origin"], manifest["no_origin"] = by_origin, no_origin
    page_exam = exam
    if quoted:
        page_exam = {**exam, "sources": quotes_mod.cited(cards, ex)}
        by_license = {}
        for c in cards:
            lic = page_exam["sources"][c["src"].removeprefix("source:")]["license"]
            by_license[lic] = by_license.get(lic, 0) + 1
            c["quote"] = quotes_mod.shown(c["quote"], (sources_dir / c["src"].removeprefix("source:")).read_text(encoding="utf-8"))
        manifest["quotes"], manifest["quoted_sources"], manifest["by_license"] = len(cards), len(page_exam["sources"]), by_license
    say("4. render             embed config, UI strings, cards, plan, coverage, notes and manifest into template"
        + ("; MathJax loader for formulas (exam.math)" if math_block(exam) else "")
        + ("; origin badge and filter (exam.origins)" if origins else "")
        + (f"; guided tour with {len(exam['tour'])} steps (exam.tour)" if exam.get("tour") else ""))
    html = render(TEMPLATE.read_text(encoding="utf-8"), {
        "TITLE": html_mod.escape(f"{exam['title']} · {ui['title_suffix']}"),
        "CONFIG": jdump(page_exam), "CARDS": jdump(cards), "PLAN": jdump(plan),
        "BUILD": jdump(manifest), "FONTS": assets.font_css(),
        "COVERAGE": jdump(report), "NOTES": jdump(notes), "UI": jdump(page_ui(ui, exam)), "MATH": math_block(exam),
        "TOUR": tour_block(exam), "THEME_KEY": jdump(exam["storage_key"]), "TOUR_HOOK": TOUR_HOOK if exam.get("tour") else "",
        "QUOTES": QUOTES_SNIPPET.read_text(encoding="utf-8") if quoted else "", "QUOTE_HTML": QUOTE_HOOK if quoted else "",
        **origin_values(exam)})

    out = ex / "build"
    say(f"5. write              {out/'index.html'} ({len(html)//1024} KB), build.json; {LEDGER} keeps every id ever built")
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    if any('class="mermaid"' in i["html"] for g in notes for i in g["items"]):
        assets.copy_mermaid(out)   # next to the page, loaded when the notes tab opens
    else:
        (out / assets.MERMAID).unlink(missing_ok=True)   # left from an earlier build
    assets.write_licences(out)
    (out / "build.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    write_ledger(ex, previous, manifest["ids"])
    print(out / "index.html")


if __name__ == "__main__":
    main()
