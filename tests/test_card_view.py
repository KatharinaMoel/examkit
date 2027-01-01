"""Card view: turning a card by a tap, steady position, grades always in reach, quiet notice."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from tests.test_quotes import build, card, make  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402

needs_chrome = pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
LONG = "A Pod is the smallest unit. " * 60


def page(tmp_path, n=3):
    texts = ["A Pod is the smallest unit.", "It restarts only if the policy allows it.", "Running the unit tests"]
    ex = make(tmp_path, [card(id=f"c{i}", q=f"Question {i}?", a=LONG if i == 0 else "Short.", quote=texts[i]) for i in range(n)])
    r = build(ex)
    assert r.returncode == 0, r.stderr
    return (ex / "build" / "index.html").read_text(encoding="utf-8")


@needs_chrome
def test_browser_a_tap_turns_the_card_and_back(tmp_path):
    got = smoke(tmp_path, page(tmp_path), extra_js="""
      const S = s => document.querySelector('#stage ' + s), open = () => !!S('.card .solution');
      const tap = (el, detail) => el.dispatchEvent(new MouseEvent('click', {bubbles: true, detail: detail || 1}));
      document.getElementById('ans').value = 'my answer';
      tap(S('.card-head'), 2); const f = [open()];          // second tap of a double tap
      tap(S('.q')); f.push(open());
      tap(S('.solution .a')); tap(S('.quote blockquote')); f.push(open());   // reading the solution never closes it
      tap(S('.q')); f.push(open());
      d.dataset.states = f.join(); d.dataset.ans = document.getElementById('ans').value;
      const r = document.createRange(); r.selectNodeContents(S('.q')); getSelection().addRange(r);
      tap(S('.q')); d.dataset.selecting = String(open()); getSelection().removeAllRanges();
      tap(document.getElementById('flip')); d.dataset.button = String(open());
      document.querySelector('#stage [data-g="2"]').click();
      d.dataset.next = [open(), document.getElementById('ans').value === ''].join();
    """)
    assert json.loads(got["errors"]) == []
    assert got["states"] == "false,true,true,false" and got["ans"] == "my answer"
    assert got["selecting"] == "false" and got["button"] == "true" and got["next"] == "false,true"


@needs_chrome
def test_browser_cards_keep_their_place_and_grades_stay_in_view(tmp_path):
    got = smoke(tmp_path, page(tmp_path), extra_js="""
      const top = () => Math.round(document.querySelector('#stage .card').getBoundingClientRect().top), at = [];
      document.documentElement.style.scrollBehavior = 'auto';
      const flip = () => document.getElementById('flip').click();
      flip(); window.scrollTo(0, document.getElementById('stage').getBoundingClientRect().top + scrollY + 200);
      const g = document.querySelector('#stage .grade').getBoundingClientRect();
      d.dataset.grade = String(g.bottom <= innerHeight + 1 && g.top > 0);
      document.querySelector('#stage [data-g="2"]').click(); at.push(top());
      flip(); document.querySelector('#stage [data-g="2"]').click(); at.push(top());
      flip(); document.querySelector('#stage [data-g="0"]').click(); at.push(top());
      d.dataset.at = at.join();
      flip(); const st = document.getElementById('stage'), open = st.dataset.move;
      document.querySelector('#stage [data-u="hoch"]').click(); d.dataset.move = open + '|' + st.dataset.move;
    """)
    assert json.loads(got["errors"]) == []
    assert got["grade"] == "true" and len(set(got["at"].split(","))) == 1, got["at"]
    assert got["move"] == "open|"          # a tag rebuilds the stage without any motion


@needs_chrome
def test_browser_notice_opens_on_demand(tmp_path):
    got = smoke(tmp_path, page(tmp_path), extra_js="""
      const n = document.getElementById('notice'), b = document.querySelector('.noticebtn'), s = () => [n.hidden, b.getAttribute('aria-expanded')].join();
      const f = [s()]; b.click(); f.push(s()); b.click(); f.push(s()); d.dataset.states = f.join('|'); d.dataset.text = b.textContent;
    """)
    assert got["states"] == "true,false|false,true|true,false" and "Unofficial" in got["text"]
