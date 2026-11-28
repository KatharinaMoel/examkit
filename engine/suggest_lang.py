#!/usr/bin/env python3
"""Reading-language hints: cards whose spoken language the page would have to guess badly.

The page reads a card in one language, guessed from question and solution together (German if either has a
German word, see DEWORT in engine/template/index.html), unless the card sets `lang`; the solution can override
it with `a_lang`. A guess goes wrong when one side carries no German word but the other does: a list of English
terms under a German question is read with the German voice. This script lists those cards with a suggestion
and writes nothing; whoever feeds the cards decides and sets the field.

Usage: python3 engine/suggest_lang.py <exam_dir>
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from engine import validate as v  # noqa: E402

# Same word list as DEWORT in the page template; keep both in step.
DEWORT = re.compile(r"[äöüß]|\b(der|die|das|und|ist|nicht|mit|ein|eine|wird|oder|bei|im|zu|kein|nur|statt)\b", re.I)


def hints(cards, languages):
    """[(card id, suggestion, solution start)] for cards without lang/a_lang whose sides disagree.

    Only for exams that allow both German and English; anything else has nothing to guess."""
    langs = set(languages or [])
    if not {"de", "en"} <= langs:
        return []
    out = []
    for c in cards:
        if "lang" in c or "a_lang" in c:
            continue
        q_de, a_de = bool(DEWORT.search(str(c.get("q", "")))), bool(DEWORT.search(str(c.get("a", ""))))
        if q_de and not a_de:
            out.append((c.get("id", "?"), "a_lang: en (solution has no German word)", str(c.get("a", ""))))
        elif a_de and not q_de:
            out.append((c.get("id", "?"), "check: question has no German word but is read in German", str(c.get("a", ""))))
    return out


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    ex = pathlib.Path(argv[1])
    print(f"1. read           exam.json and cards/*.json from {ex}", file=sys.stderr)
    exam = json.loads((ex / "exam.json").read_text(encoding="utf-8"))
    cards = v.load_cards(ex / "cards")
    print(f"2. compare sides  {len(cards)} cards: a German word in the question but none in the solution, or the reverse"
          " (cards with lang or a_lang are skipped); nothing is written", file=sys.stderr)
    found = hints(cards, exam.get("languages"))
    for cid, what, a in found:
        start = " ".join(a.split())
        print(f"{cid}\t{what}\t{start[:70] + ('…' if len(start) > 70 else '')}")
    print(f"   {len(found)} card(s) to look at", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
