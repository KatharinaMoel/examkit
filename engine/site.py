#!/usr/bin/env python3
"""Build all public trainers and one overview page.

Usage: python3 engine/site.py <trainers_dir> [--embed] [--owner FILE]
  <trainers_dir>/site.json lists the exams in order: {"title": "...", "exams": ["kcna", ...]}
  --embed       the overview opens a trainer in a frame instead of following a link (claude.ai artifact)
  --owner FILE  HTML block for the owner above the list (private preview only)

Every exam is built with engine/build.py, so a wrong quote stops the site. The result is
<trainers_dir>/build/index.html plus build/<exam>/index.html. An optional <exam>/review.json
({"date", "sample", "supported", "planted", "found"}) is the result of the independent check:
in "supported" of "sample" cards the quote proves the answer; "found" of "planted" cards falsified on purpose were noticed.
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys
from html import escape

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from engine.build import jdump, say  # noqa: E402
from engine import assets, quotes  # noqa: E402
from engine.validate import load_cards  # noqa: E402

REVIEW_KEYS = ("sample", "supported", "planted", "found")


def review(ex):
    f = ex / "review.json"
    if not f.is_file():
        return None
    r = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(r.get("date"), str) or not all(type(r.get(k)) is int for k in REVIEW_KEYS) or r["supported"] > r["sample"]:
        raise SystemExit(f"{f}: needs date and the whole numbers {', '.join(REVIEW_KEYS)} (supported at most sample)")
    return r


def sample(ex, exam, cards):
    """One card for the overview: a core card with a short quote, the same one in every build."""
    fit = [c for c in cards if c["p"] == 1 and len(c["quote"]) <= 220 and len(c["a"]) <= 200 and quotes.GAP not in c["quote"]]
    if not fit:
        return None
    c = min(fit, key=lambda c: (abs(len(c["quote"]) - 130), c["id"]))
    return {"exam": exam["title"], "lang": exam["languages"][0], **{k: c[k] for k in ("q", "a", "quote")},
            "source": quotes.cited([c], ex)[c["src"].removeprefix("source:")]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trainers", type=pathlib.Path)
    ap.add_argument("--embed", action="store_true")
    ap.add_argument("--owner", type=pathlib.Path)
    a = ap.parse_args()
    root, out = a.trainers.resolve(), a.trainers.resolve() / "build"
    site = json.loads((root / "site.json").read_text(encoding="utf-8"))
    if "build" in site["exams"]:
        raise SystemExit("site.json: 'build' is the output folder, not an exam")
    unlisted = sorted({p.name for p in root.iterdir() if p.is_dir()} - {*site["exams"], "build"})
    if unlisted:
        raise SystemExit(f"{root.name}/: not listed in site.json: {', '.join(unlisted)} (nothing checks them; keep drafts in exams/)")
    shutil.rmtree(out, ignore_errors=True)   # a trainer that is no longer listed must not stay
    out.mkdir()
    exams, samples, licenses = [], [], set()
    for eid in site["exams"]:
        ex = root / eid
        say(f"== {eid}: build and check every quote")
        r = subprocess.run([sys.executable, str(HERE / "build.py"), str(ex)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(r.stderr)
        exam, m = (json.loads((ex / f).read_text(encoding="utf-8")) for f in ("exam.json", "build/build.json"))
        cards = load_cards(ex / "cards")
        unused = sorted({f.relative_to(ex / "sources").as_posix() for f in (ex / "sources").rglob("*") if f.is_file()} - set(quotes.cited(cards, ex)))
        if unused:
            raise SystemExit(f"{eid}/sources: no card quotes {', '.join(unused[:5])} ({len(unused)} files); only quoted texts may be public")
        (out / eid).mkdir(exist_ok=True)
        if exam.get("math"):
            raise SystemExit(f"{eid}/exam.json: math loads MathJax from another server; a public trainer must not")
        for name in ("index.html", assets.LICENCES, assets.MERMAID):
            if (ex / "build" / name).is_file():
                shutil.copyfile(ex / "build" / name, out / eid / name)
        t = m["coverage"]["tasks"]
        exams.append({"id": eid, "title": exam["title"], "description": exam.get("description", ""), "description_de": exam.get("description_de", ""),
                      "lang": exam["languages"][0], "storage_key": exam["storage_key"], "cards": m["cards"], "topics": t["total"],
                      "covered": t["green"], "review": review(ex)})
        samples.append(sample(ex, exam, cards))
        licenses |= set(m["by_license"])
        say(f"   {m['cards']} cards, {t['green']} of {t['total']} topics, {m['quoted_sources']} sources")
    if "privacy_url" in site and not quotes.HTTPS_RE.fullmatch(str(site["privacy_url"])):
        raise SystemExit("site.json: privacy_url must be an https:// address")
    data = {"embed": a.embed, "privacy_url": site.get("privacy_url", ""), "exams": exams, "samples": [s for s in samples if s], "licenses": sorted(licenses)}
    html = (HERE / "template" / "site.html").read_text(encoding="utf-8")
    owner = a.owner.read_text(encoding="utf-8") if a.owner else ""
    for name, value in (("TITLE", escape(site["title"])), ("OWNER", owner), ("FONTS", assets.font_css(assets.ATKINSON)), ("DATA", jdump(data))):
        assert html.count(f"/*{name}*/") == 1, name
        html = html.replace(f"/*{name}*/", value)
    (out / "index.html").write_text(html, encoding="utf-8")
    assets.write_licences(out)
    say(f"{len(exams)} exam(s), {sum(e['cards'] for e in exams)} cards")
    print(out / "index.html")


if __name__ == "__main__":
    main()
