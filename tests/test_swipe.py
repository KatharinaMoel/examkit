"""Swipe to grade: off by default, touch only, never on the question side, can be taken back."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import chrome  # noqa: E402
from tests.test_card_view import page  # noqa: E402
from tests.test_smoke import smoke  # noqa: E402

needs_chrome = pytest.mark.skipif(not chrome.find_chrome(), reason="no Chrome found")
TOUCH = ("<script>const mm = matchMedia.bind(window); window.matchMedia = q => q.includes('any-pointer') "
         "? {matches: %s, addEventListener(){}} : mm(q);</script>")
JS = """
const S = s => document.querySelector('#stage ' + s), LS = CONFIG.storage_key;
const cards = () => JSON.parse(localStorage.getItem(LS) || '{"cards":{}}').cards, sum = () => Object.values(cards()).map(c => [c.b, c.r, c.w].join('')).join();
const pe = (el, type, x, y, kind, more) => el.dispatchEvent(new PointerEvent(type, {bubbles: true, pointerId: 7, isPrimary: true, pointerType: kind || 'touch', clientX: x, clientY: y, ...more}));
function swipe(dx, dy, o = {}){
  const el = S(o.on || '.card .a') || S('.q'), x = o.x ?? 200;
  pe(el, 'pointerdown', x, 300, o.kind);
  for(let i = 1; i <= 5; i++) pe(el, 'pointermove', x + dx*i/5, 300 + (dy||0)*i/5, o.kind);
  if(o.back) pe(el, 'pointermove', x + 20, 300, o.kind);
  pe(el, o.end || 'pointerup', x + (o.back ? 20 : dx), 300 + (dy||0), o.kind);
}
const on = () => document.getElementById('swipe').click(), flip = () => document.getElementById('flip').click();
"""


def run(tmp_path, js, touch=True):
    tmp_path = tmp_path / str(touch)
    tmp_path.mkdir()
    html = page(tmp_path).replace('<meta charset="utf-8">', '<meta charset="utf-8">' + TOUCH % str(touch).lower(), 1)
    got = smoke(tmp_path, html, extra_js=JS + js)
    assert json.loads(got["errors"]) == []
    return got


@needs_chrome
def test_browser_swipe_is_off_by_default_and_hidden_without_touch(tmp_path):
    js = """
      const b = document.getElementById('swipe'); d.dataset.start = [b.hidden, b.getAttribute('aria-checked')].join();
      flip(); swipe(180); d.dataset.graded = String(sum() !== ''); d.dataset.marks = String(!!S('.swipes'));
    """
    got = run(tmp_path, js)
    assert got["start"] == "false,false" and got["graded"] == "false" and got["marks"] == "false"
    got = run(tmp_path, "localStorage.setItem(LS + '-wischen', '1');" + js, touch=False)
    assert got["start"] == "true,false" and got["graded"] == "false"


@needs_chrome
def test_browser_swipe_grades_only_what_was_meant(tmp_path):
    got = run(tmp_path, """
      on(); d.dataset.stored = localStorage.getItem(LS + '-wischen');
      const log = [], n = () => log.push(Object.keys(cards()).length);
      swipe(180, 0, {on: '.q'}); n();                         // question side
      flip();
      swipe(60); n(); swipe(180, 0, {back: true}); n();       // too short, moved back
      swipe(60, 200); n(); swipe(180, 0, {end: 'pointercancel'}); n();   // scrolling
      swipe(180, 0, {kind: 'mouse'}); n(); swipe(180, 0, {x: 5}); n();   // mouse, screen edge
      const el = S('.card .a'); pe(el, 'pointerdown', 200, 300); pe(el, 'pointermove', 300, 300);
      pe(el, 'pointerdown', 250, 300, 'touch', {pointerId: 8, isPrimary: false}); pe(el, 'pointerup', 380, 300); n();   // second finger
      d.dataset.none = log.join(''); d.dataset.clean = [S('.card').style.transform === '', !document.querySelector('.swtag'), !!S('.card .solution')].join();
      swipe(180); d.dataset.right = sum();
      flip(); swipe(-180); d.dataset.left = sum();
      flip(); S('[data-g="1"]').click(); d.dataset.button = sum();
    """)
    assert got["stored"] == "1" and got["none"] == "0" * 8 and got["clean"] == "true,true,true"
    assert got["right"] == "210" and sorted(got["left"].split(",")) == ["101", "210"]
    assert len(got["button"].split(",")) == 3


@needs_chrome
def test_browser_swipe_can_be_taken_back(tmp_path):
    got = run(tmp_path, """
      on(); flip(); const q = S('.q').textContent; swipe(-180);
      d.dataset.bar = S('.undobar').textContent; document.getElementById('undo').click();
      const c = Object.values(cards())[0], H = () => JSON.parse(localStorage.getItem(LS + '-verlauf'));
      d.dataset.same = [S('.q').textContent === q, !!S('.card .solution'), !S('.undobar')].join();
      d.dataset.card = [c.b, c.r, c.w, c.k, c.dn].join(); d.dataset.hist = String(H()[0].x);
      document.getElementById('histbtn').click(); d.dataset.items = String(document.querySelectorAll('#hist .hitem').length);
      const clock = Date.now; Date.now = () => clock() + 50;      // grades are ordered by time; the test clock stands still
      swipe(180); d.dataset.again = sum(); d.dataset.itemsb = String(document.querySelectorAll('#hist .hitem').length);
      flip(); S('[data-g="2"]').click(); d.dataset.plain = String(!!S('.undobar'));
    """)
    assert got["bar"] == "Swiped: WrongUndo" and got["same"] == "true,true,true"
    assert got["card"] == "0,0,0,0,0" and got["hist"] == "1" and got["items"] == "0"   # as if it never happened
    assert got["again"] == "210" and got["itemsb"] == "1"
    assert got["plain"] == "false"           # graded by button: no bar
